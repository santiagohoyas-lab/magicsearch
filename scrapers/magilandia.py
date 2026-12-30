"""Scraper para Magilandia (magilandia.es)
Usa endpoint JSON propio + caché local + Playwright para detalles.
"""

import os
import json
import time
import urllib.request
import urllib.parse
import re
import html
import threading
from datetime import datetime
from bs4 import BeautifulSoup
from typing import List, Dict, Any, Optional
from concurrent.futures import ThreadPoolExecutor

from .base import (
    timeout_tienda,
    _normalizar,
    _coincide_producto,
    _extraer_autor_libro,
    _es_libro_magilandia,
    _curl_cffi_get,
    _HEADERS_NAVEGADOR,
)


# ─── Catálogo Magilandia (sincronización en background) ─────────────────────────

_MAGILANDIA_RAW_URL = 'https://www.magilandia.es/module/iqitsearch/allproducts'
_MAGILANDIA_CATALOGO = None
_MAGILANDIA_MTIME = 0
_MAGILANDIA_UPDATED_AT = ''


def _ruta_catalogo_magilandia() -> str:
    return os.path.join(os.path.dirname(os.path.dirname(__file__)), 'magilandia_products_cache.json')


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


def _sincronizar_catalogo_magilandia() -> None:
    """Toma el catálogo semanal publicado por GitHub Actions en la rama 'catalogo'."""
    global _MAGILANDIA_CATALOGO, _MAGILANDIA_MTIME, _MAGILANDIA_SYNC_TS, _MAGILANDIA_UPDATED_AT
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


_MAGILANDIA_SYNC_TS = 0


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


# ─── Búsqueda en sitio web (fallback) ───────────────────────────────────────────

def _buscar_en_sitio_magilandia(query: str) -> Any:
    """Busca en Magilandia (PrestaShop + iqitsearch), sin depender de Chromium."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://www.magilandia.es/module/iqitsearch/searchiqit?s={query_encoded}"
    html = None
    last_err = None
    # 1) Huella TLS de navegador: evita el 403 de Cloudflare al IP del servidor
    #    y no necesita descargar ni lanzar Chromium (~2 min en cada deploy).
    html = _curl_cffi_get(url, timeout=10)
    # 2) Petición directa estándar
    if html is None:
        try:
            req = urllib.request.Request(url, headers=_HEADERS_NAVEGADOR)
            with urllib.request.urlopen(req, timeout=10) as resp:
                html = resp.read().decode('utf-8', errors='ignore')
            if 'just a moment' in html[:4000].lower() or 'cf-browser-verification' in html[:4000].lower():
                html = None
                last_err = 'Desafío de Cloudflare'
        except Exception as e:
            last_err = e
    # 3) Último recurso: navegador real
    if html is None:
        try:
            from .playwright_workers import _tm_pw_fetch_html
            html = _tm_pw_fetch_html(url, wait_ms=400, timeout=9000, cloudflare=True)
            last_err = None
        except Exception as e2:
            last_err = e2
    if html is None:
        return f"Error Magilandia: {last_err}"
    soup = BeautifulSoup(html, 'html.parser')

    resultados = []
    vistos = set()
    for item in soup.select('article.product-miniature, .js-product-miniature'):
        a = item.select_one('.product-title a, h2.product-title a, h3.product-title a, h2 a, h3 a, h5 a')
        if not a:
            for cand in item.select('a[href]'):
                txt = cand.get_text(' ', strip=True)
                if txt and len(txt) > 2:
                    a = cand
                    break
        if not a:
            continue
        nombre = a.get_text(' ', strip=True)
        href = (a.get('href') or '').strip()
        if not nombre or not href or href in vistos:
            continue
        if href.startswith('/'):
            href = 'https://www.magilandia.es' + href
        vistos.add(href)

        img_tag = item.select_one('img')
        imagen = ''
        if img_tag:
            imagen = (img_tag.get('data-src') or img_tag.get('data-full-size-image-url')
                      or img_tag.get('src') or '')
            if imagen.startswith('//'):
                imagen = 'https:' + imagen

        price_tag = item.select_one('.product-price-and-shipping .price, .product-price, .price')
        precio = price_tag.get_text(' ', strip=True) if price_tag else 'Consultar'

        stock = 'Consultar'
        en_stock = False
        avail = item.select_one('.product-availability, .availability')
        if avail:
            txt = avail.get_text(' ', strip=True)
            if txt:
                stock = txt
                low = txt.lower()
                if any(x in low for x in ['disponible', 'en stock', 'últimas unidades', 'ultimas unidades', 'inmediata']):
                    en_stock = True
                elif any(x in low for x in ['agotado', 'sin stock', 'no disponible']):
                    en_stock = False

        es_libro = _es_libro_magilandia(href, nombre)
        autor = _extraer_autor_libro(nombre) if es_libro else ''

        resultados.append({
            'nombre': nombre,
            'titulo_completo': nombre,
            'precio': precio,
            'url': href,
            'imagen': imagen,
            'stock': stock,
            'en_stock': en_stock,
            'tienda': 'Magilandia',
            'es_libro': es_libro,
            'autores': autor,
        })
    return resultados


# ─── API pública ────────────────────────────────────────────────────────────────

def buscar_productos(query: str) -> List[Dict[str, Any]]:
    """Busca en Magilandia por título y, solo para libros, por autor.

    Usa el catálogo local cuando está disponible: evita depender de Chromium
    ni de la IP de Render (bloqueada por Cloudflare) y responde al instante.
    """
    termino = _normalizar(query)
    catalogo = _cargar_catalogo_magilandia()
    if catalogo:
        if not termino:
            return list(catalogo)
        return [p for p in catalogo
                if _coincide_producto(termino,
                                      p.get('titulo_completo') or p.get('nombre', ''),
                                      p.get('autores', ''),
                                      p.get('es_libro'))]

    resultados_sitio = _buscar_en_sitio_magilandia(query)
    if isinstance(resultados_sitio, str):
        return resultados_sitio

    termino = _normalizar(query)

    def coincide(item):
        titulo = item.get('titulo_completo') or item.get('nombre', '')
        autor = item.get('autores', '')
        return _coincide_producto(termino, titulo, autor, item.get('es_libro'))

    candidatos = [p for p in resultados_sitio if coincide(p)]
    resto = [p for p in resultados_sitio if p not in candidatos]

    # Para resultados sin match por título, comprobar ficha: solo libros por autor.
    def enriquecer(p):
        try:
            req = urllib.request.Request(p['url'], headers={
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
                'Accept-Language': 'es-ES,es;q=0.9,en;q=0.8',
            })
            with urllib.request.urlopen(req, timeout=timeout_tienda('Magilandia')) as resp:
                d = BeautifulSoup(resp.read().decode('utf-8', errors='ignore'), 'html.parser')
            breadcrumb = d.select_one('nav.breadcrumb, ol.breadcrumb')
            cats = ''
            if breadcrumb:
                cats = ' '.join(a.get_text(' ', strip=True) for a in breadcrumb.find_all('a'))
            h1 = d.find('h1')
            h1txt = h1.get_text(' ', strip=True) if h1 else ''
            desc = d.select_one('#description, .product-description')
            desctxt = desc.get_text(' ', strip=True) if desc else ''
            es_libro = (_es_libro_magilandia(p.get('url', ''), h1txt or p.get('nombre', ''))
                        or 'libro' in _normalizar(cats))
            if es_libro:
                p['es_libro'] = True
                autor = _extraer_autor_libro(h1txt or p.get('nombre', ''), desctxt)
                if autor:
                    p['autores'] = autor
                if h1txt:
                    p['titulo_completo'] = h1txt
        except Exception:
            pass
        return p

    if resto and termino:
        with ThreadPoolExecutor(max_workers=4) as ex:
            resto = list(ex.map(enriquecer, resto))
        for p in resto:
            if coincide(p):
                candidatos.append(p)

    finales = candidatos if termino else list(resultados_sitio)
    return finales


# ─── Extracción de detalles ─────────────────────────────────────────────────────

def obtener_detalles(soup: BeautifulSoup, detalles: Dict) -> Dict:
    """Extrae detalles de ficha de Magilandia (PrestaShop)."""
    # PrestaShop (Magilandia) - ficha de producto
    nombre_h1 = soup.find('h1')
    if nombre_h1:
        detalles['nombre_completo'] = nombre_h1.get_text(' ', strip=True)

    for sel in ['.product-description-short', '#product-description-short']:
        el = soup.select_one(sel)
        if el:
            txt = el.get_text(' ', strip=True)
            if txt:
                detalles['descripcion_corta'] = txt
                break

    for sel in ['#description', '.product-description', '.product-information']:
        el = soup.select_one(sel)
        if el:
            txt = el.get_text(' ', strip=True)
            if txt:
                detalles['descripcion_completa'] = txt[:1500] + '...' if len(txt) > 1500 else txt
                break

    ref = soup.select_one('.product-reference span, [itemprop="sku"]')
    if ref:
        ref_txt = ref.get_text(' ', strip=True).replace('Referencia', '').replace(':', '').strip()
        if ref_txt:
            detalles['sku'] = ref_txt

    breadcrumb = soup.select_one('nav.breadcrumb, ol.breadcrumb')
    if breadcrumb:
        cats = [a.get_text(' ', strip=True) for a in breadcrumb.find_all('a')]
        cats = [c for c in cats if c and c.lower() not in ('inicio', 'home')]
        if cats:
            detalles['categorias'] = ' > '.join(cats)

    price_el = soup.select_one('.current-price .price, .product-price, .current-price')
    if price_el:
        detalles['precio_detalle'] = price_el.get_text(' ', strip=True)

    # Disponibilidad: preferir cantidad/stock real
    avail = None
    for sel in ['.product-quantities', '#product-availability', '.product-availability']:
        el = soup.select_one(sel)
        if el:
            txt = el.get_text(' ', strip=True)
            if txt:
                avail = txt
                break
    if avail:
        detalles['disponibilidad'] = avail

    # Autor solo para libros
    titulo_det = detalles.get('nombre_completo', '')
    es_libro = (_es_libro_magilandia(detalles.get('url', ''), titulo_det)
                or 'libro' in (detalles.get('categorias', '') or '').lower())
    if es_libro:
        autor = _extraer_autor_libro(titulo_det, detalles.get('descripcion_corta', '') or detalles.get('descripcion_completa', ''))
        if autor:
            detalles['autores'] = autor

    return detalles