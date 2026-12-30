"""Scraper para MagiaCadabra (magiacadabra.com)
Shopify con caché de productos y parser de precio específico.
"""

import os
import json
import time
import urllib.request
import urllib.parse
import re
import html
from bs4 import BeautifulSoup
from typing import List, Dict, Any

from .base import (
    timeout_tienda,
    _normalizar,
    _coincide_producto,
    _extraer_autor_libro,
    _es_libro_magiacadabra,
    _precio_magiacadabra,
    _enriquecer_autores_catalogo,
)


# ─── Construcción de caché ────────────────────────────────────────────────────

def _construir_cache_magiacadabra(cache_file: str) -> List[Dict]:
    """Construye el caché de MagiaCadabra (Shopify products.json)."""
    base = 'https://magiacadabra.com/products.json'
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    catalogo = []

    try:
        req = urllib.request.Request(base, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout_tienda('MagiaCadabra')) as resp:
            data = json.loads(resp.read().decode('utf-8'))
        products = data.get('products', [])
        for p in products:
            nombre = html.unescape(p.get('title', ''))
            precio = ''
            if p.get('variants'):
                precio = p['variants'][0].get('price', '')
                if precio:
                    precio = _precio_magiacadabra(precio)
            imagen = p.get('image', {}).get('src', '') if p.get('image') else ''
            url = f"https://magiacadabra.com/products/{p.get('handle', '')}"
            catalogo.append({
                'nombre': nombre,
                'precio': precio or 'Consultar',
                'url': url,
                'imagen': imagen,
                'stock': 'En stock' if any(v.get('available', False) for v in p.get('variants', [])) else 'Agotado',
                'en_stock': any(v.get('available', False) for v in p.get('variants', [])),
                'tienda': 'MagiaCadabra',
                'es_libro': _es_libro_magiacabra('', nombre, ''),
                'autores': _extraer_autor_libro(nombre, '')
            })
    except Exception as e:
        print(f'Error construyendo caché MagiaCadabra: {e}')

    with open(cache_file, 'w', encoding='utf-8') as f:
        json.dump(catalogo, f, ensure_ascii=False)
    print(f'Cache MagiaCadabra guardado: {len(catalogo)} productos')
    return catalogo


# ─── Búsqueda en sitio web ────────────────────────────────────────────────────

def _buscar_en_sitio_magiacadabra(query: str) -> Any:
    """Busca en MagiaCadabra usando su buscador Shopify."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://magiacadabra.com/search?q={query_encoded}"

    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    req = urllib.request.Request(url, headers=headers)

    try:
        with urllib.request.urlopen(req, timeout=timeout_tienda('MagiaCadabra')) as resp:
            html = resp.read().decode('utf-8')
        soup = BeautifulSoup(html, 'html.parser')
        productos = soup.select('.product-card, .grid-view-item, .product-item')
        resultados = []

        for item in productos:
            a = item.select_one('a[href*="/products/"]')
            if not a:
                continue
            nombre = a.get_text(strip=True)
            href = a.get('href', '')
            if not nombre or not href:
                continue
            if not href.startswith('http'):
                href = 'https://magiacadabra.com' + href

            img = item.select_one('img')
            imagen = img.get('src') or img.get('data-src') or '' if img else ''
            if imagen.startswith('//'):
                imagen = 'https:' + imagen

            price = item.select_one('.price-item--regular, .price')
            precio = price.get_text(strip=True) if price else 'Consultar'
            if precio != 'Consultar':
                precio = _precio_magiacadabra(precio)

            resultados.append({
                'nombre': nombre, 'precio': precio, 'url': href,
                'imagen': imagen, 'stock': 'Consultar', 'en_stock': True,
                'tienda': 'MagiaCadabra'
            })
        return resultados
    except Exception as e:
        return f"Error MagiaCadabra: {e}"


# ─── API pública ──────────────────────────────────────────────────────────────

def buscar_productos(query: str) -> List[Dict[str, Any]]:
    """Busca en MagiaCadabra."""
    cache_file = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'magiacadabra_products_cache.json')
    catalogo = None
    if (os.path.exists(cache_file)
            and time.time() - os.path.getmtime(cache_file) < 86400):
        try:
            with open(cache_file, 'r', encoding='utf-8') as f:
                catalogo = json.load(f)
        except (OSError, json.JSONDecodeError):
            catalogo = None
    if catalogo is None:
        catalogo = _construir_cache_magiacadabra(cache_file)
    catalogo = _enriquecer_autores_catalogo(catalogo, cache_file)

    if not query:
        return _buscar_en_sitio_magiacadabra(query)

    resultados_sitio = _buscar_en_sitio_magiacadabra(query)
    if isinstance(resultados_sitio, str):
        return resultados_sitio

    termino = _normalizar(query)

    def coincide(item):
        titulo = item.get('nombre', '')
        autor = item.get('autores', '')
        return _coincide_producto(termino, titulo, autor, item.get('es_libro'))

    return [p for p in resultados_sitio if coincide(p)] if termino else list(resultados_sitio)


def obtener_detalles(soup: BeautifulSoup, detalles: Dict) -> Dict:
    """Extrae detalles de ficha de MagiaCadabra (Shopify)."""
    h1 = soup.find('h1')
    if h1:
        detalles['nombre_completo'] = h1.get_text(strip=True)

    # Precio Shopify
    price = soup.select_one('.price-item--regular, .price__regular .price-item, [data-price]')
    if price:
        precio = price.get_text(strip=True)
        detalles['precio_detalle'] = _precio_magiacadabra(precio)

    # Descripción
    desc = soup.select_one('.product__description, .rte, .product-description')
    if desc:
        detalles['descripcion_completa'] = desc.get_text(' ', strip=True)[:1000]

    return detalles