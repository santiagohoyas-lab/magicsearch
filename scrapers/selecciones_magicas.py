"""Scraper para Selecciones Mágicas (seleccionesmagicas.com)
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
    _es_libro_selecciones_magicas,
    _curl_cffi_get,
)


# ─── Búsqueda en sitio web ────────────────────────────────────────────────────

def _buscar_en_sitio_selecciones_magicas(query: str) -> Any:
    """Busca en Selecciones Mágicas usando su buscador."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://seleccionesmagicas.com/es/buscar?controller=search&orderby=position&orderway=desc&search_query={query_encoded}"

    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    req = urllib.request.Request(url, headers=headers)

    try:
        html_text = None
        try:
            with urllib.request.urlopen(req, timeout=timeout_tienda('Selecciones Mágicas')) as resp:
                html_text = resp.read().decode('utf-8', errors='ignore')
        except Exception:
            html_text = _curl_cffi_get(url, timeout=timeout_tienda('Selecciones Mágicas'))
        if not html_text:
            return "Error Selecciones Mágicas: no se pudo obtener resultados"

        soup = BeautifulSoup(html_text, 'html.parser')
        # PrestaShop 1.6 (.ajax_block_product) y 1.7 (.product-miniature)
        productos = soup.select('li.ajax_block_product, article.product-miniature, .js-product-miniature')
        resultados = []

        for item in productos:
            a = item.select_one('a.product-name, .product-title a, h5 a, h3 a, h2 a')
            if not a:
                continue
            nombre = a.get_text(strip=True)
            href = a.get('href', '')
            if not nombre or not href:
                continue
            if href.startswith('/'):
                href = 'https://seleccionesmagicas.com' + href

            img = item.select_one('img')
            imagen = ''
            if img:
                imagen = img.get('data-src') or img.get('src') or ''
            if imagen.startswith('/'):
                imagen = 'https://seleccionesmagicas.com' + imagen

            price = item.select_one('.right-block .price, .content_price .price, .product-price-and-shipping .price, .price')
            precio = price.get_text(strip=True) if price else 'Consultar'
            if precio and precio != 'Consultar':
                m = re.search(r'(\d+[.,]\d{2})\s*€', precio)
                if m:
                    precio = f"{m.group(1)} €"

            stock = 'Consultar'
            en_stock = None
            avail = item.select_one('.available-now, .unavailable, .product-availability, .availability')
            if avail:
                txt = avail.get_text(strip=True).lower()
                classes = ' '.join(avail.get('class', []))
                if 'unavailable' in classes or 'agotado' in txt or 'sin stock' in txt or 'no disponible' in txt:
                    en_stock = False
                    stock = 'Agotado'
                elif 'available-now' in classes or 'disponible' in txt or 'en stock' in txt:
                    en_stock = True
                    stock = 'En stock'

            resultados.append({
                'nombre': nombre, 'precio': precio, 'url': href,
                'imagen': imagen, 'stock': stock, 'en_stock': en_stock,
                'tienda': 'Selecciones Mágicas'
            })
        return resultados
    except Exception as e:
        return f"Error Selecciones Mágicas: {e}"


# ─── API pública ──────────────────────────────────────────────────────────────

def buscar_productos(query: str) -> List[Dict[str, Any]]:
    """Busca en Selecciones Mágicas."""
    resultados = _buscar_en_sitio_selecciones_magicas(query)
    if isinstance(resultados, str):
        return resultados

    if not query:
        return resultados

    termino = _normalizar(query)

    def coincide(item):
        titulo = item.get('nombre', '')
        return _coincide_producto(termino, titulo, '', _es_libro_selecciones_magicas(item.get('url', ''), titulo))

    filtrados = [p for p in resultados if coincide(p)] if termino else list(resultados)
    # Confiar en el buscador del sitio si el filtro local no reconoce autor en el título
    return filtrados if filtrados else list(resultados)


def obtener_detalles(soup: BeautifulSoup, detalles: Dict) -> Dict:
    """Extrae detalles de ficha de Selecciones Mágicas (PrestaShop)."""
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