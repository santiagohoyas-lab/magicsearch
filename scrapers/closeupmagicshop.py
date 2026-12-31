"""Scraper para CloseUpMagicShop (closeupmagicshop.com)
PrestaShop con módulo iqitsearch. Búsqueda en vivo con fallback a caché.
"""

import os
import json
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
    _curl_cffi_get,
)


# ─── Búsqueda en sitio web ────────────────────────────────────────────────────

def _buscar_en_sitio_closeupmagicshop(query: str) -> Any:
    """Busca en CloseUpMagicShop (PrestaShop con módulo iqitsearch)."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://www.closeupmagicshop.com/module/iqitsearch/searchiqit?s={query_encoded}"

    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Referer': 'https://www.closeupmagicshop.com/',
    }
    req = urllib.request.Request(url, headers=headers)

    try:
        html_text = None
        try:
            with urllib.request.urlopen(req, timeout=timeout_tienda('CloseUpMagicShop')) as resp:
                html_text = resp.read().decode('utf-8')
        except Exception:
            html_text = _curl_cffi_get(url, timeout=timeout_tienda('CloseUpMagicShop'))
        if not html_text:
            return "Error CloseUpMagicShop: no se pudo obtener resultados"
        soup = BeautifulSoup(html_text, 'html.parser')
        # PrestaShop product selectors
        productos = soup.select('.product-miniature, .js-product-miniature, .product-item, article.product')
        resultados = []

        for item in productos:
            a = item.select_one('a.product-title, .product-title a, h2 a, h3 a, a[href*="/product/"]')
            if not a:
                continue
            nombre = a.get_text(strip=True)
            href = a.get('href', '')
            if not nombre or not href:
                continue
            if not href.startswith('http'):
                href = 'https://www.closeupmagicshop.com' + ('/' if not href.startswith('/') else '') + href

            img = item.select_one('img')
            imagen = img.get('data-src') or img.get('src') or '' if img else ''
            if imagen.startswith('//'):
                imagen = 'https:' + imagen

            price = item.select_one('.product-price-and-shipping .price, .price, .product-price')
            precio = price.get_text(strip=True) if price else 'Consultar'

            stock = 'Consultar'
            en_stock = True
            avail = item.select_one('.product-availability, .availability, .stock')
            if avail:
                txt = avail.get_text(strip=True).lower()
                if any(x in txt for x in ['agotado', 'sin stock', 'out of stock', 'no disponible']):
                    en_stock = False
                    stock = 'Agotado'
                elif any(x in txt for x in ['disponible', 'en stock', 'ultimas unidades', 'últimas unidades', 'pocas unidades', 'in stock', 'inmediata']):
                    en_stock = True
                    stock = 'En stock'

            resultados.append({
                'nombre': nombre, 'precio': precio, 'url': href,
                'imagen': imagen, 'stock': stock, 'en_stock': en_stock,
                'tienda': 'CloseUpMagicShop'
            })
        return resultados
    except Exception as e:
        return f"Error CloseUpMagicShop: {e}"


# ─── API pública ──────────────────────────────────────────────────────────────

CACHE_FILE = os.path.join(os.path.dirname(__file__), 'closeupmagicshop_products_cache.json')

def buscar_productos(query: str) -> List[Dict[str, Any]]:
    """Busca en CloseUpMagicShop con fallback a caché."""
    # Intentar búsqueda en vivo
    resultados_sitio = _buscar_en_sitio_closeupmagicshop(query)
    
    # Si falla (Cloudflare/bloqueo), usar caché local
    if isinstance(resultados_sitio, str):
        catalogo = []
        if os.path.exists(CACHE_FILE):
            try:
                with open(CACHE_FILE, 'r', encoding='utf-8') as f:
                    catalogo = json.load(f)
            except (OSError, json.JSONDecodeError):
                catalogo = []
        resultados_sitio = catalogo

    if not query:
        return resultados_sitio
    
    # Usar variantes de sinónimos (cross-language) para filtrado
    from .base import _variantes_sinonimo_termino
    variantes = _variantes_sinonimo_termino(query)

    def coincide(item):
        titulo = item.get('nombre', '')
        autor = item.get('autores', '')
        for var in variantes:
            if _coincide_producto(var, titulo, autor, item.get('es_libro')):
                return True
        return False

    return [p for p in resultados_sitio if coincide(p)] if variantes else list(resultados_sitio)


def obtener_detalles(soup: BeautifulSoup, detalles: Dict) -> Dict:
    """Extrae detalles de ficha de CloseUpMagicShop (Shopify)."""
    h1 = soup.find('h1')
    if h1:
        detalles['nombre_completo'] = h1.get_text(strip=True)

    # Precio Shopify
    price = soup.select_one('.price-item--regular, .price__regular .price-item, [data-price]')
    if price:
        detalles['precio_detalle'] = price.get_text(strip=True)

    # Descripción
    desc = soup.select_one('.product__description, .rte, .product-description')
    if desc:
        detalles['descripcion_completa'] = desc.get_text(' ', strip=True)[:1000]

    return detalles