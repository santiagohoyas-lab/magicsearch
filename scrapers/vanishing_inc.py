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

from .playwright_workers import _vi_pw_fetch_html


# ─── Búsqueda en sitio web ────────────────────────────────────────────────────

def _buscar_en_sitio_vanishing_inc(query: str) -> Any:
    """Busca en Vanishing Inc. usando su buscador Shopify."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://www.vanishingincmagic.co.uk/search?q={query_encoded}"

    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    req = urllib.request.Request(url, headers=headers)

    try:
        with urllib.request.urlopen(req, timeout=timeout_tienda('Vanishing Inc.')) as resp:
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
                href = 'https://www.vanishingincmagic.co.uk' + href

            img = item.select_one('img')
            imagen = img.get('src') or img.get('data-src') or '' if img else ''
            if imagen.startswith('//'):
                imagen = 'https:' + imagen

            price = item.select_one('.price-item--regular, .price')
            precio = price.get_text(strip=True) if price else 'Consultar'
            if precio != 'Consultar':
                precio = _precio_alakazam(precio)

            resultados.append({
                'nombre': nombre, 'precio': precio, 'url': href,
                'imagen': imagen, 'stock': 'Consultar', 'en_stock': True,
                'tienda': 'Vanishing Inc.'
            })
        return resultados
    except Exception as e:
        return f"Error Vanishing Inc.: {e}"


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
        html = _vi_pw_fetch_html(url, wait_ms=3000)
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