import json
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Optional

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

import scraper
scraper.iniciar_instalacion_chromium()
from scraper import (BUSCADORES_TIENDAS, buscar_en_tienda, config_tienda,
                     estado_ultima_busqueda, obtener_detalles_producto,
                     reiniciar_estado_busqueda)
from core import (TIPOS_PRODUCTO, ORDENES, VISTAS, GBP_A_EUR_DEFECTO,
                  agrupar_productos, deduplicar_ofertas, es_en_stock,
                  fav_key,
                  filtrar_productos, gbp_a_eur, ordenar_productos, precio_eur_aprox,
                  precio_num, tipo_producto)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PREFERENCIAS_FILE = os.path.join(BASE_DIR, 'preferencias.json')
CACHE_FILE = os.path.join(BASE_DIR, 'cache_busquedas.json')
CACHE_TTL = 1800

TIENDAS = [nombre for nombre, _ in BUSCADORES_TIENDAS]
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

app = FastAPI(title='MagicSearch')
app.mount('/static', StaticFiles(directory=os.path.join(BASE_DIR, 'static')), name='static')
templates = Jinja2Templates(directory=os.path.join(BASE_DIR, 'templates'))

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
_progreso = {'total': 0, 'completadas': 0, 'quedan': 0, 'ultima': '', 'activo': False, 'query': ''}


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
        'solo_favoritos': False,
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
        'favoritos': [],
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
    if not isinstance(p.get('favoritos'), list):
        p['favoritos'] = []
    return p


def guardar_historial(query):
    q = (query or '').strip()
    if not q:
        return
    prefs = obtener_prefs()
    hist = [h for h in prefs.get('historial_busquedas', []) if str(h).strip().lower() != q.lower()]
    hist.insert(0, q)
    prefs['historial_busquedas'] = hist[:10]
    prefs['ultima_query'] = q
    guardar_prefs(prefs)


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
async def home(request: Request):
    prefs = obtener_prefs()
    # Por defecto al recargar: todas las tiendas de España, tipo Todos y búsqueda vacía
    prefs['filtro_tiendas'] = list(PAISES_TIENDAS.get('España', []))
    prefs['filtro_tipo'] = 'Todos'
    prefs['ultima_query'] = ''
    return templates.TemplateResponse(request, 'index.html', _context(request, prefs=prefs, query=''))


@app.get('/progreso')
async def progreso():
    return JSONResponse(_progreso)


@app.get('/diag')
async def diag():
    import glob
    cache = os.path.expanduser('~/.cache/ms-playwright')
    log_path = os.path.join(BASE_DIR, '_pw_install.log')
    log = ''
    if os.path.exists(log_path):
        try:
            log = open(log_path, encoding='utf-8', errors='replace').read()[-1200:]
        except Exception:
            pass
    return {
        'version': 'v3-pw',
        'chromium': glob.glob(os.path.join(cache, 'chromium*')),
        'chrome_files': [os.path.join(r, f) for r, _, fs in os.walk(cache)
                         for f in fs if f in ('chrome', 'chrome-headless-shell')][:10],
        'dirs': [os.path.join(r, d) for r, ds, _ in os.walk(os.path.join(cache, 'chromium-1260'))
                 for d in ds][:10],
        'install_intentado': getattr(scraper, '_PW_INSTALL_INTENTADO', None),
        'install_log': log,
    }


@app.get('/diag_mag')
def diag_mag():
    import time as _t, urllib.request, urllib.error
    url = 'https://www.magilandia.es/module/iqitsearch/searchiqit?s=jose%20quesoyyo'
    out = {}
    try:
        t0 = _t.monotonic()
        req = urllib.request.Request(url, headers=scraper._HEADERS_NAVEGADOR)
        with urllib.request.urlopen(req, timeout=12) as r:
            b = r.read()
            out['direct'] = {'status': r.status, 'len': len(b), 's': round(_t.monotonic()-t0, 2)}
    except urllib.error.HTTPError as e:
        out['direct'] = {'http': e.code, 's': round(_t.monotonic()-t0, 2)}
    except Exception as e:
        out['direct'] = {'error': f'{type(e).__name__}: {e}', 's': round(_t.monotonic()-t0, 2)}
    try:
        t0 = _t.monotonic()
        from bs4 import BeautifulSoup
        html = scraper._tm_pw_fetch_html(url, wait_ms=1000, timeout=14000, cloudflare=True)
        soup = BeautifulSoup(html, 'html.parser')
        items = soup.select('article.product-miniature, .js-product-miniature')
        out['pw'] = {'len': len(html), 's': round(_t.monotonic()-t0, 2),
                     'page_title': soup.title.get_text(strip=True) if soup.title else '',
                     'items': len(items),
                     'first': [i.get_text(' ', strip=True)[:120] for i in items[:3]]}
    except Exception as e:
        out['pw'] = {'error': f'{type(e).__name__}: {e}', 's': round(_t.monotonic()-t0, 2)}
    return out


@app.get('/diag_pw')
def diag_pw():
    import time as _t
    out = {}
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            t0 = _t.monotonic()
            browser = pw.chromium.launch(headless=True, channel='chromium',
                                         args=['--no-sandbox', '--disable-dev-shm-usage'],
                                         timeout=12000)
            out['launch'] = round(_t.monotonic() - t0, 2)
            page = browser.new_page()
            t0 = _t.monotonic()
            page.goto('https://tiendamagia.com/es/module/ambjolisearch/jolisearch?s=jose%20quesoyyo',
                      wait_until='domcontentloaded', timeout=12000)
            out['goto'] = round(_t.monotonic() - t0, 2)
            out['title'] = page.title()
            out['len'] = len(page.content())
            browser.close()
    except Exception as e:
        out['error'] = f'{type(e).__name__}: {e}'
    return out


@app.get('/health')
async def health():
    return {'ok': True, 'version': 'v3-pw'}


def _filtrar_y_preparar(productos, prefs, gbp_rate):
    favoritos = set(prefs.get('favoritos') or [])
    tiendas_sel = [t for t in (prefs.get('filtro_tiendas') or []) if t in TIENDAS]
    filtrados = filtrar_productos(
        productos,
        tiendas_sel,
        solo_stock=bool(prefs.get('filtro_solo_stock')),
        precio_min=float(prefs.get('filtro_precio_min') or 0),
        precio_max=float(prefs.get('filtro_precio_max') or 0),
        tipo=prefs.get('filtro_tipo') or 'Todos',
        ocultar_sin_precio=bool(prefs.get('ocultar_sin_precio')),
        solo_favoritos=bool(prefs.get('solo_favoritos')),
        favoritos=favoritos,
        gbp_rate=gbp_rate,
    )
    filtrados = ordenar_productos(filtrados, prefs.get('filtro_orden') or ORDENES[0], gbp_rate)
    filtrados = deduplicar_ofertas(filtrados, gbp_rate)
    # enriquecer
    for p in filtrados:
        p['pais'] = TIENDA_PAIS.get(p.get('tienda',''), '')
        p['precio_eur'] = precio_eur_aprox(p.get('precio',''), gbp_rate)
        p['es_favorito'] = fav_key(p) in favoritos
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
    low = m.lower()
    if '403' in low or 'forbidden' in low:
        return f'{tienda}: la tienda bloqueó el acceso desde el servidor (403). Prueba de nuevo más tarde o selecciona menos tiendas.'
    if "executable doesn't exist" in low or 'playwright install' in low:
        return f'{tienda}: Chromium se está instalando en el servidor. Prueba de nuevo en un minuto.'
    if 'timed out' in low or 'timeout' in low or 'tardó demasiado' in low:
        return f'{tienda}: no respondió a tiempo. Puedes usar «Búsqueda rápida» (modo experto) o probar de nuevo.'
    return m


@app.post('/buscar', response_class=HTMLResponse)
async def buscar(request: Request,
                 q: str = Form(''),
                 tiendas: List[str] = Form(default=[]),
                 solo_stock: Optional[str] = Form(default=None),
                 ocultar_sin_precio: Optional[str] = Form(default=None),
                 solo_favoritos: Optional[str] = Form(default=None),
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
        'solo_favoritos': bool(solo_favoritos),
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
    activos = [(n, fn) for n, fn in BUSCADORES_TIENDAS if n in set(prefs['filtro_tiendas'])]
    old_default = dict(scraper.CONFIG_POR_DEFECTO)
    old_cfg = {k: dict(v) for k, v in scraper.CONFIG_TIENDAS.items()}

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
        old_default = dict(scraper.CONFIG_POR_DEFECTO)
        old_cfg = {k: dict(v) for k, v in scraper.CONFIG_TIENDAS.items()}
        if rapida:
            scraper.CONFIG_POR_DEFECTO['timeout'] = 10
            scraper.CONFIG_POR_DEFECTO['retries'] = 0
            for cfg in scraper.CONFIG_TIENDAS.values():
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
                    resumen.append({'tienda': nombre, 'n': len(cached), 'mostrados': len(mostrados), 'estado': 'cache'})
                    continue
            pendientes.append((nombre, _fn))

        _progreso.update({
            'total': len(pendientes), 'completadas': 0,
            'quedan': len(pendientes), 'ultima': '', 'activo': bool(pendientes),
            'query': query,
        })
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
                            resumen.append({'tienda': nombre, 'n': len(res), 'mostrados': len(mostrados), 'estado': 'ok',
                                            'segundos': info_tienda.get('segundos'), 'intentos': info_tienda.get('intentos')})
                        else:
                            resumen.append({'tienda': nombre, 'n': 0, 'mostrados': 0, 'estado': 'error',
                                            'msg': _mensaje_error_amigable(nombre, res), 'segundos': info_tienda.get('segundos'), 'intentos': info_tienda.get('intentos')})
                        _progreso['completadas'] += 1
                        _progreso['quedan'] = max(0, _progreso['total'] - _progreso['completadas'])
                        _progreso['ultima'] = nombre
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
                    _progreso['completadas'] += 1
                _progreso['quedan'] = 0
                _progreso['activo'] = False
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
        if rapida:
            scraper.CONFIG_POR_DEFECTO.clear(); scraper.CONFIG_POR_DEFECTO.update(old_default)
            scraper.CONFIG_TIENDAS.clear(); scraper.CONFIG_TIENDAS.update(old_cfg)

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
            p['es_favorito'] = fav_key(p) in set(prefs.get('favoritos') or [])
            gg.append(p)
        grupos_out.append(gg)

    return templates.TemplateResponse(request, 'partials/results.html', _context(
        request,
        resultados=filtrados,
        grupos=grupos_out,
        resumen=resumen,
        query=query or _estado.get('query',''),
        total=len(resultados),
        total_filtrado=len(filtrados),
        error=error,
    ))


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
            p['es_favorito'] = fav_key(p) in set(prefs.get('favoritos') or [])
            gg.append(p)
        grupos_out.append(gg)
    return templates.TemplateResponse(request, 'partials/results.html', _context(
        request, resultados=filtrados, grupos=grupos_out, resumen=_estado.get('resumen', []),
        query=_estado.get('query',''), total=len(resultados), total_filtrado=len(filtrados), error=None,
    ))


@app.post('/favorito', response_class=HTMLResponse)
async def favorito(request: Request, tienda: str = Form(''), url: str = Form(''), nombre: str = Form('')):
    prefs = obtener_prefs()
    favs = list(prefs.get('favoritos') or [])
    k = (tienda + '||' + (url or nombre)).strip().lower()
    if k in favs:
        favs = [x for x in favs if x != k]
        es_fav = False
    else:
        favs.append(k)
        es_fav = True
    prefs['favoritos'] = favs[:500]
    guardar_prefs(prefs)
    # devolver botón
    return HTMLResponse(f"""<button class="fav-btn {'on' if es_fav else ''}" hx-post="/favorito" hx-vals='{{"tienda":"{tienda}","url":"{url.replace("'",'%27')}","nombre":"{nombre.replace('"','&quot;')}"}}' hx-swap="outerHTML" title="Favorito">{'★' if es_fav else '☆'}</button>""")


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
    return templates.TemplateResponse(request, 'partials/detail.html', {'request': request, 'd': detalles, 'url': url, 'tienda': tienda, 'nombre': nombre, 'tienda_pais': TIENDA_PAIS, 'pais_bandera': PAIS_BANDERA})


if __name__ == '__main__':
    import uvicorn
    uvicorn.run('main:app', host='127.0.0.1', port=8010, reload=False)
