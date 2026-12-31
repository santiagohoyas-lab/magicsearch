"""Scraper para Vanishing Inc. (vanishingincmagic.co.uk)
Shopify UK con Cloudflare - requiere Playwright para detalles.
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
    _extraer_autor_vanishing_inc,
    _es_libro_vanishing_inc,
    _precio_alakazam,
)

from .playwright_workers import _vi_pw_fetch_html_wait_products


# ─── Búsqueda en sitio web ────────────────────────────────────────────────────

def _buscar_en_sitio_vanishing_inc(query: str) -> Any:
    """Busca en Vanishing Inc. usando Playwright (Cloudflare/JS-rendered)."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://www.vanishingincmagic.co.uk/search?q={query_encoded}"

    try:
        html = _vi_pw_fetch_html_wait_products(url, wait_ms=5000)
    except Exception as e:
        return f"Error Vanishing Inc. Playwright: {e}"

    soup = BeautifulSoup(html, 'html.parser')
    # Vanishing Inc. search results: products are <a> links scattered in the page
    # with hrefs like /category/product-name/ and class "group block"
    # (not in a specific grid container)
    resultados = []
    seen_urls = set()
    
    # Find all <a> links that look like product pages
    all_links = soup.select('a[href]')
    for a in all_links:
        a_cls = ' '.join(a.get('class', []))
        # Only process links with "group" class (not "group/item" which is for categories)
        if 'group' not in a_cls or 'group/item' in a_cls:
            continue
        
        href = a.get('href', '')
        if not href or href in seen_urls:
            continue
        
        # Verify it's a product URL: /category/product-name/
        if href.startswith('/') and href.count('/') >= 2:
            parts = href.strip('/').split('/')
            if len(parts) >= 2:
                first_part = parts[0]
                last_part = parts[-1]
                # Skip system pages
                if first_part in ('search', 'cart', 'account', 'currency', 'faqs', 'collections', 'blogs', 'pages', 'policies', 'apps', 'cdn-cgi'):
                    continue
                # Products have dashes in the last segment
                if '-' not in last_part:
                    continue
                
                nombre = a.get_text(strip=True)
                if not nombre:
                    continue
                if not href.startswith('http'):
                    href = 'https://www.vanishingincmagic.co.uk' + href
                
                seen_urls.add(href)
                
                # Extract image and price from the product link container
                imagen = ''
                precio = 'Consultar'
                
                img = a.select_one('img')
                if img:
                    imagen = img.get('src') or img.get('data-src') or ''
                    if imagen.startswith('//'):
                        imagen = 'https:' + imagen
                
                price = a.select_one('.price, [class*="price"], [data-price]')
                if price:
                    precio = price.get_text(strip=True)
                    if precio != 'Consultar':
                        precio = _precio_alakazam(precio)
                
                resultados.append({
                    'nombre': nombre, 'precio': precio, 'url': href,
                    'imagen': imagen, 'stock': 'Consultar', 'en_stock': True,
                    'tienda': 'Vanishing Inc.'
                })
    return resultados


# ─── API pública ──────────────────────────────────────────────────────────────

def buscar_productos(query: str) -> List[Dict[str, Any]]:
    """Busca en Vanishing Inc. (UK)."""
    resultados = _buscar_en_sitio_vanishing_inc(query)
    if isinstance(resultados, str):
        return resultados

    if not query:
        return resultados

    termino = _normalizar(query)

    def coincide(item):
        titulo = item.get('nombre', '')
        return _coincide_producto(termino, titulo, '', _es_libro_vanishing_inc('', titulo))

    return [p for p in resultados if coincide(p)] if termino else list(resultados)


def obtener_detalles(url: str, detalles: Dict) -> Dict:
    """Extrae detalles de ficha de Vanishing Inc. usando Playwright."""
    # Vanishing Inc. usa Cloudflare, necesitamos Playwright
    try:
        html = _vi_pw_fetch_html_wait_products(url, wait_ms=3000)
    except Exception as e:
        return {'error': f'No se pudo obtener HTML con Playwright: {e}'}

    soup = BeautifulSoup(html, 'html.parser')

    h1 = soup.find('h1')
    if h1:
        detalles['nombre_completo'] = h1.get_text(strip=True)

    # Subtítulo con autor (Shopify)
    subtitulo = soup.select_one('h2.product__subtitle, .product__subtitle, .product-subtitle')
    if subtitulo:
        detalles['descripcion_corta'] = subtitulo.get_text(strip=True)
        detalles['autores'] = _extraer_autor_vanishing_inc(subtitulo.get_text(strip=True), detalles.get('nombre_completo', ''))

    # Precio
    price = soup.select_one('.price-item--regular, .price__regular .price-item, [data-price]')
    if price:
        precio = price.get_text(strip=True)
        detalles['precio_detalle'] = _precio_alakazam(precio)

    # Descripción
    desc = soup.select_one('.product__description, .rte, .product-description')
    if desc:
        detalles['descripcion_completa'] = desc.get_text(' ', strip=True)[:1000]

    return detalles