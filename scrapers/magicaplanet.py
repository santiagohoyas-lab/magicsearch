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
    """Busca en MagicaPlanet usando su buscador (POST a 800magicatalog.php)."""
    url = "https://magicaplanet.com/800magicatalog.php"
    data = urllib.parse.urlencode({
        'rec': query,
        'go': 'Voir d\'autres résultats',
        'recdet': '1',
        'ouet': 'et'
    }).encode()

    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Content-Type': 'application/x-www-form-urlencoded',
        'Referer': 'https://magicaplanet.com/'
    }
    req = urllib.request.Request(url, data=data, headers=headers, method='POST')

    try:
        with urllib.request.urlopen(req, timeout=timeout_tienda('MagicaPlanet')) as resp:
            html = resp.read().decode('utf-8')
        soup = BeautifulSoup(html, 'html.parser')
        # Productos están en <article itemscope="" itemtype="http://schema.org/Product">
        productos = soup.select('article[itemtype*="Product"]')
        resultados = []

        for item in productos:
            # Nombre y URL
            h2 = item.select_one('h2.titreRecAffdet a[itemprop="url"]')
            if not h2:
                continue
            nombre_span = h2.select_one('span[itemprop="name"]')
            nombre = nombre_span.get_text(strip=True) if nombre_span else h2.get_text(strip=True)
            href = h2.get('href', '')
            if not nombre or not href:
                continue
            if not href.startswith('http'):
                href = 'https://magicaplanet.com' + href

            # Imagen
            img = item.select_one('img.icoprod[itemprop="image"]')
            imagen = img.get('src', '') if img else ''
            if imagen.startswith('/'):
                imagen = 'https://magicaplanet.com' + imagen

            # Precio
            price_el = item.select_one('[itemprop="price"]')
            if price_el:
                precio = price_el.get_text(strip=True)
                if '€' not in precio:
                    precio = precio + ' €'
            else:
                precio = 'Consultar'

            # Stock: asumimos en stock si tiene precio
            stock = 'En stock'
            en_stock = True

            resultados.append({
                'nombre': nombre, 'precio': precio, 'url': href,
                'imagen': imagen, 'stock': stock, 'en_stock': en_stock,
                'tienda': 'MagicaPlanet'
            })
        return resultados
    except Exception as e:
        return f"Error MagicaPlanet: {e}"


# ─── API pública ──────────────────────────────────────────────────────────────

CACHE_FILE = os.path.join(os.path.dirname(__file__), 'magicaplanet_products_cache.json')


def _cargar_cache_magicaplanet() -> List[Dict]:
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
            if isinstance(data, list):
                return data
        except (OSError, json.JSONDecodeError):
            pass
    return []


def buscar_productos(query: str) -> List[Dict[str, Any]]:
    """Busca en MagicaPlanet.

    La búsqueda del sitio está rota (devuelve catálogo por defecto), así que
    usamos caché local y filtrado.
    """
    catalogo = _cargar_cache_magicaplanet()

    # Fallback: intentar búsqueda en vivo (por si el sitio la arregla) y combinar
    if not catalogo:
        resultados = _buscar_en_sitio_magicaplanet(query)
        if isinstance(resultados, str):
            return resultados
        catalogo = resultados

    if not query:
        return catalogo

    # Usar variantes de sinónimos (cross-language) para filtrado
    from .base import _variantes_sinonimo_termino
    variantes = _variantes_sinonimo_termino(query)

    def coincide(item):
        titulo = item.get('nombre', '')
        autor = item.get('autores', '')
        es_libro = _es_libro_magicaplanet(item.get('url', '')) or bool(item.get('es_libro'))
        # Si hay autor conocido en caché, permitir match por autor aunque no esté marcado como libro
        es_libro_match = es_libro or bool(autor)
        for var in variantes:
            if _coincide_producto(var, titulo, autor, es_libro_match):
                return True
        return False

    return [p for p in catalogo if coincide(p)]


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