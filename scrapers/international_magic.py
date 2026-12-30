"""Scraper para International Magic (internationalmagic.com)
Sitio UK clásico con búsqueda y parser de precio en £.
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
    _es_libro_international_magic,
    _precio_international_magic,
)


# ─── Búsqueda en sitio web ────────────────────────────────────────────────────

def _buscar_en_sitio_international_magic(query: str) -> Any:
    """Busca en International Magic usando su buscador."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://www.internationalmagic.com/search?q={query_encoded}"

    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    req = urllib.request.Request(url, headers=headers)

    try:
        with urllib.request.urlopen(req, timeout=timeout_tienda('International Magic')) as resp:
            html = resp.read().decode('utf-8')
        soup = BeautifulSoup(html, 'html.parser')
        productos = soup.select('.product-item, .product-grid-item, .item')
        resultados = []

        for item in productos:
            a = item.select_one('a[href*="/product/"], a[href*="/item/"]')
            if not a:
                continue
            nombre = a.get_text(strip=True)
            href = a.get('href', '')
            if not nombre or not href:
                continue
            if not href.startswith('http'):
                href = 'https://www.internationalmagic.com' + href

            img = item.select_one('img')
            imagen = img.get('src') or img.get('data-src') or '' if img else ''
            if imagen.startswith('//'):
                imagen = 'https:' + imagen

            price = item.select_one('.price, .product-price')
            precio = price.get_text(strip=True) if price else 'Consultar'
            if precio != 'Consultar':
                precio = _precio_international_magic(precio)

            resultados.append({
                'nombre': nombre, 'precio': precio, 'url': href,
                'imagen': imagen, 'stock': 'Consultar', 'en_stock': True,
                'tienda': 'International Magic'
            })
        return resultados
    except Exception as e:
        return f"Error International Magic: {e}"


# ─── API pública ──────────────────────────────────────────────────────────────

def buscar_productos(query: str) -> List[Dict[str, Any]]:
    """Busca en International Magic (UK)."""
    resultados = _buscar_en_sitio_international_magic(query)
    if isinstance(resultados, str):
        return resultados

    if not query:
        return resultados

    termino = _normalizar(query)

    def coincide(item):
        titulo = item.get('nombre', '')
        return _coincide_producto(termino, titulo, '', _es_libro_international_magic('', titulo))

    return [p for p in resultados if coincide(p)] if termino else list(resultados)


def obtener_detalles(soup: BeautifulSoup, detalles: Dict) -> Dict:
    """Extrae detalles de ficha de International Magic."""
    h1 = soup.find('h1')
    if h1:
        detalles['nombre_completo'] = h1.get_text(strip=True)

    # Precio en £
    price = soup.select_one('.price, .product-price, .product__price')
    if price:
        precio = price.get_text(strip=True)
        detalles['precio_detalle'] = _precio_international_magic(precio)

    # Descripción
    desc = soup.select_one('.description, .product-description, .rte')
    if desc:
        detalles['descripcion_completa'] = desc.get_text(' ', strip=True)[:1000]

    return detalles