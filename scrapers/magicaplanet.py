"""Scraper para MagicaPlanet (magicaplanet.com)
PrestaShop con categorías específicas (cat 14 = libros).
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
    _extraer_autor_magicaplanet,
    _es_libro_magicaplanet,
)


# ─── Búsqueda en sitio web ────────────────────────────────────────────────────

def _buscar_en_sitio_magicaplanet(query: str) -> Any:
    """Busca en MagicaPlanet usando su buscador."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://magicaplanet.com/busqueda?controller=search&s={query_encoded}"

    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    req = urllib.request.Request(url, headers=headers)

    try:
        with urllib.request.urlopen(req, timeout=timeout_tienda('MagicaPlanet')) as resp:
            html = resp.read().decode('utf-8')
        soup = BeautifulSoup(html, 'html.parser')
        productos = soup.select('article.product-miniature, .js-product-miniature')
        resultados = []

        for item in productos:
            a = item.select_one('.product-title a, h2 a, h3 a')
            if not a:
                continue
            nombre = a.get_text(strip=True)
            href = a.get('href', '')
            if not nombre or not href:
                continue

            img = item.select_one('img')
            imagen = img.get('data-src') or img.get('src') or '' if img else ''

            price = item.select_one('.product-price-and-shipping .price, .price')
            precio = price.get_text(strip=True) if price else 'Consultar'

            stock = 'Consultar'
            en_stock = False
            avail = item.select_one('.product-availability, .availability')
            if avail:
                txt = avail.get_text(strip=True).lower()
                if any(x in txt for x in ['disponible', 'en stock', 'inmediata']):
                    en_stock = True
                    stock = 'En stock'
                elif any(x in txt for x in ['agotado', 'sin stock', 'no disponible']):
                    en_stock = False
                    stock = 'Agotado'

            resultados.append({
                'nombre': nombre, 'precio': precio, 'url': href,
                'imagen': imagen, 'stock': stock, 'en_stock': en_stock,
                'tienda': 'MagicaPlanet'
            })
        return resultados
    except Exception as e:
        return f"Error MagicaPlanet: {e}"


# ─── API pública ──────────────────────────────────────────────────────────────

def buscar_productos(query: str) -> List[Dict[str, Any]]:
    """Busca en MagicaPlanet (no usa caché, búsqueda directa)."""
    resultados = _buscar_en_sitio_magicaplanet(query)
    if isinstance(resultados, str):
        return resultados

    if not query:
        return resultados

    termino = _normalizar(query)

    def coincide(item):
        titulo = item.get('nombre', '')
        return _coincide_producto(termino, titulo, '', _es_libro_magicaplanet(item.get('url', '')))

    return [p for p in resultados if coincide(p)] if termino else list(resultados)


def obtener_detalles(soup: BeautifulSoup, detalles: Dict) -> Dict:
    """Extrae detalles de ficha de MagicaPlanet (PrestaShop)."""
    # Título y autor (solo libros, cat 14)
    h1 = soup.find('h1')
    h1txt = h1.get_text(' ', strip=True) if h1 else ''
    if h1txt:
        detalles['nombre_completo'] = h1txt
    meta = soup.find('meta', attrs={'name': 'description'})
    meta_desc = meta.get('content', '') if meta else ''
    if meta_desc:
        detalles['descripcion_corta'] = meta_desc.strip()
    if _es_libro_magicaplanet(detalles.get('url', '')):
        detalles['autores'] = _extraer_autor_magicaplanet(h1txt, h1txt, meta_desc)

    # Precio
    price_el = soup.select_one('.current-price .price, .product-price, .current-price')
    if price_el:
        detalles['precio_detalle'] = price_el.get_text(strip=True)

    # Disponibilidad
    avail = soup.select_one('#product-availability, .product-availability')
    if avail:
        detalles['disponibilidad'] = avail.get_text(strip=True)

    return detalles