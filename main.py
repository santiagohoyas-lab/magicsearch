import json
import os
import time
import urllib.parse
import threading
from itertools import count
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Optional

from fastapi import FastAPI, Form, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from scrapers import (BUSCADORES_TIENDAS, buscar_en_tienda, config_tienda,
                      estado_ultima_busqueda, obtener_detalles_producto,
                      reiniciar_estado_busqueda, _lanzar_sync_catalogo_magilandia,
                      info_catalogo_magilandia, _cargar_catalogo_magilandia,
                      CONFIG_POR_DEFECTO, CONFIG_TIENDAS)

_lanzar_sync_catalogo_magilandia()
from core import (TIPOS_PRODUCTO, ORDENES, VISTAS, GBP_A_EUR_DEFECTO,
                  agrupar_productos, deduplicar_ofertas, es_en_stock,
                  filtrar_productos, formatear_precio_display, gbp_a_eur, ordenar_productos, precio_eur_aprox,
                  precio_num, tipo_producto)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PREFERENCIAS_FILE = os.path.join(BASE_DIR, 'preferencias.json')
CACHE_FILE = os.path.join(BASE_DIR, 'cache_busquedas.json')
CACHE_TTL = 1800

TIENDAS = list(BUSCADORES_TIENDAS.keys())
PAISES_TIENDAS = {
    'España': [
        'La Magia del Sur', 'As de Magia', 'Magos Artesanos', 'Magia Estudio',
        'Gimmick & Co.', 'La Casa Mágica', 'Libros de Magia', 'Caballo del Malo',
        'MagicaPlanet', 'CloseUpMagicShop', 'TiendaMagia', 'Magilandia',
        'Wonderland Magic', 'Tienda Magia Tamariz', 'Ventamagia', 'MagiaCadabra',
        'Selecciones Mágicas', '3 de Trébol', 'Tienda Trucos Magia', 'Magicus',
    ],
    'Inglaterra': ['Alakazam', 'International Magic', 'Vanishing Inc.'],
}
PAIS_BANDERA = {'España': 'https://flagcdn.com/w40/es.png', 'Inglaterra': 'https://flagcdn.com/w40/gb.png'}
TIENDA_PAIS = {t: p for p, ts in PAISES_TIENDAS.items() for t in ts}

app = FastAPI(title='Santitiendas')
app.add_middleware(GZipMiddleware, minimum_size=1000)
app.add_middleware(
    CORSMiddleware,
    allow_origins=['*'],
    allow_methods=['GET', 'POST', 'OPTIONS'],
    allow_headers=['*'],
)
# Version para cache-busting de estáticos (incrementar en cada deploy forzado)
APP_VERSION = "20261230.1"

app.mount('/static', StaticFiles(directory=os.path.join(BASE_DIR, 'static')), name='static')
templates = Jinja2Templates(directory=os.path.join(BASE_DIR, 'templates'))

# Inyectar versión en todos los templates
templates.env.globals['APP_VERSION'] = APP_VERSION


from starlette.middleware.base import BaseHTTPMiddleware


class NoCacheHeadersMiddleware(BaseHTTPMiddleware):
    """Añadir headers anti-cache a respuestas HTML."""
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        if response.headers.get('content-type', '').startswith('text/html'):
            response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
            response.headers['Pragma'] = 'no-cache'
            response.headers['Expires'] = '0'
        return response


app.add_middleware(NoCacheHeadersMiddleware)

# cache de búsqueda en memoria + disco
_cache = {}
_cache_dirty = False
# últimos resultados en memoria (simple, single-user/local)
_estado = {
    'todos': [],
    'resumen': [],
    'query': '',
    'por_tienda_full': {},
    'limite_por_tienda': {},
    'orden_tiendas': [],
}
_progreso_lock = threading.Lock()
_progreso_id = count(1)
_progreso = {'total': 0, 'completadas': 0, 'quedan': 0, 'ultima': '', 'activo': False,
             'query': '', 'detalle': [], 'id': 0}


def _progreso_iniciar(total, query, detalle):
    """Inicia una nueva búsqueda; invalida los avisos de búsquedas anteriores."""
    global _progreso
    with _progreso_lock:
        rid = next(_progreso_id)
        detalle = [dict(d) for d in detalle]
        completadas = sum(1 for d in detalle if d.get('estado') != 'pendiente')
        _progreso = {
            'total': total,
            'completadas': completadas,
            'quedan': max(0, total - completadas),
            'ultima': '',
            'activo': bool(total) and completadas < total,
            'query': query,
            'detalle': detalle,
            'id': rid,
        }
    return rid


def _progreso_marcar(rid, tienda, estado, n=None, msg=None, ultima=None):
    """Marca una tienda y recalcula completadas/quedan a partir del detalle."""
    with _progreso_lock:
        if _progreso.get('id') != rid:
            return
        for d in _progreso['detalle']:
            if d['tienda'] == tienda:
                d['estado'] = estado
                if n is not None:
                    d['n'] = n
                if msg is not None:
                    d['msg'] = msg
                break
        if ultima is not None:
            _progreso['ultima'] = ultima
        completadas = sum(1 for d in _progreso['detalle'] if d['estado'] != 'pendiente')
        _progreso['completadas'] = min(completadas, _progreso['total'])
        _progreso['quedan'] = max(0, _progreso['total'] - _progreso['completadas'])


def _progreso_finalizar(rid, deadline=None):
    """Cierra la búsqueda, marcando como timeout las tiendas que no respondieron."""
    with _progreso_lock:
        if _progreso.get('id') != rid:
            return
        for d in _progreso['detalle']:
            if d['estado'] == 'pendiente':
                d['estado'] = 'timeout'
                d['msg'] = (f'Tardó demasiado (>{deadline}s). Prueba modo rápido o busca solo esta tienda.'
                            if deadline else 'No respondió a tiempo.')
        _progreso['completadas'] = _progreso['total']
        _progreso['quedan'] = 0
        _progreso['activo'] = False


def _progreso_detener():
    """Detiene el seguimiento (invalida búsquedas en curso del servidor)."""
    global _progreso
    with _progreso_lock:
        rid = next(_progreso_id)
        _progreso = {'total': 0, 'completadas': 0, 'quedan': 0, 'ultima': '', 'activo': False,
                     'query': '', 'detalle': [], 'id': rid}


def _load_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return default


def _save_json(path, data):
    tmp = path + '.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except Exception:
        try:
            os.remove(tmp)
        except Exception:
            pass


def cargar_prefs():
    prefs = _load_json(PREFERENCIAS_FILE, {})
    if not isinstance(prefs, dict):
        prefs = {}
    return prefs


def guardar_prefs(prefs):
    _save_json(PREFERENCIAS_FILE, prefs)


def cargar_cache_disco():
    global _cache
    if _cache:
        return _cache
    data = _load_json(CACHE_FILE, {})
    if isinstance(data, dict):
        # limpiar expirados
        now = time.time()
        _cache = {k: v for k, v in data.items() if isinstance(v, dict) and now - float(v.get('ts', 0) or 0) <= CACHE_TTL}
    return _cache


def guardar_cache_disco():
    global _cache_dirty
    if not _cache_dirty:
        return
    # podar
    now = time.time()
    items = [(k, v) for k, v in _cache.items() if isinstance(v, dict) and now - float(v.get('ts', 0) or 0) <= CACHE_TTL]
    items = sorted(items, key=lambda kv: float(kv[1].get('ts', 0) or 0), reverse=True)[:500]
    data = dict(items)
    _save_json(CACHE_FILE, data)
    _cache_dirty = False


def cache_key(tienda, query):
    return f"{tienda}::{(query or '').strip().lower()}"


def cache_get(tienda, query):
    cargar_cache_disco()
    item = _cache.get(cache_key(tienda, query))
    if not isinstance(item, dict):
        return None
    if time.time() - float(item.get('ts', 0) or 0) > CACHE_TTL:
        return None
    data = item.get('data')
    return data if isinstance(data, list) else None


def cache_set(tienda, query, data):
    global _cache_dirty
    cargar_cache_disco()
    _cache[cache_key(tienda, query)] = {'ts': time.time(), 'data': data}
    _cache_dirty = True
    guardar_cache_disco()


def prefs_default():
    return {
        'filtro_tiendas': list(PAISES_TIENDAS.get('España', [])),
        'filtro_solo_stock': False,
        'ocultar_sin_precio': False,
        'filtro_orden': ORDENES[0],
        'filtro_vista': VISTAS[0],
        'filtro_precio_min': 0.0,
        'filtro_precio_max': 0.0,
        'ultima_query': '',
        'gbp_modo': 'auto',
        'gbp_a_eur_manual': GBP_A_EUR_DEFECTO,
        'max_por_tienda': 0,
        'filtro_tipo': 'Todos',
        'historial_busquedas': [],
    }


def obtener_prefs():
    p = prefs_default()
    saved = cargar_prefs()
    for k, v in saved.items():
        if k in p:
            p[k] = v
    # sanear
    p['filtro_tiendas'] = [t for t in (p.get('filtro_tiendas') or []) if t in TIENDAS]
    if not isinstance(p.get('historial_busquedas'), list):
        p['historial_busquedas'] = []
    return p


def guardar_historial(query):
    # Historial desactivado en web; preferencias van en localStorage.
    return None


def _context(request: Request, **extra):
    prefs = obtener_prefs()
    rate, fuente = gbp_a_eur(prefs.get('gbp_modo', 'auto'), prefs.get('gbp_a_eur_manual', GBP_A_EUR_DEFECTO))
    ctx = {
        'request': request,
        'tiendas': TIENDAS,
        'paises_tiendas': PAISES_TIENDAS,
        'pais_bandera': PAIS_BANDERA,
        'tienda_pais': TIENDA_PAIS,
        'tipos_producto': TIPOS_PRODUCTO,
        'ordenes': ORDENES,
        'vistas': VISTAS,
        'prefs': prefs,
        'gbp_rate': rate,
        'gbp_fuente': fuente,
        'resultados': [],
        'grupos': [],
        'resumen': _estado.get('resumen', []),
        'query': _estado.get('query', prefs.get('ultima_query', '')),
        'total': 0,
        'total_filtrado': 0,
        'error': None,
    }
    ctx.update(extra)
    return ctx


@app.get('/', response_class=HTMLResponse)
async def home(request: Request,
               q: str = '',
               tiendas: List[str] = [],
               solo_stock: Optional[str] = None,
               ocultar_sin_precio: Optional[str] = None,
               tipo: str = '',
               precio_min: Optional[float] = None,
               precio_max: Optional[float] = None,
               orden: str = '',
               vista: str = '',
               gbp_modo: str = ''):
    prefs = obtener_prefs()
    # Por defecto al recargar: todas las tiendas de España, tipo Todos y búsqueda vacía
    prefs['filtro_tiendas'] = list(PAISES_TIENDAS.get('España', []))
    prefs['filtro_tipo'] = 'Todos'
    prefs['filtro_solo_stock'] = False
    prefs['ocultar_sin_precio'] = False
    prefs['ultima_query'] = ''

    params = request.query_params
    auto_buscar = False
    if params:
        # URL compartible: precarga filtros sin cambiar el comportamiento por defecto sin params.
        qv = (q or '').strip()
        if 'q' in params:
            prefs['ultima_query'] = qv
        sel = [t for t in tiendas if t in TIENDAS]
        if not sel:
            raw = params.get('tiendas', '')
            if raw:
                sel = [t.strip() for t in raw.split(',') if t.strip() in TIENDAS]
        if sel:
            prefs['filtro_tiendas'] = sel
        elif 'tiendas' in params:
            prefs['filtro_tiendas'] = []
        if 'solo_stock' in params:
            prefs['filtro_solo_stock'] = str(solo_stock or params.get('solo_stock', '')) not in ('', '0', 'false', 'False', 'None')
        if 'ocultar_sin_precio' in params:
            prefs['ocultar_sin_precio'] = str(ocultar_sin_precio or params.get('ocultar_sin_precio', '')) not in ('', '0', 'false', 'False', 'None')
        if tipo in TIPOS_PRODUCTO:
            prefs['filtro_tipo'] = tipo
        if precio_min is not None:
            prefs['filtro_precio_min'] = float(precio_min or 0)
        if precio_max is not None:
            prefs['filtro_precio_max'] = float(precio_max or 0)
        if orden in ORDENES:
            prefs['filtro_orden'] = orden
        if vista in VISTAS:
            prefs['filtro_vista'] = vista
        if gbp_modo in ('auto', 'manual'):
            prefs['gbp_modo'] = gbp_modo
        auto_buscar = bool(qv)

    return templates.TemplateResponse(request, 'index.html', _context(
        request, prefs=prefs, query=prefs.get('ultima_query', ''), auto_buscar=auto_buscar))


@app.get('/progreso')
async def progreso():
    with _progreso_lock:
        return JSONResponse({k: ([dict(d) for d in v] if k == 'detalle' else v)
                             for k, v in _progreso.items()})


@app.get('/health')
async def health():
    return {'ok': True, 'version': 'v4'}


@app.get('/sugerencias')
async def sugerencias(q: str = '', limit: int = 10):
    """Autocompletado: devuelve prefijos de títulos del catálogo Magilandia + términos comunes."""
    if not q or len(q.strip()) < 2:
        return []
    q = q.strip().lower()
    # Cargar catálogo Magilandia (en memoria)
    cat = _cargar_catalogo_magilandia() or []
    sugerencias_set = set()
    for p in cat:
        nombre = (p.get('nombre') or '').strip()
        if not nombre:
            continue
        nombre_lower = nombre.lower()
        if nombre_lower.startswith(q):
            sugerencias_set.add(nombre)
        # También buscar palabras dentro del nombre que empiecen por q
        for palabra in nombre_lower.split():
            if palabra.startswith(q) and len(palabra) >= 3:
                sugerencias_set.add(palabra.capitalize())
    # Añadir sinónimos comunes si coinciden
    sinonimos = {
        'deck': 'Baraja', 'baraja': 'Baraja',
        'coin': 'Moneda', 'moneda': 'Moneda',
        'gimmick': 'Gimmick', 'truco': 'Truco',
        'invisible': 'Invisible Deck',
        'svengali': 'Svengali', 'stripper': 'Stripper',
        'cambio': 'Cambio de color', 'color': 'Cambio de color',
        'forzaje': 'Forzaje', 'fuerza': 'Fuerza',
        'prediccion': 'Predicción', 'predicción': 'Predicción',
        'mentalismo': 'Mentalismo', 'cartas': 'Cartas',
        'pañuelo': 'Pañuelo', 'paños': 'Pañuelo de seda',
        'cuerda': 'Cuerda', 'anillo': 'Anillo',
        'libro': 'Libro de magia', 'dvd': 'DVD magia',
        'descarga': 'Descarga digital', 'video': 'Vídeo magia',
    }
    for k, v in sinonimos.items():
        if k.startswith(q):
            sugerencias_set.add(v)
    # Ordenar y limitar
    out = sorted(sugerencias_set, key=lambda x: (not x.lower().startswith(q), x.lower()))[:limit]
    return out


def _filtrar_y_preparar(productos, prefs, gbp_rate):
    tiendas_sel = [t for t in (prefs.get('filtro_tiendas') or []) if t in TIENDAS]
    filtrados = filtrar_productos(
        productos,
        tiendas_sel,
        solo_stock=bool(prefs.get('filtro_solo_stock')),
        precio_min=float(prefs.get('filtro_precio_min') or 0),
        precio_max=float(prefs.get('filtro_precio_max') or 0),
        tipo=prefs.get('filtro_tipo') or 'Todos',
        ocultar_sin_precio=bool(prefs.get('ocultar_sin_precio')),
        gbp_rate=gbp_rate,
    )
    filtrados = ordenar_productos(filtrados, prefs.get('filtro_orden') or ORDENES[0], gbp_rate)
    filtrados = deduplicar_ofertas(filtrados, gbp_rate)
    # enriquecer
    for p in filtrados:
        p['pais'] = TIENDA_PAIS.get(p.get('tienda',''), '')
        p['precio_eur'] = precio_eur_aprox(p.get('precio',''), gbp_rate)
        p['tipo'] = tipo_producto(p)
    return filtrados


def _reconstruir_resultados():
    full = _estado.get('por_tienda_full', {})
    orden = _estado.get('orden_tiendas', list(full.keys()))
    limites = _estado.get('limite_por_tienda', {})
    res = []
    for nombre in orden:
        items = full.get(nombre, [])
        if not isinstance(items, list):
            continue
        lim = int(limites.get(nombre, 0) or 0)
        res.extend(items[:lim] if lim > 0 else items)
    _estado['todos'] = res
    return res


def _mensaje_error_amigable(tienda, msg):
    m = str(msg)
    pref = f'error {tienda.lower()}: '
    while m.lower().startswith(pref):
        m = m[len(pref):]
    low = m.lower()
    if '403' in low or 'forbidden' in low:
        return f'{tienda}: la tienda bloqueó el acceso desde el servidor (403). Prueba de nuevo más tarde o selecciona menos tiendas.'
    if 'chromium se está instalando' in low:
        return m
    if ("executable doesn't exist" in low or 'playwright install' in low
            or 'etxtbsy' in low or 'tardó demasiado en iniciar' in low):
        return f'{tienda}: Chromium se está instalando en el servidor. Prueba de nuevo en un minuto.'
    if 'timed out' in low or 'timeout' in low or 'tardó demasiado' in low:
        return f'{tienda}: no respondió a tiempo. Puedes usar «Búsqueda rápida» (modo experto) o probar de nuevo.'
    return m


@app.post('/detener')
def detener():
    _progreso_detener()
    return JSONResponse({'ok': True})


@app.post('/buscar', response_class=HTMLResponse)
def buscar(request: Request,
                 q: str = Form(''),
                 tiendas: List[str] = Form(default=[]),
                 solo_stock: Optional[str] = Form(default=None),
                 ocultar_sin_precio: Optional[str] = Form(default=None),
                 tipo: str = Form('Todos'),
                 precio_min: float = Form(0.0),
                 precio_max: float = Form(0.0),
                 orden: str = Form('Nombre (A-Z)'),
                 vista: str = Form('Agrupada por producto'),
                 gbp_modo: str = Form('auto'),
                 gbp_a_eur_manual: float = Form(GBP_A_EUR_DEFECTO),
                 max_por_tienda: int = Form(0),
                 forzar: Optional[str] = Form(default=None),
                 rapida: Optional[str] = Form(default=None)):
    prefs = obtener_prefs()
    prefs.update({
        'filtro_tiendas': [t for t in tiendas if t in TIENDAS],
        'filtro_solo_stock': bool(solo_stock),
        'ocultar_sin_precio': bool(ocultar_sin_precio),
        'filtro_tipo': tipo if tipo in TIPOS_PRODUCTO else 'Todos',
        'filtro_precio_min': float(precio_min or 0),
        'filtro_precio_max': float(precio_max or 0),
        'filtro_orden': orden if orden in ORDENES else ORDENES[0],
        'filtro_vista': vista if vista in VISTAS else VISTAS[0],
        'gbp_modo': gbp_modo if gbp_modo in ('auto','manual') else 'auto',
        'gbp_a_eur_manual': float(gbp_a_eur_manual or GBP_A_EUR_DEFECTO),
        'max_por_tienda': int(max_por_tienda or 0),
        'ultima_query': q or '',
    })
    guardar_prefs(prefs)
    query = (q or '').strip()
    if query:
        guardar_historial(query)

    rate, fuente = gbp_a_eur(prefs['gbp_modo'], prefs['gbp_a_eur_manual'])
    error = None
    resultados = []
    resumen = []
    por_tienda_full = {}
    limite_por_tienda = {}
    orden_tiendas = []
    activos = [(n, fn) for n, fn in BUSCADORES_TIENDAS.items() if n in set(prefs['filtro_tiendas'])]
    from scrapers.base import CONFIG_POR_DEFECTO, CONFIG_TIENDAS
    old_default = dict(CONFIG_POR_DEFECTO)
    old_cfg = {k: dict(v) for k, v in CONFIG_TIENDAS.items()}

    if not query:
        # solo re-filtrar si ya hay resultados
        if _estado.get('todos') and _estado.get('query'):
            resultados = _estado.get('todos', [])
            resumen = _estado.get('resumen', [])
            por_tienda_full = _estado.get('por_tienda_full', {})
            limite_por_tienda = _estado.get('limite_por_tienda', {})
            orden_tiendas = _estado.get('orden_tiendas', [])
        else:
            error = 'Por favor, escribe algo para buscar.'
    elif not activos:
        error = 'Selecciona al menos una tienda.'
    else:
        reiniciar_estado_busqueda()
        # modo rápido: menos espera por tienda lenta
        old_default = dict(CONFIG_POR_DEFECTO)
        old_cfg = {k: dict(v) for k, v in CONFIG_TIENDAS.items()}
        if rapida:
            CONFIG_POR_DEFECTO['timeout'] = 10
            CONFIG_POR_DEFECTO['retries'] = 0
            for cfg in CONFIG_TIENDAS.values():
                cfg['timeout'] = min(int(cfg.get('timeout', 10)), 10)
                cfg['retries'] = 0
        pendientes = []
        for nombre, _fn in activos:
            orden_tiendas.append(nombre)
            if not forzar:
                cached = cache_get(nombre, query)
                if isinstance(cached, list):
                    por_tienda_full[nombre] = cached
                    lim = int(prefs['max_por_tienda'] or 0)
                    limite_por_tienda[nombre] = lim
                    mostrados = cached[:lim] if lim > 0 else cached
                    resultados.extend(mostrados)
                    resumen.append({'tienda': nombre, 'n': len(cached), 'mostrados': len(mostrados), 'estado': 'cache', 'fuente': 'Caché'})
                    continue
            pendientes.append((nombre, _fn))

        rid = _progreso_iniciar(len(activos), query, [
            {'tienda': n, 'estado': 'ok' if n in por_tienda_full else 'pendiente',
             **({'n': len(por_tienda_full[n])} if n in por_tienda_full else {})}
            for n, _ in activos
        ])
        if pendientes:
            max_workers = min(8, max(1, len(pendientes)))
            deadline = 15 if rapida else 28
            # No usar `with`: shutdown(wait=True) bloquearía la respuesta aunque
            # as_completed haya agotado el deadline y una tienda siga colgada.
            ex = ThreadPoolExecutor(max_workers=max_workers)
            try:
                futuros = {ex.submit(buscar_en_tienda, n, query): n for n, _ in pendientes}
                try:
                    for fut in as_completed(futuros, timeout=deadline):
                        nombre = futuros[fut]
                        try:
                            res = fut.result(timeout=0)
                        except Exception as e:
                            res = _mensaje_error_amigable(nombre, e)
                        info_tienda = estado_ultima_busqueda().get(nombre, {})
                        if isinstance(res, list):
                            cache_set(nombre, query, res)
                            por_tienda_full[nombre] = res
                            lim = int(prefs['max_por_tienda'] or 0)
                            limite_por_tienda[nombre] = lim
                            mostrados = res[:lim] if lim > 0 else res
                            resultados.extend(mostrados)
                            item = {'tienda': nombre, 'n': len(res), 'mostrados': len(mostrados), 'estado': 'ok',
                                    'segundos': info_tienda.get('segundos'), 'intentos': info_tienda.get('intentos')}
                            if nombre == 'Magilandia':
                                info_cat = info_catalogo_magilandia()
                                item['fuente'] = 'Catálogo local'
                                item['actualizado'] = info_cat.get('updated_at') or ''
                            elif nombre == 'Magos Artesanos':
                                item['fuente'] = 'Catálogo local'
                            elif nombre == 'Vanishing Inc.':
                                item['fuente'] = 'En vivo (API)'
                            else:
                                item['fuente'] = 'En vivo'
                            resumen.append(item)
                        else:
                            resumen.append({'tienda': nombre, 'n': 0, 'mostrados': 0, 'estado': 'error',
                                            'msg': _mensaje_error_amigable(nombre, res), 'segundos': info_tienda.get('segundos'), 'intentos': info_tienda.get('intentos')})
                        if isinstance(res, list):
                            _progreso_marcar(rid, nombre, 'ok', n=len(res), ultima=nombre)
                        else:
                            _progreso_marcar(rid, nombre, 'error',
                                             msg=_mensaje_error_amigable(nombre, res), ultima=nombre)
                except TimeoutError:
                    pass
                # tiendas que no respondieron a tiempo
                terminadas = {r['tienda'] for r in resumen}
                for fut, nombre in futuros.items():
                    if nombre in terminadas:
                        continue
                    fut.cancel()
                    resumen.append({'tienda': nombre, 'n': 0, 'mostrados': 0, 'estado': 'error',
                                    'msg': f'Tardó demasiado (>{deadline}s). Prueba modo rápido o busca solo esta tienda.'})
                _progreso_finalizar(rid, deadline)
            finally:
                ex.shutdown(wait=False, cancel_futures=True)

        _estado.update({
            'todos': resultados,
            'resumen': resumen,
            'query': query,
            'por_tienda_full': por_tienda_full,
            'limite_por_tienda': limite_por_tienda,
            'orden_tiendas': orden_tiendas,
        })
        _progreso_finalizar(rid)
        if rapida:
            CONFIG_POR_DEFECTO.clear(); CONFIG_POR_DEFECTO.update(old_default)
            CONFIG_TIENDAS.clear(); CONFIG_TIENDAS.update(old_cfg)

    # si no hubo búsqueda nueva pero hay estado
    if not resumen and _estado.get('resumen'):
        resumen = _estado.get('resumen', [])
        resultados = _estado.get('todos', [])

    filtrados = _filtrar_y_preparar(resultados, prefs, rate)
    grupos = agrupar_productos(filtrados, resultados, gbp_rate=rate) if prefs['filtro_vista'] == 'Agrupada por producto' else []
    # enriquecer grupos
    grupos_out = []
    for g in grupos:
        gg = []
        for p in g:
            p['pais'] = TIENDA_PAIS.get(p.get('tienda',''), '')
            p['precio_eur'] = precio_eur_aprox(p.get('precio',''), rate)
            gg.append(p)
        grupos_out.append(gg)

    resp = templates.TemplateResponse(request, 'partials/results.html', _context(
        request,
        resultados=filtrados,
        grupos=grupos_out,
        resumen=resumen,
        query=query or _estado.get('query',''),
        total=len(resultados),
        total_filtrado=len(filtrados),
        error=error,
    ))
    q_share = (query or _estado.get('query','') or '').strip()
    params = [('q', q_share)]
    for tname in (prefs.get('filtro_tiendas') or []):
        if tname in TIENDAS:
            params.append(('tiendas', tname))
    if prefs.get('filtro_solo_stock'):
        params.append(('solo_stock', '1'))
    if prefs.get('ocultar_sin_precio'):
        params.append(('ocultar_sin_precio', '1'))
    if prefs.get('filtro_tipo') and prefs.get('filtro_tipo') != 'Todos':
        params.append(('tipo', prefs.get('filtro_tipo')))
    if float(prefs.get('filtro_precio_min') or 0) > 0:
        params.append(('precio_min', str(prefs.get('filtro_precio_min'))))
    if float(prefs.get('filtro_precio_max') or 0) > 0:
        params.append(('precio_max', str(prefs.get('filtro_precio_max'))))
    if prefs.get('filtro_orden') and prefs.get('filtro_orden') != ORDENES[0]:
        params.append(('orden', prefs.get('filtro_orden')))
    if prefs.get('filtro_vista') and prefs.get('filtro_vista') != VISTAS[0]:
        params.append(('vista', prefs.get('filtro_vista')))
    if prefs.get('gbp_modo') and prefs.get('gbp_modo') != 'auto':
        params.append(('gbp_modo', prefs.get('gbp_modo')))
    resp.headers['HX-Push-Url'] = '/?' + urllib.parse.urlencode(params, doseq=True)
    return resp


@app.post('/mas_tienda', response_class=HTMLResponse)
async def mas_tienda(request: Request, tienda: str = Form(...), modo: str = Form('mas20')):
    prefs = obtener_prefs()
    rate, fuente = gbp_a_eur(prefs.get('gbp_modo', 'auto'), prefs.get('gbp_a_eur_manual', GBP_A_EUR_DEFECTO))
    full = _estado.get('por_tienda_full', {}).get(tienda, [])
    limites = _estado.setdefault('limite_por_tienda', {})
    actual = int(limites.get(tienda, prefs.get('max_por_tienda', 0) or 0) or 0)
    if modo == 'todo':
        limites[tienda] = 0
    else:
        base = len(full) if actual == 0 else actual
        limites[tienda] = min(len(full), (actual if actual > 0 else 0) + 20) if actual > 0 else min(len(full), 20)
        # simpler
        if actual <= 0:
            limites[tienda] = 0
        else:
            limites[tienda] = actual + 20
    _reconstruir_resultados()
    # actualizar mostrados en resumen
    for r in _estado.get('resumen', []):
        if r.get('tienda') == tienda:
            lim = int(limites.get(tienda, 0) or 0)
            r['mostrados'] = len(full) if lim == 0 else min(len(full), lim)
    resultados = _estado.get('todos', [])
    filtrados = _filtrar_y_preparar(resultados, prefs, rate)
    grupos = agrupar_productos(filtrados, resultados, gbp_rate=rate) if prefs['filtro_vista'] == 'Agrupada por producto' else []
    grupos_out = []
    for g in grupos:
        gg = []
        for p in g:
            p['pais'] = TIENDA_PAIS.get(p.get('tienda',''), '')
            p['precio_eur'] = precio_eur_aprox(p.get('precio',''), rate)
            gg.append(p)
        grupos_out.append(gg)
    return templates.TemplateResponse(request, 'partials/results.html', _context(
        request, resultados=filtrados, grupos=grupos_out, resumen=_estado.get('resumen', []),
        query=_estado.get('query',''), total=len(resultados), total_filtrado=len(filtrados), error=None,
    ))


@app.get('/detalle', response_class=HTMLResponse)
async def detalle(request: Request, url: str = '', tienda: str = '', nombre: str = ''):
    detalles = {}
    if url:
        try:
            detalles = obtener_detalles_producto(url) or {}
        except Exception:
            detalles = {'titulo': nombre or 'Error', 'descripcion_completa': 'No se pudo cargar la ficha.'}
    if not isinstance(detalles, dict):
        detalles = {}
    if not detalles.get('titulo'):
        detalles['titulo'] = nombre or 'Ficha del producto'
    if detalles.get('precio_detalle'):
        detalles['precio_detalle'] = formatear_precio_display(detalles.get('precio_detalle'))
    if detalles.get('precio'):
        detalles['precio'] = formatear_precio_display(detalles.get('precio'))
    return templates.TemplateResponse(request, 'partials/detail.html', {'request': request, 'd': detalles, 'url': url, 'tienda': tienda, 'nombre': nombre, 'tienda_pais': TIENDA_PAIS, 'pais_bandera': PAIS_BANDERA})


if __name__ == '__main__':
    import uvicorn
    uvicorn.run('main:app', host='127.0.0.1', port=8010, reload=False)
