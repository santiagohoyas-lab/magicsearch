"""Scraper para Gimmick & Co. (gimmickandco.com)
PrestaShop con caché de libros y búsqueda web.
"""

import os
import json
import time
import urllib.request
import urllib.parse
import re
from concurrent.futures import ThreadPoolExecutor
from bs4 import BeautifulSoup
from typing import List, Dict, Any

from .base import (
    timeout_tienda,
    _normalizar,
    _coincide_producto,
    _extraer_autor_libro,
    _es_libro_generico,
    _enriquecer_autores_catalogo,
)


# ─── Búsqueda en sitio web ────────────────────────────────────────────────────

def _buscar_en_sitio_gimmick_and_co(query: str) -> Any:
    """Busca productos en Gimmick & Co. (PrestaShop, varias páginas de resultados)."""

    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                      '(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'es-ES,es;q=0.9,en;q=0.8',
        'Referer': 'https://gimmickandco.com/',
    }
    query_encoded = urllib.parse.quote(query)
    base_url = f"https://gimmickandco.com/busqueda?controller=search&s={query_encoded}"
    term = query.lower()

    def obtener_pagina(pagina):
        url = base_url if pagina == 1 else f"{base_url}&page={pagina}"
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout_tienda('Gimmick & Co.')) as response:
                return response.read()
        except Exception:
            return b''

    try:
        resultados = []
        vistos = set()
        with ThreadPoolExecutor(max_workers=3) as executor:
            paginas = list(executor.map(obtener_pagina, range(1, 4)))

        for html in paginas:
            if not html:
                continue
            soup = BeautifulSoup(html, 'html.parser')
            for p in soup.find_all('article', class_='product-miniature'):
                nombre_elem = (p.find('h2', class_='product-title')
                               or p.find('h3', class_='product-title'))
                nombre = nombre_elem.get_text(strip=True) if nombre_elem else "Sin nombre"

                link_elem = (p.find('a', class_='product-thumbnail')
                             or (nombre_elem.find('a') if nombre_elem else None))
                url_prod = link_elem.get('href', '') if link_elem else ''
                if url_prod in vistos:
                    continue
                vistos.add(url_prod)

                flags = [f.get_text(' ', strip=True).lower()
                         for f in p.find_all('li', class_='product-flag')]
                sin_stock = any('sin stock' in f or 'agotado' in f for f in flags)
                en_stock = not sin_stock
                estado_stock = "Agotado" if sin_stock else "En stock"

                precio_elem = p.find('span', class_='price')
                if precio_elem:
                    # En ofertas PrestaShop incluye <del> con el precio anterior
                    amounts = precio_elem.find_all('span', class_='woocommerce-Price-amount')
                    if amounts:
                        precio = amounts[-1].get_text(strip=True)
                    else:
                        precio = (precio_elem.ins.get_text(strip=True) if precio_elem.ins
                                 else precio_elem.get_text(strip=True))
                else:
                    precio = "Sin precio"

                img_elem = p.find('img')
                imagen = ''
                if img_elem:
                    imagen = img_elem.get('data-src') or img_elem.get('src') or ''

                resultados.append({
                    'nombre': nombre, 'precio': precio, 'url': url_prod,
                    'imagen': imagen, 'stock': estado_stock, 'en_stock': en_stock,
                    'tienda': 'Gimmick & Co.'
                })
        return resultados
    except Exception as e:
        return f"Error Gimmick & Co.: {e}"


# ─── Caché de libros ──────────────────────────────────────────────────────────

_GIMMICK_CACHE_FILE = os.path.join(os.path.dirname(__file__), 'gimmick_and_co_products_cache.json')


def _construir_cache_gimmick_and_co(cache_file: str) -> List[Dict]:
    """Construye el caché de libros de Gimmick & Co. desde la categoría Libros de Magia."""
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                      '(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36',
        'Accept-Language': 'es-ES,es;q=0.9,en;q=0.8',
    }

    def obtener_pagina(url):
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=20) as response:
            return BeautifulSoup(response.read(), 'html.parser')

    # Recoger productos de la categoría libros-y-dvds (y paginación por si crece)
    productos = {}
    for pag in range(1, 6):
        url = 'https://gimmickandco.com/libros-y-dvds' + (f'?page={pag}' if pag > 1 else '')
        try:
            soup = obtener_pagina(url)
        except Exception:
            break
        arts = soup.find_all('article', class_='product-miniature')
        if not arts:
            break
        for a in arts:
            nombre_elem = a.find(['h2', 'h3'], class_='product-title')
            link = nombre_elem.find('a') if nombre_elem else None
            if not link:
                continue
            href = link.get('href', '')
            nombre = link.get_text(' ', strip=True)
            precio_elem = a.find('span', class_='price')
            precio = (precio_elem.ins.get_text(strip=True) if precio_elem and precio_elem.ins
                      else (precio_elem.get_text(strip=True) if precio_elem else 'Sin precio'))
            img = a.find('img')
            imagen = (img.get('data-src') or img.get('src') or '') if img else ''
            flags = [f.get_text(' ', strip=True).lower() for f in a.find_all('li', class_='product-flag')]
            sin_stock = any('sin stock' in f or 'agotado' in f for f in flags)
            productos[href] = {
                'nombre': nombre, 'precio': precio, 'url': href,
                'imagen': imagen, 'stock': 'Agotado' if sin_stock else 'En stock',
                'en_stock': not sin_stock, 'tienda': 'Gimmick & Co.'
            }
        # Si la página devolvió menos de lo habitual, no hay más
        if len(arts) < 9:
            break

    catalogo = []
    for item in productos.values():
        try:
            d = obtener_pagina(item['url'])
        except Exception:
            continue
        bc = d.find('nav', class_='breadcrumb') or d.find('ol', class_='breadcrumb')
        bc_txt = bc.get_text(' ', strip=True).lower() if bc else ''
        nombre = item['nombre']
        # Solo libros reales: en categoría Libros de Magia, o nombre indica libro; excluir DVDs/kits.
        nombre_l = nombre.lower()
        bc_ok = 'libros de magia' in bc_txt
        nombre_ok = 'libro' in nombre_l or 'book' in nombre_l
        kit = (bool(re.search(r'\b(dvd|dvds|videodescarga|blu-?ray)\b', nombre, re.I))
               or 'baraja-video-online' in item['url'].lower())
        es_libro = (bc_ok or nombre_ok) and not kit
        if not es_libro:
            continue
        h1 = d.find('h1')
        titulo = h1.get_text(' ', strip=True) if h1 else nombre
        short = d.find('div', class_='product-description-short') or d.find('div', id=re.compile('short'))
        desc = d.find('div', class_='product-description')
        short_txt = short.get_text(' ', strip=True) if short else ''
        desc_txt = desc.get_text(' ', strip=True) if desc else ''
        autor = _extraer_autor_libro(titulo, short_txt + ' ' + desc_txt)
        # Fallback: "Nombre · Nombre" al final de la descripción corta (p.ej. Hipnosis desde cero)
        m = re.search(r'([A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñ\-]+(?:\s+[A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñ\-]+){1,3})\s*[·•]\s*([A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñ\-]+(?:\s+[A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñ\-]+){0,3})\s*$', short_txt)
        if m:
            autor_nombres = (m.group(1).strip() + ' y ' + m.group(2).strip()).strip()
            # Preferir si el extractor no encontró nada o encontró solo uno de los nombres
            if not autor or (autor_nombres and autor.lower() in autor_nombres.lower() and autor.lower() != autor_nombres.lower()):
                autor = autor_nombres
        autor = (autor or '').replace('\u00ad', '').replace('Huet-a', 'Hueta').strip()
        item['titulo_completo'] = titulo
        item['es_libro'] = True
        item['autores'] = autor
        catalogo.append(item)

    with open(cache_file, 'w', encoding='utf-8') as f:
        json.dump(catalogo, f, ensure_ascii=False)
    print(f'Cache Gimmick & Co. guardado: {len(catalogo)} libros')
    return catalogo


# ─── API pública ──────────────────────────────────────────────────────────────

def buscar_productos(query: str) -> List[Dict[str, Any]]:
    """Busca en Gimmick & Co. por título y, solo para libros, por autor."""

    cache_file = _GIMMICK_CACHE_FILE
    catalogo = None
    if (os.path.exists(cache_file)
            and time.time() - os.path.getmtime(cache_file) < 86400):
        try:
            with open(cache_file, 'r', encoding='utf-8') as f:
                catalogo = json.load(f)
        except (OSError, json.JSONDecodeError):
            catalogo = None
    if catalogo is None:
        catalogo = _construir_cache_gimmick_and_co(cache_file)
    catalogo = _enriquecer_autores_catalogo(catalogo, cache_file)

    if not query:
        return _buscar_en_sitio_gimmick_and_co(query)

    resultados_sitio = _buscar_en_sitio_gimmick_and_co(query)
    if isinstance(resultados_sitio, str):
        return resultados_sitio

    termino = _normalizar(query)

    def coincide(item):
        titulo = item.get('titulo_completo') or item.get('nombre', '')
        autor = item.get('autores', '')
        return _coincide_producto(termino, titulo, autor, item.get('es_libro'))

    por_url = {p['url']: p for p in catalogo}
    vistos = set()
    resultados = []
    for p in resultados_sitio:
        if p['url'] in vistos:
            continue
        meta = por_url.get(p['url'])
        if meta:
            p['titulo_completo'] = meta.get('titulo_completo', meta['nombre'])
            p['autores'] = meta.get('autores', '')
            p['es_libro'] = True
        if coincide(p):
            resultados.append(p)
            vistos.add(p['url'])

    for p in catalogo:
        if p['url'] in vistos:
            continue
        item = dict(p, titulo_completo=p.get('titulo_completo', p['nombre']))
        if coincide(item):
            resultados.append(item)
            vistos.add(p['url'])

    return resultados


def obtener_detalles(soup: BeautifulSoup, detalles: Dict) -> Dict:
    """Extrae detalles de ficha de Gimmick & Co. (PrestaShop)."""
    h1 = soup.find('h1', class_='h1')
    if h1:
        detalles['nombre_completo'] = h1.get_text(strip=True)

    full_desc = soup.find('div', class_='product-description') or soup.find('div', id='description')
    if full_desc:
        full_text = full_desc.get_text(strip=True, separator=' ')
        detalles['descripcion_completa'] = full_text[:1000] + '...' if len(full_text) > 1000 else full_text

    ref_elem = soup.find('div', class_='product-reference')
    if ref_elem:
        ref_text = ref_elem.get_text(strip=True)
        detalles['sku'] = ref_text.replace('Referencia', '').strip() if 'Referencia' in ref_text else ref_text

    breadcrumb = soup.find('nav', class_='breadcrumb')
    if breadcrumb:
        cats = [a.get_text(strip=True) for a in breadcrumb.find_all('a')]
        if len(cats) > 1:
            detalles['categorias'] = ' > '.join(cats[1:])

    return detalles