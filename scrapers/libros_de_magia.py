"""Scraper para Libros de Magia (librosdemagia.com)
Catálogo propio con caché y búsqueda web.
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


# ─── Caché de libros ──────────────────────────────────────────────────────────

_LIBROS_DE_MAGIA_CACHE_FILE = os.path.join(os.path.dirname(__file__), 'libros_de_magia_products_cache.json')


def _construir_cache_libros_de_magia(cache_file: str) -> List[Dict]:
    """Construye el caché completo del catálogo de Libros de Magia con autores."""
    import os
    import time
    from concurrent.futures import ThreadPoolExecutor

    headers = {'User-Agent': 'Mozilla/5.0'}
    base = 'https://www.librosdemagia.com/catalogo/libros'

    def obtener_pagina(pag):
        url = base + (f'/pagina/{pag}' if pag > 1 else '')
        try:
            req = urllib.request.Request(url, headers=headers)
            html = urllib.request.urlopen(req, timeout=30).read()
            s = BeautifulSoup(html, 'html.parser')
            items = []
            for p in s.select('.product'):
                title_div = p.find('div', class_='product-title')
                h3 = title_div.find('h3') if title_div else None
                if not h3:
                    continue
                a_h3 = h3.find('a')
                nombre = h3.get_text(strip=True)
                href = a_h3.get('href', '') if a_h3 else ''
                if href.startswith('/'):
                    href = f'https://www.librosdemagia.com{href}'

                img_link = p.find('a', class_='product-image')
                if not href and img_link:
                    href = img_link.get('href', '')
                    if href.startswith('/'):
                        href = f'https://www.librosdemagia.com{href}'

                img_elem = p.find('img')
                imagen = img_elem.get('src') if img_elem else ''
                if imagen.startswith('/'):
                    imagen = f'https://www.librosdemagia.com{imagen}'
                elif imagen.startswith('Documentos'):
                    imagen = f'https://www.librosdemagia.com/{imagen}'

                precio_elem = p.select_one('.product-price ins')
                precio = precio_elem.get_text(strip=True) if precio_elem else 'Sin precio'
                if precio and '€' not in precio:
                    precio += ' €'

                items.append({
                    'nombre': nombre, 'precio': precio, 'url': href,
                    'imagen': imagen, 'stock': 'En stock', 'en_stock': True,
                    'tienda': 'Libros de Magia'
                })
            return items
        except Exception:
            return []

    # Descubrir el número total de páginas del catálogo
    try:
        html0 = urllib.request.urlopen(urllib.request.Request(base, headers=headers), timeout=30).read()
        s0 = BeautifulSoup(html0, 'html.parser')
        nums = [int(m.group(1)) for a in s0.find_all('a', href=True)
                if (m := re.search(r'/pagina/(\d+)', a['href']))]
        ultima = max(nums) if nums else 1
    except Exception:
        ultima = 1

    productos = {}
    with ThreadPoolExecutor(max_workers=10) as executor:
        for items in executor.map(obtener_pagina, range(1, ultima + 1)):
            for item in items:
                if item['url']:
                    productos[item['url']] = item

    # Completar el autor desde la ficha ([itemprop="author"])
    def completar_autor(item):
        try:
            req = urllib.request.Request(item['url'], headers=headers)
            with urllib.request.urlopen(req, timeout=30) as response:
                d = BeautifulSoup(response.read(), 'html.parser')
            autor = d.select_one('[itemprop="author"]')
            if autor:
                item['autores'] = autor.get_text(' ', strip=True)
        except Exception:
            pass
        item.setdefault('autores', '')
        # Excluir merchandising (p. ej. tote bags) de la búsqueda por autor
        item['es_libro'] = 'tote bag' not in item['nombre'].lower()
        return item

    with ThreadPoolExecutor(max_workers=12) as executor:
        catalogo = list(executor.map(completar_autor, productos.values()))

    with open(cache_file, 'w', encoding='utf-8') as f:
        json.dump(catalogo, f, ensure_ascii=False)
    print(f'Cache Libros de Magia guardado: {len(catalogo)} productos')
    return catalogo


# ─── Búsqueda en sitio web ────────────────────────────────────────────────────

def _buscar_en_sitio_libros_de_magia(query: str) -> List[Dict]:
    """Usa el buscador del propio sitio (respeta su comportamiento original)."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://www.librosdemagia.com/catalogo/libros/busqueda/{query_encoded}"
    headers = {'User-Agent': 'Mozilla/5.0'}
    req = urllib.request.Request(url, headers=headers)

    try:
        with urllib.request.urlopen(req, timeout=timeout_tienda('Libros de Magia')) as response:
            soup = BeautifulSoup(response.read(), 'html.parser')
        resultados = []

        for p in soup.select('.product'):
            title_div = p.find('div', class_='product-title')
            h3 = title_div.find('h3') if title_div else None
            if h3:
                nombre = h3.get_text(strip=True)
                a_h3 = h3.find('a')
                href = a_h3.get('href', '') if a_h3 else ''
            else:
                nombre = title_div.get_text(strip=True) if title_div else "Sin nombre"
                href = ''

            if href.startswith('/'):
                href = f'https://www.librosdemagia.com{href}'

            img_link = p.find('a', class_='product-image')
            if not href and img_link:
                href = img_link.get('href', '')
                if href.startswith('/'):
                    href = f'https://www.librosdemagia.com{href}'

            img_elem = p.find('img')
            imagen = img_elem.get('src') if img_elem else ''
            if imagen.startswith('/'):
                imagen = f'https://www.librosdemagia.com{imagen}'
            elif imagen.startswith('Documentos'):
                imagen = f'https://www.librosdemagia.com/{imagen}'

            precio_elem = p.select_one('.product-price ins')
            precio = precio_elem.get_text(strip=True) if precio_elem else 'Sin precio'
            if precio and '€' not in precio:
                precio += ' €'

            resultados.append({
                'nombre': nombre, 'precio': precio, 'url': href,
                'imagen': imagen, 'stock': 'En stock', 'en_stock': True,
                'tienda': 'Libros de Magia'
            })
        return resultados
    except Exception:
        return []


# ─── API pública ──────────────────────────────────────────────────────────────

def buscar_productos(query: str) -> List[Dict[str, Any]]:
    """Busca en Libros de Magia por título y, solo si es libro, por autor."""
    cache_file = _LIBROS_DE_MAGIA_CACHE_FILE
    catalogo = None
    if (os.path.exists(cache_file)
            and time.time() - os.path.getmtime(cache_file) < 86400):
        try:
            with open(cache_file, 'r', encoding='utf-8') as f:
                catalogo = json.load(f)
        except (OSError, json.JSONDecodeError):
            catalogo = None
    if catalogo is None:
        catalogo = _construir_cache_libros_de_magia(cache_file)
    catalogo = _enriquecer_autores_catalogo(catalogo, cache_file)

    if not query:
        return catalogo

    # 1) Resultados del buscador del sitio (p. ej. "jose que soy yo" -> "Jose QueSoyYo")
    resultados = _buscar_en_sitio_libros_de_magia(query)
    por_url = {p['url']: p for p in catalogo}
    vistos = set()
    for p in resultados:
        vistos.add(p['url'])
        # Enriquecer con autor/es_libro del cache cuando esté disponible
        meta = por_url.get(p['url'])
        if meta:
            p['autores'] = meta.get('autores', '')
            p['es_libro'] = meta.get('es_libro', True)

    # 2) Coincidencias adicionales por título o autor desde el cache completo
    termino = _normalizar(query)
    for p in catalogo:
        if p['url'] in vistos:
            continue
        coincide = _coincide_producto(termino, p['nombre'],
                                      p.get('autores', ''), p.get('es_libro'))
        if coincide:
            resultados.append(dict(p))
            vistos.add(p['url'])

    return resultados


def obtener_detalles(soup: BeautifulSoup, detalles: Dict) -> Dict:
    """Extrae detalles de ficha de Libros de Magia."""
    # Nombre (del breadcrumb)
    breadcrumb = soup.find('nav', class_='breadcrumb')
    if breadcrumb:
        links = breadcrumb.find_all('a')
        if len(links) >= 2:
            detalles['nombre_completo'] = links[-1].get_text(strip=True)

    autor_elem = soup.select_one('[itemprop="author"]')
    if autor_elem:
        detalles['autores'] = autor_elem.get_text(' ', strip=True)

    # Descripción: está en el primer .product
    main_product = soup.select_one('.product')
    if main_product:
        text = main_product.get_text(separator=' ', strip=True)

        # Extraer información estructurada del libro
        # El texto incluye: título, autor, ISBN, precio, año, traducción, etc.

        # ISBN está presente como número de 13 dígitos
        isbn_match = re.search(r'\d{13}', text)
        if isbn_match:
            detalles['sku'] = isbn_match.group()

        # Año de edición
        year_match = re.search(r'Año de Edición:\s*(\d{4})', text)
        if year_match:
            detalles['año_edicion'] = year_match.group(1)

        # Traductor
        trad_match = re.search(r'Traducción:\s*([^\s]+)', text)
        if trad_match:
            detalles['traductor'] = trad_match.group(1)

        # Tipo de libro/categoría (palabras clave al final)
        keywords = re.findall(r'(English|Cartomagia|Magia de Cerca|Monedas|Astrología|Cartomagia|Ventilación)', text)
        if keywords:
            detalles['categorias'] = ', '.join(keywords)

        # Formato (hardcover, tamaño)
        format_match = re.search(r'Binding:\s*(\w+),\s*Format:\s*([^,\s]+)', text)
        if format_match:
            detalles['formato'] = format_match.group(1)
            detalles['tamaño'] = format_match.group(2)

        # Descripción completa (parte final del texto, después de los datos técnicos)
        # Buscar después de "Descripción"
        desc_parts = text.split('Descripción', 1)
        if len(desc_parts) > 1:
            desc_text = desc_parts[1].strip()
            detalles['descripcion_completa'] = desc_text[:1000] + '...' if len(desc_text) > 1000 else desc_text

    return detalles