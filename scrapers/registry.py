"""
Registro central de tiendas y funciones principales de búsqueda.

Este módulo importa todos los scrapers por tienda y expone la API principal.
"""

import os
import json
import time
import logging
import threading
import urllib.request
import urllib.parse
import urllib.error
import re
from datetime import datetime
from typing import Dict, List, Any, Optional, Callable
from bs4 import BeautifulSoup

from .base import (
    config_tienda,
    timeout_tienda,
    _normalizar,
    _coincide_producto,
    _variantes_sinonimo_termino,
    _curl_cffi_get,
    _HEADERS_NAVEGADOR,
    _es_libro_generico,
)

logger = logging.getLogger('magicsearch')

# ─── Importar módulos por tienda ──────────────────────────────────────────────

# Use importlib to avoid circular import with __init__.py
import importlib
import sys

# Ensure the scrapers package is in sys.modules so submodules can be imported
if 'scrapers' not in sys.modules:
    import scrapers

# Lazily import store modules using importlib
_la_casa_magica = importlib.import_module('scrapers.la_casa_magica')
_la_magia_del_sur = importlib.import_module('scrapers.la_magia_del_sur')
_as_de_magia = importlib.import_module('scrapers.as_de_magia')
_magos_artesanos = importlib.import_module('scrapers.magos_artesanos')
_magia_estudio = importlib.import_module('scrapers.magia_estudio')
_gimmick_and_co = importlib.import_module('scrapers.gimmick_and_co')
_libros_de_magia = importlib.import_module('scrapers.libros_de_magia')
_caballo_del_malo = importlib.import_module('scrapers.caballo_del_malo')
_magicaplanet = importlib.import_module('scrapers.magicaplanet')
_closeupmagicshop = importlib.import_module('scrapers.closeupmagicshop')
_tiendamagia = importlib.import_module('scrapers.tiendamagia')
_magilandia = importlib.import_module('scrapers.magilandia')
_info_catalogo_magilandia = importlib.import_module('scrapers.info_catalogo_magilandia')
_wonderland_magic = importlib.import_module('scrapers.wonderland_magic')
_tienda_magia_tamariz = importlib.import_module('scrapers.tienda_magia_tamariz')
_ventamagia = importlib.import_module('scrapers.ventamagia')
_magiacadabra = importlib.import_module('scrapers.magiacadabra')
_selecciones_magicas = importlib.import_module('scrapers.selecciones_magicas')
_tres_de_trebol = importlib.import_module('scrapers.tres_de_trebol')
_tienda_trucos_magia = importlib.import_module('scrapers.tienda_trucos_magia')
_magicus = importlib.import_module('scrapers.magicus')
_alakazam = importlib.import_module('scrapers.alakazam')
_international_magic = importlib.import_module('scrapers.international_magic')
_vanishing_inc = importlib.import_module('scrapers.vanishing_inc')

# Aliases for backward compatibility with the rest of registry.py
la_casa_magica = _la_casa_magica
la_magia_del_sur = _la_magia_del_sur
as_de_magia = _as_de_magia
magos_artesanos = _magos_artesanos
magia_estudio = _magia_estudio
gimmick_and_co = _gimmick_and_co
libros_de_magia = _libros_de_magia
caballo_del_malo = _caballo_del_malo
magicaplanet = _magicaplanet
closeupmagicshop = _closeupmagicshop
tiendamagia = _tiendamagia
magilandia = _magilandia
info_catalogo_magilandia = _info_catalogo_magilandia
wonderland_magic = _wonderland_magic
tienda_magia_tamariz = _tienda_magia_tamariz
ventamagia = _ventamagia
magiacadabra = _magiacadabra
selecciones_magicas = _selecciones_magicas
tres_de_trebol = _tres_de_trebol
tienda_trucos_magia = _tienda_trucos_magia
magicus = _magicus
alakazam = _alakazam
international_magic = _international_magic
vanishing_inc = _vanishing_inc

# ─── Registro de buscadores ───────────────────────────────────────────────────

BUSCADORES_TIENDAS: Dict[str, Callable[[str], List[Dict[str, Any]]]] = {
    'La Casa Mágica': la_casa_magica.buscar_productos,
    'La Magia del Sur': la_magia_del_sur.buscar_productos,
    'As de Magia': as_de_magia.buscar_productos,
    'Magos Artesanos': magos_artesanos.buscar_productos,
    'Magia Estudio': magia_estudio.buscar_productos,
    'Gimmick & Co.': gimmick_and_co.buscar_productos,
    'Libros de Magia': libros_de_magia.buscar_productos,
    'Caballo del Malo': caballo_del_malo.buscar_productos,
    'MagicaPlanet': magicaplanet.buscar_productos,
    'CloseUpMagicShop': closeupmagicshop.buscar_productos,
    'TiendaMagia': tiendamagia.buscar_productos,
    'Magilandia': magilandia.buscar_productos,
    'Wonderland Magic': wonderland_magic.buscar_productos,
    'Tienda Magia Tamariz': tienda_magia_tamariz.buscar_productos,
    'Ventamagia': ventamagia.buscar_productos,
    'MagiaCadabra': magiacadabra.buscar_productos,
    'Selecciones Mágicas': selecciones_magicas.buscar_productos,
    '3 de Trébol': tres_de_trebol.buscar_productos,
    'Tienda Trucos Magia': tienda_trucos_magia.buscar_productos,
    'Magicus': magicus.buscar_productos,
    'Alakazam': alakazam.buscar_productos,
    'International Magic': international_magic.buscar_productos,
    'Vanishing Inc.': vanishing_inc.buscar_productos,
}

# ─── Estado de última búsqueda (para UI) ──────────────────────────────────────

_estado_ultima_busqueda: Dict[str, Any] = {}
_estado_lock = threading.Lock()


def estado_ultima_busqueda() -> Dict[str, Any]:
    """Devuelve una copia del estado de la última búsqueda."""
    with _estado_lock:
        return dict(_estado_ultima_busqueda)


def reiniciar_estado_busqueda() -> None:
    """Reinicia el estado de búsqueda."""
    global _estado_ultima_busqueda
    with _estado_lock:
        _estado_ultima_busqueda = {}


def _actualizar_estado(tienda: str, query: str, resultados: Any, duracion: float, error: str = '') -> None:
    """Actualiza el estado global de la última búsqueda."""
    with _estado_lock:
        _estado_ultima_busqueda.update({
            'tienda': tienda,
            'query': query,
            'timestamp': datetime.now().isoformat(),
            'num_resultados': len(resultados) if isinstance(resultados, list) else 0,
            'duracion_seg': round(duracion, 2),
            'error': error,
        })


# ─── Función principal de búsqueda ────────────────────────────────────────────

def buscar_en_tienda(nombre: str, query: str) -> Any:
    """
    Busca en una tienda específica con reintentos y fallback a sinónimos.
    Devuelve lista de resultados o string de error.
    """
    buscadores = dict(BUSCADORES_TIENDAS)
    fn = buscadores.get(nombre)
    if fn is None:
        return f"Error {nombre}: tienda desconocida"

    cfg = config_tienda(nombre)
    intentos = max(1, cfg['retries'] + 1)
    inicio = time.monotonic()
    ultimo = None
    
    for intento in range(1, intentos + 1):
        try:
            res = fn(query)
            if isinstance(res, list):
                # Fallback genérico: si no hay resultados, probar sinónimos/frases
                # (las tiendas UK ya lo hacen internamente).
                if not res and nombre not in {'Alakazam', 'International Magic', 'Vanishing Inc.',
                                              'TiendaMagia', 'Magilandia'}:
                    for alt in _variantes_sinonimo_termino(_normalizar(query))[:2]:
                        try:
                            res_alt = fn(alt)
                        except Exception:
                            continue
                        if isinstance(res_alt, list) and res_alt:
                            res = res_alt
                            break
                # Dedupe por URL (evita productos duplicados en resultados)
                if res:
                    seen_urls = set()
                    deduped = []
                    for item in res:
                        u = (item.get('url') or '').strip().rstrip('/')
                        if u and u in seen_urls:
                            continue
                        if u:
                            seen_urls.add(u)
                        deduped.append(item)
                    res = deduped
                dur = time.monotonic() - inicio
                _actualizar_estado(nombre, query, res, dur)
                return res
            else:
                ultimo = res
        except Exception as e:
            ultimo = f"Error {nombre}: {e}"
            logger.warning('Intento %d/%d falló para %s: %s', intento, intentos, nombre, e)
            if intento < intentos:
                time.sleep(cfg.get('backoff', 1.0) * intento)
    
    dur = time.monotonic() - inicio
    _actualizar_estado(nombre, query, [], dur, str(ultimo) if ultimo else 'Error desconocido')
    return ultimo or f"Error {nombre}: sin resultados"


def buscar_productos(query: str, tiendas: Optional[List[str]] = None) -> Dict[str, Any]:
    """
    Busca en múltiples tiendas en paralelo.
    
    Args:
        query: Término de búsqueda
        tiendas: Lista de nombres de tiendas (None = todas)
    
    Returns:
        Dict con resultados por tienda
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed
    
    if tiendas is None:
        tiendas = list(BUSCADORES_TIENDAS.keys())
    
    resultados = {}
    with ThreadPoolExecutor(max_workers=min(8, len(tiendas))) as executor:
        future_to_tienda = {executor.submit(buscar_en_tienda, t, query): t for t in tiendas}
        for future in as_completed(future_to_tienda):
            tienda = future_to_tienda[future]
            try:
                resultados[tienda] = future.result()
            except Exception as e:
                resultados[tienda] = f"Error {tienda}: {e}"
    
    return resultados


# ─── Obtención de detalles de producto ────────────────────────────────────────

# Mapeo de dominios a funciones de detalle
_DETALLE_HANDLERS: Dict[str, Callable] = {
    'tiendalamagiadelsur.es': la_magia_del_sur.obtener_detalles,
    'lacasamagica.es': la_casa_magica.obtener_detalles,
    'tienda.asdemagia.com': as_de_magia.obtener_detalles,
    'magosartesanos.com': magos_artesanos.obtener_detalles,
    'magiaestudio.com': magia_estudio.obtener_detalles,
    'gimmickandco.com': gimmick_and_co.obtener_detalles,
    'librosdemagia.com': libros_de_magia.obtener_detalles,
    'caballodelmalo.com': caballo_del_malo.obtener_detalles,
    'magicaplanet.com': magicaplanet.obtener_detalles,
    'closeupmagicshop.com': closeupmagicshop.obtener_detalles,
    'tiendamagia.com': tiendamagia.obtener_detalles,
    'magilandia.es': magilandia.obtener_detalles,
    'wonderlandmagic.shop': wonderland_magic.obtener_detalles,
    'wonderlandmagic.es': wonderland_magic.obtener_detalles,
    'tiendamagiatamariz.com': tienda_magia_tamariz.obtener_detalles,
    'ventamagia.com': ventamagia.obtener_detalles,
    'magiacadabra.com': magiacadabra.obtener_detalles,
    'seleccionesmagicas.com': selecciones_magicas.obtener_detalles,
    '3detrebol.com': tres_de_trebol.obtener_detalles,
    'tiendatrucosmagia.com': tienda_trucos_magia.obtener_detalles,
    'magic.magicus.es': magicus.obtener_detalles,
    'alakazam.co.uk': alakazam.obtener_detalles,
    'internationalmagic.com': international_magic.obtener_detalles,
    'vanishingincmagic.co.uk': vanishing_inc.obtener_detalles,
}


def _fetch_html(url: str, timeout: int = 10) -> Optional[str]:
    """Obtiene HTML con fallback: curl_cffi -> urllib -> Playwright (si disponible)."""
    # 1) curl_cffi (huella TLS de navegador)
    html = _curl_cffi_get(url, timeout=timeout)
    if html:
        return html
    
    # 2) urllib estándar
    try:
        req = urllib.request.Request(url, headers=_HEADERS_NAVEGADOR)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            html = resp.read().decode('utf-8', errors='ignore')
        if 'just a moment' in html[:4000].lower() or 'cf-browser-verification' in html[:4000].lower():
            return None
        return html
    except Exception:
        return None


def obtener_detalles_producto(url: str) -> Dict[str, Any]:
    """
    Obtiene detalles completos de un producto dada su URL.
    Detecta la tienda por dominio y usa el handler correspondiente.
    """
    # Detectar tienda por dominio
    handler = None
    for dominio, fn in _DETALLE_HANDLERS.items():
        if dominio in url:
            handler = fn
            break
    
    if handler is None:
        return {'error': f'Tienda no soportada para URL: {url}'}
    
    # Obtener HTML
    timeout = timeout_tienda('TiendaMagia')  # Default
    for tienda, cfg in _DETALLE_HANDLERS.items():
        if tienda in url:
            # Buscar timeout específico
            for nombre_tienda, tienda_cfg in config_tienda.__globals__['CONFIG_TIENDAS'].items():
                if nombre_tienda.lower().replace(' ', '').replace('&', '').replace('.', '') in tienda:
                    timeout = tienda_cfg.get('timeout', timeout)
                    break
            break
    
    html = _fetch_html(url, timeout=timeout)
    if not html:
        # Intentar con Playwright para tiendas que lo necesitan
        if 'tiendamagia.com' in url or 'magilandia.es' in url:
            try:
                from .playwright_workers import _tm_pw_fetch_html
                html = _tm_pw_fetch_html(url, wait_ms=2500, timeout=timeout * 1000, cloudflare=True)
            except Exception:
                pass
        elif 'vanishingincmagic.co.uk' in url:
            try:
                from .playwright_workers import _vi_pw_fetch_html
                html = _vi_pw_fetch_html(url, wait_ms=2500, timeout=timeout * 1000)
            except Exception:
                pass
    
    if not html:
        return {'error': 'No se pudo obtener el HTML de la página'}
    
    soup = BeautifulSoup(html, 'html.parser')
    detalles = {'url': url}
    
    # Llamar al handler específico
    try:
        detalles = handler(soup, detalles)
    except Exception as e:
        logger.error('Error en handler de detalles para %s: %s', url, e)
        detalles['error'] = str(e)
    
    # Fallbacks genéricos para campos que la tienda no rellenó
    _aplicar_fallbacks_genericos(soup, detalles, url)
    
    return detalles


def _aplicar_fallbacks_genericos(soup: BeautifulSoup, detalles: Dict, url: str) -> None:
    """Aplica fallbacks genéricos para imagen, título, precio y stock."""
    import urllib.parse
    
    # Imagen
    if not detalles.get('imagen'):
        for sel, attr in [
            ('meta[property="og:image"]', 'content'),
            ('meta[name="og:image"]', 'content'),
            ('meta[property="twitter:image"]', 'content'),
            ('img.js-qv-product-cover', 'data-full-size-image-url'),
            ('img.js-qv-product-cover', 'data-src'),
            ('img.js-qv-product-cover', 'data-lazy-src'),
            ('img.js-qv-product-cover', 'src'),
            ('.woocommerce-product-gallery__image img', 'data-large_image'),
            ('.woocommerce-product-gallery__image img', 'data-src'),
            ('.woocommerce-product-gallery__image img', 'data-lazy-src'),
            ('.woocommerce-product-gallery__image img', 'src'),
            ('.product-cover img', 'data-full-size-image-url'),
            ('.product-cover img', 'data-src'),
            ('.product-cover img', 'data-lazy-src'),
            ('.product-cover img', 'src'),
            ('#content-wrapper img.product-image', 'data-src'),
            ('#content-wrapper img.product-image', 'src'),
            ('img[itemprop="image"]', 'data-src'),
            ('img[itemprop="image"]', 'src'),
            ('article img[src*="product"]', 'data-src'),
            ('article img[src*="product"]', 'src'),
        ]:
            el = soup.select_one(sel)
            if not el:
                continue
            val = (el.get(attr) or '').strip()
            if not val or val.startswith('data:'):
                continue
            if val.startswith('//'):
                val = 'https:' + val
            elif val.startswith('/'):
                val = urllib.parse.urljoin(url, val)
            if val.startswith('http'):
                detalles['imagen'] = val
                break
    
    # Título
    if not detalles.get('titulo'):
        ogt = soup.select_one('meta[property="og:title"]')
        h1 = soup.find('h1')
        titulo = (ogt.get('content').strip() if ogt and ogt.get('content') else '') or (h1.get_text(' ', strip=True) if h1 else '')
        if titulo:
            detalles['titulo'] = titulo
    if not detalles.get('nombre_completo') and detalles.get('titulo'):
        detalles['nombre_completo'] = detalles['titulo']
    
    # Precio
    if not detalles.get('precio'):
        for sel in ['meta[property="product:price:amount"]', '[itemprop="price"]',
                    '.current-price .current-price-value', '.current-price .price',
                    '.product-price .current-price-value',
                    'p.price ins .amount bdi', 'p.price .amount bdi', '.price .amount',
                    '.product-price-and-shipping .price', '.product-price']:
            el = soup.select_one(sel)
            if not el:
                continue
            val = (el.get('content') or el.get_text(' ', strip=True) or '').strip()
            if val:
                if re.match(r'^\d+(?:\.\d{1,2})?$', val):
                    val = f"{float(val):.2f}".replace('.', ',') + ' €'
                detalles['precio'] = val
                break
        if not detalles.get('precio') and detalles.get('precio_detalle'):
            detalles['precio'] = detalles['precio_detalle']
    
    # Stock
    if not detalles.get('stock'):
        for sel in ['.product-quantities', '#product-availability', '.product-availability', 'p.stock', '.stock', '.availability']:
            el = soup.select_one(sel)
            if not el:
                continue
            val = el.get_text(' ', strip=True)
            if val:
                detalles['stock'] = val
                break

    # Inferir en_stock/stock normalizado desde textos de disponibilidad
    if detalles.get('en_stock') is None:
        fuente = ' '.join(str(detalles.get(k) or '') for k in ('stock', 'disponibilidad', 'stock_detalle'))
        fuente_clean = re.sub(r'^[^\w\d]+', '', fuente).strip().lower()
        if fuente_clean:
            if any(x in fuente_clean for x in ['agotado', 'sin stock', 'out of stock', 'no disponible', 'preventa', 'pre-order', 'preorder']):
                detalles['en_stock'] = False
                if not detalles.get('stock') or detalles.get('stock') == 'Consultar':
                    detalles['stock'] = 'Agotado'
            elif any(x in fuente_clean for x in ['disponible', 'en stock', 'in stock', 'hay existencias', 'add to cart', 'añadir al carrito', 'ultimas unidades', 'últimas unidades', 'pocas unidades']):
                detalles['en_stock'] = True
                # Normalizar etiquetas ruidosas pero conservar si ya es clara
                stock_val = str(detalles.get('stock') or '').strip()
                low_stock = stock_val.lower()
                if not stock_val or low_stock in ('consultar',) or 'disponible' in low_stock or 'ultimas unidades' in low_stock or 'últimas unidades' in low_stock or 'pocas unidades' in low_stock:
                    m = re.search(r'(\d+)', stock_val)
                    if m and int(m.group(1)) > 0 and ('disponible' in low_stock or 'unidad' in low_stock):
                        detalles['stock'] = f"En stock ({m.group(1)})"
                    else:
                        detalles['stock'] = 'En stock'


# ─── Catálogo Magilandia (sincronización en background) ────────────────────────

_MAGILANDIA_RAW_URL = 'https://www.magilandia.es/module/iqitsearch/allproducts'
_MAGILANDIA_CATALOGO = None
_MAGILANDIA_MTIME = 0
_MAGILANDIA_UPDATED_AT = ''


def _cargar_catalogo_magilandia() -> Optional[List[Dict]]:
    """Carga el catálogo local de Magilandia si existe y es reciente."""
    global _MAGILANDIA_CATALOGO, _MAGILANDIA_MTIME
    ruta = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'magilandia_catalogo.json')
    if not os.path.exists(ruta):
        return None
    mtime = os.path.getmtime(ruta)
    if _MAGILANDIA_CATALOGO is not None and mtime == _MAGILANDIA_MTIME:
        return _MAGILANDIA_CATALOGO
    try:
        with open(ruta, 'r', encoding='utf-8') as f:
            _MAGILANDIA_CATALOGO = json.load(f)
        _MAGILANDIA_MTIME = mtime
        return _MAGILANDIA_CATALOGO
    except (OSError, json.JSONDecodeError):
        return None


def _sincronizar_catalogo_magilandia() -> None:
    """Descarga y actualiza el catálogo completo de Magilandia en background."""
    global _MAGILANDIA_UPDATED_AT
    ruta = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'magilandia_catalogo.json')
    try:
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
        _MAGILANDIA_UPDATED_AT = datetime.now().isoformat()
    except Exception:
        pass


def _lanzar_sync_catalogo_magilandia() -> None:
    """Lanza la comprobación en segundo plano sin retrasar las búsquedas."""
    threading.Thread(target=_sincronizar_catalogo_magilandia,
                     name='magilandia-catalog-sync', daemon=True).start()


# ─── Playwright / Chromium (instalación y workers) ────────────────────────────

_PW_INSTALL_INTENTADO = False
_PW_STARTUP_LANZADO = False
_PW_INSTALL_THREAD = None
_TM_PW_LOCK = threading.RLock()
_TM_PW_WORKER = None
_CF_PW_LOCK = threading.RLock()
_CF_PW_WORKER = None
_VI_PW_LOCK = threading.RLock()
_VI_PW_WORKER = None


def _chromium_disponible() -> bool:
    """Comprueba si el binario de Chromium ya está instalado y completo."""
    import glob
    cache = os.path.expanduser('~/.cache/ms-playwright')
    for patron in ('chromium-*/chrome-linux64/chrome',
                   'chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell'):
        for ruta in glob.glob(os.path.join(cache, patron)):
            if os.path.isfile(ruta) and os.access(ruta, os.X_OK):
                return True
    return False


def _auto_instalar_chromium() -> bool:
    """Instala Chromium de Playwright solo si no está ya disponible."""
    global _PW_INSTALL_INTENTADO
    if _PW_INSTALL_INTENTADO:
        return False
    _PW_INSTALL_INTENTADO = True
    if _chromium_disponible():
        return True
    import subprocess
    import sys
    log_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '_pw_install.log')
    cmds = [
        [sys.executable, '-m', 'playwright', 'install', 'chromium'],
        [sys.executable, '-m', 'playwright', 'install', '--with-deps', 'chromium'],
    ]
    with open(log_path, 'w', encoding='utf-8') as log:
        for cmd in cmds:
            try:
                r = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, timeout=540)
                if r.returncode == 0:
                    return True
            except Exception as e:
                log.write(f'\nError: {e}\n')
    return False


def _esperar_instalacion_chromium() -> None:
    """Espera unos segundos a la instalación de Chromium; si sigue, falla rápido con aviso claro."""
    hilo = _PW_INSTALL_THREAD
    if hilo is not None and hilo.is_alive():
        hilo.join(timeout=4)
        if hilo.is_alive():
            raise RuntimeError('Chromium se está instalando en el servidor. Prueba de nuevo en un minuto.')


class _TMPlaywrightWorker:
    """Hilo dedicado que mantiene Chromium y el contexto reutilizables."""
    
    def __init__(self, name='tm-playwright', headless=True, args=None,
                 locale='es-ES',
                 user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
                 stealth=False):
        import concurrent.futures
        import queue as _queue
        import threading as _threading
        
        self.headless = headless
        self.args = args or []
        self.locale = locale
        self.user_agent = user_agent
        self.stealth = stealth
        self._jobs = _queue.Queue()
        self._browser = None
        self._context = None
        self._retired = False
        self._init_error = None
        self._ready = _threading.Event()
        self._thread = _threading.Thread(target=self._loop, name=name, daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout=60):
            self.retire()
            raise RuntimeError('Playwright tardó demasiado en iniciar')
        if self._init_error:
            raise self._init_error
    
    def _ensure_browser(self, p):
        if getattr(self, '_browser', None) is None or not self._browser.is_connected():
            self._context = None
            launch_args = list(self.args)
            if self.headless:
                for a in ('--no-sandbox', '--disable-dev-shm-usage'):
                    if a not in launch_args:
                        launch_args.append(a)
            self._browser = p.chromium.launch(
                headless=self.headless,
                args=launch_args,
                channel='chromium' if self.headless else None,
            )
            self._context = self._browser.new_context(
                locale=self.locale,
                viewport={'width': 1366, 'height': 768},
                user_agent=self.user_agent,
            )
            if self.stealth:
                self._context.add_init_script(
                    "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
                )
    
    def _close_browser(self):
        for attr in ('_context', '_browser'):
            obj = getattr(self, attr, None)
            if obj is not None:
                try:
                    obj.close()
                except Exception:
                    pass
                setattr(self, attr, None)
    
    def _fetch_one(self, p, url, wait_ms, timeout):
        self._ensure_browser(p)
        page = self._context.new_page()
        try:
            page.goto(url, wait_until='domcontentloaded', timeout=timeout)
            if wait_ms:
                page.wait_for_timeout(wait_ms)
            if self.stealth:
                for _ in range(6):
                    try:
                        titulo = page.title()
                    except Exception:
                        break
                    low_t = titulo.lower()
                    if not any(s in low_t for s in ('just a moment', 'un momento',
                                                    'something went wrong', 'algo sali')):
                        break
                    page.wait_for_timeout(1000)
            return page.content()
        finally:
            try:
                page.close()
            except Exception:
                pass
    
    def _loop(self):
        from playwright.sync_api import sync_playwright
        try:
            with sync_playwright() as p:
                self._ensure_browser(p)
                self._ready.set()
                while not self._retired:
                    job = self._jobs.get()
                    if job is None:
                        break
                    _, url, wait_ms, timeout, fut = job
                    if fut.cancelled():
                        continue
                    try:
                        fut.set_result(self._fetch_one(p, url, wait_ms, timeout))
                    except Exception:
                        try:
                            self._close_browser()
                            fut.set_result(self._fetch_one(p, url, wait_ms, timeout))
                        except Exception as e2:
                            fut.set_exception(e2)
        except Exception as e:
            self._init_error = e
            self._retired = True
            self._ready.set()
        finally:
            self._close_browser()
            while True:
                try:
                    job = self._jobs.get_nowait()
                except Exception:
                    break
                if job is not None and not job[4].done():
                    job[4].set_exception(self._init_error or RuntimeError('TiendaMagia: navegador cerrado'))
    
    def fetch(self, url, wait_ms, timeout):
        import concurrent.futures
        fut = concurrent.futures.Future()
        self._jobs.put((self, url, wait_ms, timeout, fut))
        return fut.result(timeout=timeout / 1000 + 30)
    
    def retire(self):
        self._retired = True
        try:
            self._jobs.put(None)
        except Exception:
            pass


def _precalentar_chromium() -> None:
    """Deja Chromium abierto en segundo plano para que la primera búsqueda no espere."""
    try:
        _tm_get_pw_worker()
    except Exception:
        pass


def iniciar_instalacion_chromium() -> None:
    """Lanza en segundo plano la instalación y el arranque de Chromium si falta."""
    global _PW_STARTUP_LANZADO, _PW_INSTALL_THREAD
    if _PW_STARTUP_LANZADO:
        return
    _PW_STARTUP_LANZADO = True
    
    def _tarea():
        _auto_instalar_chromium()
        _precalentar_chromium()
    
    _PW_INSTALL_THREAD = threading.Thread(target=_tarea, name='pw-install', daemon=True)
    _PW_INSTALL_THREAD.start()


def _tm_get_pw_worker():
    global _TM_PW_WORKER
    _esperar_instalacion_chromium()
    with _TM_PW_LOCK:
        worker = _TM_PW_WORKER
        if worker is None or worker._retired or not worker._thread.is_alive():
            try:
                worker = _TMPlaywrightWorker()
            except Exception as e:
                low = str(e).lower()
                if ("executable doesn't exist" in low or 'playwright install' in low) and _auto_instalar_chromium():
                    worker = _TMPlaywrightWorker()
                else:
                    raise
            _TM_PW_WORKER = worker
        return worker


def _cf_get_pw_worker():
    global _CF_PW_WORKER
    _esperar_instalacion_chromium()
    with _CF_PW_LOCK:
        worker = _CF_PW_WORKER
        if worker is None or worker._retired or not worker._thread.is_alive():
            worker = _TMPlaywrightWorker(
                name='cf-playwright',
                headless=True,
                args=['--disable-blink-features=AutomationControlled'],
                stealth=True,
            )
            _CF_PW_WORKER = worker
        return worker


def _tm_pw_shutdown():
    global _TM_PW_WORKER, _CF_PW_WORKER
    cf = _CF_PW_WORKER
    _CF_PW_WORKER = None
    if cf is not None:
        cf.retire()
        cf._thread.join(timeout=5)
    with _TM_PW_LOCK:
        worker = _TM_PW_WORKER
        _TM_PW_WORKER = None
    if worker is not None:
        worker.retire()
        worker._thread.join(timeout=5)


def _tm_pw_fetch_html(url: str, wait_ms: int = 2500, timeout: Optional[int] = None, cloudflare: bool = False) -> str:
    """Obtiene HTML con Playwright reutilizando navegador/contexto (Cloudflare)."""
    if timeout is None:
        timeout = int(timeout_tienda('TiendaMagia') * 1000)
    get_worker = _cf_get_pw_worker if cloudflare else _tm_get_pw_worker
    lock = _CF_PW_LOCK if cloudflare else _TM_PW_LOCK
    worker = get_worker()
    try:
        return worker.fetch(url, wait_ms, timeout)
    except Exception:
        with lock:
            if cloudflare:
                global _CF_PW_WORKER
                if _CF_PW_WORKER is worker:
                    worker.retire()
                    _CF_PW_WORKER = None
            else:
                global _TM_PW_WORKER
                if _TM_PW_WORKER is worker:
                    worker.retire()
                    _TM_PW_WORKER = None
        raise


# --- Worker Playwright para Vanishing Inc. (Cloudflare exige navegador real) ---

def _vi_get_pw_worker():
    global _VI_PW_WORKER
    _esperar_instalacion_chromium()
    with _VI_PW_LOCK:
        worker = _VI_PW_WORKER
        if worker is None or worker._retired or not worker._thread.is_alive():
            import sys
            headless = (not sys.platform.startswith('win')) and not os.environ.get('DISPLAY')
            worker = _TMPlaywrightWorker(
                name='vi-playwright',
                headless=headless,
                args=['--disable-blink-features=AutomationControlled',
                      '--window-position=-32000,-32000',
                      '--window-size=1366,768'],
                locale='en-GB',
                user_agent=('Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                            'AppleWebKit/537.36 (KHTML, like Gecko) '
                            'Chrome/126.0.0.0 Safari/537.36'),
                stealth=True,
            )
            _VI_PW_WORKER = worker
        return worker


def _vi_pw_shutdown():
    global _VI_PW_WORKER
    with _VI_PW_LOCK:
        worker = _VI_PW_WORKER
        _VI_PW_WORKER = None
    if worker is not None:
        worker.retire()
        worker._thread.join(timeout=5)


def _vi_pw_fetch_html(url: str, wait_ms: int = 2500, timeout: Optional[int] = None) -> str:
    """Obtiene HTML de Vanishing Inc. con Chromium visible fuera de pantalla."""
    if timeout is None:
        timeout = int(timeout_tienda('Vanishing Inc.') * 1000)
    worker = _vi_get_pw_worker()
    try:
        return worker.fetch(url, wait_ms, timeout)
    except Exception:
        with _VI_PW_LOCK:
            global _VI_PW_WORKER
            if _VI_PW_WORKER is worker:
                worker.retire()
                _VI_PW_WORKER = None
        raise


import atexit
atexit.register(_tm_pw_shutdown)
atexit.register(_vi_pw_shutdown)