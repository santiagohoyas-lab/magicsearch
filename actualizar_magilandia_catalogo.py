"""Genera magilandia_products_cache.json a partir del sitemap de Magilandia.

Se ejecuta en una máquina con acceso a www.magilandia.es (no desde Render,
donde Cloudflare bloquea la IP del servidor). El archivo generado se incluye
en el repositorio para que la web busque en Magilandia sin depender de
Chromium ni de la IP de Render.
"""
import json
import os
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

import scraper
from bs4 import BeautifulSoup

BASE = 'https://www.magilandia.es'
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'magilandia_products_cache.json')


def _get(url, timeout=10):
    try:
        req = urllib.request.Request(url, headers=scraper._HEADERS_NAVEGADOR)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode('utf-8', errors='ignore')
    except Exception:
        html = scraper._curl_cffi_get(url, timeout=timeout)
        if html is not None:
            return html
    return ''


def listar_urls():
    index = _get(BASE + '/sitemap.xml', timeout=12)
    mapas = re.findall(r'<loc><!\[CDATA\[(.*?)\]\]></loc>|<loc>(.*?)</loc>', index)
    mapas = [a or b for a, b in mapas if '/sitemap/product/' in (a or b)]
    urls = []
    for mapa in mapas:
        xml = _get(mapa, timeout=15)
        for a, b in re.findall(r'<loc><!\[CDATA\[(.*?)\]\]></loc>|<loc>(.*?)</loc>', xml):
            u = a or b
            if u.startswith('http') and u not in urls:
                urls.append(u)
    return urls


def parsear_producto(url):
    html = _get(url)
    if not html:
        return None
    s = BeautifulSoup(html, 'html.parser')
    h1 = s.select_one('h1')
    nombre = h1.get_text(' ', strip=True) if h1 else ''
    if not nombre:
        return None
    precio_el = s.select_one('.product-price-and-shipping .price, .product-price, .price')
    precio = precio_el.get_text(' ', strip=True) if precio_el else 'Consultar'
    img = s.select_one('meta[property="og:image"]')
    imagen = (img.get('content') or '').strip() if img else ''
    if imagen.startswith('//'):
        imagen = 'https:' + imagen
    avail = s.select_one('.product-availability, #product-availability')
    stock = avail.get_text(' ', strip=True) if avail else 'Consultar'
    low = stock.lower()
    if any(x in low for x in ('agotado', 'sin stock', 'no disponible', 'consulte disponibilidad')):
        en_stock = False
    elif any(x in low for x in ('disponible', 'en stock', 'últimas unidades', 'ultimas unidades', 'inmediata')):
        en_stock = True
    else:
        en_stock = False
    breadcrumb = s.select_one('nav.breadcrumb, ol.breadcrumb')
    cats = ' '.join(a.get_text(' ', strip=True) for a in breadcrumb.find_all('a')) if breadcrumb else ''
    desc = s.select_one('#description, .product-description')
    desctxt = desc.get_text(' ', strip=True) if desc else ''
    es_libro = scraper._es_libro_magilandia(url, nombre) or 'libro' in scraper._normalizar(cats)
    autor = scraper._extraer_autor_libro(nombre, desctxt) if es_libro else ''
    return {
        'nombre': nombre,
        'titulo_completo': nombre,
        'precio': precio,
        'url': url,
        'imagen': imagen,
        'stock': stock,
        'en_stock': en_stock,
        'tienda': 'Magilandia',
        'es_libro': es_libro,
        'autores': autor,
    }


def main():
    t0 = time.time()
    urls = listar_urls()
    print(f'URLs en sitemap: {len(urls)}', flush=True)
    productos = []
    fallos = 0
    with ThreadPoolExecutor(max_workers=20) as ex:
        futuros = {ex.submit(parsear_producto, u): u for u in urls}
        for i, fut in enumerate(as_completed(futuros), 1):
            try:
                p = fut.result()
            except Exception:
                p = None
            if p:
                productos.append(p)
            else:
                fallos += 1
            if i % 200 == 0:
                print(f'  {i}/{len(urls)} ({round(time.time() - t0, 1)} s)', flush=True)
    productos.sort(key=lambda p: p['nombre'].lower())
    payload = {
        'updated_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'source': 'magilandia.es sitemap',
        'count': len(productos),
        'products': productos,
    }
    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False, separators=(',', ':'))
    print(f'Guardados {len(productos)} productos ({fallos} fallos) en {OUT} '
          f'en {round(time.time() - t0, 1)} s, {os.path.getsize(OUT) // 1024} KiB', flush=True)


if __name__ == '__main__':
    sys.exit(main())
