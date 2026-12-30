"""Scraper para Tienda Magia Tamariz (tiendamagiatamariz.com)
PrestaShop con caché de productos.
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
    _es_libro_tienda_magia_tamariz,
)


# ─── Búsqueda en sitio web ────────────────────────────────────────────────────

def _buscar_en_sitio_tienda_magia_tamariz(query: str) -> Any:
    """Busca en Tienda Magia Tamariz usando su buscador."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://tiendamagiatamariz.com/busqueda?controller=search&s={query_encoded}"

    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    req = urllib.request.Request(url, headers=headers)

    try:
        with urllib.request.urlopen(req, timeout=timeout_tienda('Tienda Magia Tamariz')) as resp:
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
                'tienda': 'Tienda Magia Tamariz'
            })
        return resultados
    except Exception as e:
        return f"Error Tienda Magia Tamariz: {e}"


# ─── API pública ──────────────────────────────────────────────────────────────

def buscar_productos(query: str) -> List[Dict[str, Any]]:
    """Busca en Tienda Magia Tamariz."""
    resultados = _buscar_en_sitio_tienda_magia_tamariz(query)
    if isinstance(resultados, str):
        return resultados

    if not query:
        return resultados

    termino = _normalizar(query)

    def coincide(item):
        titulo = item.get('nombre', '')
        return _coincide_producto(termino, titulo, '', _es_libro_tienda_magia_tamariz(item.get('url', ''), titulo))

    return [p for p in resultados if coincide(p)] if termino else list(resultados)


def obtener_detalles(soup: BeautifulSoup, detalles: Dict) -> Dict:
    """Extrae detalles de ficha de Tienda Magia Tamariz (PrestaShop)."""
    h1 = soup.find('h1', class_='h1')
    if h1:
        detalles['nombre_completo'] = h1.get_text(strip=True)

    short_desc = soup.find('div', id=re.compile(r'product-description-short')) or soup.find('div', class_='product-description-short')
    if short_desc:
        detalles['descripcion_corta'] = short_desc.get_text(strip=True)

    full_desc = soup.find('div', class_='product-description') or soup.find('div', id='description')
    if full_desc:
        full_text = full_desc.get_text(strip=True, separator=' ')
        detalles['descripcion_completa'] = full_text[:1000] + '...' if len(full_text) > 1000 else full_text

    ref_elem = soup.find('div', class_='product-reference')
    if ref_elem:
        detalles['sku'] = ref_elem.get_text(strip=True).replace('Referencia', '').strip()

    breadcrumb = soup.find('nav', class_='breadcrumb')
    if breadcrumb:
        cats = [a.get_text(strip=True) for a in breadcrumb.find_all('a')]
        if len(cats) > 1:
            detalles['categorias'] = ' > '.join(cats[1:])

    price_el = soup.select_one('.current-price .price, .product-price, .current-price')
    if price_el:
        detalles['precio_detalle'] = price_el.get_text(strip=True)

    avail = soup.select_one('#product-availability, .product-availability')
    if avail:
        detalles['disponibilidad'] = avail.get_text(strip=True)

    return detalles