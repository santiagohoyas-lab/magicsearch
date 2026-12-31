"""Módulo de información y sincronización del catálogo de Magilandia.

El catálogo local se genera semanalmente desde GitHub Actions (rama 'catalogo')
y se descarga bajo demanda.
"""

import os
import json
import time
import urllib.request
import threading
from typing import List, Dict, Any, Optional


# ─── Estado global del catálogo ─────────────────────────────────────────────────

_MAGILANDIA_CATALOGO: Optional[List[Dict]] = None
_MAGILANDIA_MTIME = 0
_MAGILANDIA_SYNC_TS = 0
_MAGILANDIA_UPDATED_AT = ''
_MAGILANDIA_RAW_URL = ('https://raw.githubusercontent.com/santiagohoyas-lab/santitiendas/'
                       'catalogo/magilandia_products_cache.json')


def _ruta_catalogo_magilandia() -> str:
    """Ruta al archivo de caché local del catálogo."""
    return os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        'magilandia_products_cache.json')


def _cargar_catalogo_magilandia() -> Optional[List[Dict]]:
    """Carga el catálogo local de Magilandia (generado desde su sitemap)."""
    global _MAGILANDIA_CATALOGO, _MAGILANDIA_MTIME, _MAGILANDIA_UPDATED_AT
    ruta = _ruta_catalogo_magilandia()
    try:
        mtime = os.path.getmtime(ruta)
    except OSError:
        return None
    if _MAGILANDIA_CATALOGO is not None and mtime == _MAGILANDIA_MTIME:
        return _MAGILANDIA_CATALOGO
    try:
        with open(ruta, 'r', encoding='utf-8') as f:
            datos = json.load(f)
        if isinstance(datos, list):
            _MAGILANDIA_CATALOGO = datos
            _MAGILANDIA_UPDATED_AT = ''
        elif isinstance(datos, dict) and isinstance(datos.get('products'), list):
            _MAGILANDIA_CATALOGO = datos['products']
            _MAGILANDIA_UPDATED_AT = str(datos.get('updated_at') or '')
        else:
            _MAGILANDIA_CATALOGO = None
            _MAGILANDIA_UPDATED_AT = ''
        _MAGILANDIA_MTIME = mtime
    except Exception:
        _MAGILANDIA_CATALOGO = None
        _MAGILANDIA_UPDATED_AT = ''
    return _MAGILANDIA_CATALOGO


def info_catalogo_magilandia() -> Dict[str, Any]:
    """Devuelve información sobre el catálogo local de Magilandia."""
    cat = _cargar_catalogo_magilandia() or []
    return {'productos': len(cat), 'updated_at': _MAGILANDIA_UPDATED_AT}


def _sincronizar_catalogo_magilandia() -> None:
    """Toma el catálogo semanal publicado por GitHub Actions en la rama 'catalogo'."""
    global _MAGILANDIA_CATALOGO, _MAGILANDIA_MTIME, _MAGILANDIA_SYNC_TS
    import time as _t
    ahora = _t.time()
    if ahora - _MAGILANDIA_SYNC_TS < 6 * 3600:
        return
    _MAGILANDIA_SYNC_TS = ahora
    ruta = _ruta_catalogo_magilandia()
    try:
        # Si el catálogo se generó hace poco en local, no sobrescribirlo.
        if os.path.exists(ruta) and ahora - os.path.getmtime(ruta) < 7200:
            return
        req = urllib.request.Request(_MAGILANDIA_RAW_URL, headers={'Cache-Control': 'no-cache'})
        with urllib.request.urlopen(req, timeout=6) as resp:
            datos = resp.read()
        parsed = json.loads(datos.decode('utf-8'))
        productos = parsed if isinstance(parsed, list) else (parsed.get('products') if isinstance(parsed, dict) else None)
        if not isinstance(productos, list) or len(productos) < 1000:
            return
        actual = open(ruta, 'rb').read() if os.path.exists(ruta) else b''
        if datos.strip() == actual.strip():
            return
        tmp = ruta + '.tmp'
        with open(tmp, 'wb') as f:
            f.write(datos)
        os.replace(tmp, ruta)
        _MAGILANDIA_CATALOGO = None
        _MAGILANDIA_MTIME = 0
        _MAGILANDIA_UPDATED_AT = ''
    except Exception:
        pass


def _lanzar_sync_catalogo_magilandia() -> None:
    """Lanza la comprobación en segundo plano sin retrasar las búsquedas."""
    threading.Thread(target=_sincronizar_catalogo_magilandia,
                     name='magilandia-catalog-sync', daemon=True).start()


def producto_magilandia_por_url(url: str) -> Optional[Dict]:
    """Devuelve la ficha local de un producto de Magilandia por su URL."""
    cat = _cargar_catalogo_magilandia() or []
    objetivo = (url or '').strip().rstrip('/').lower()
    for p in cat:
        if (p.get('url') or '').strip().rstrip('/').lower() == objetivo:
            return p
    return None