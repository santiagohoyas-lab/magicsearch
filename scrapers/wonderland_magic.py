"""Scraper para Wonderland Magic (wonderlandmagic.com)
NOTA: El dominio wonderlandmagic.com redirige a magictricks.com (tienda USA).
El sitio original ya no está operativo. Usa solo caché local (vacía por ahora).
"""

import os
import json
import urllib.request
import urllib.parse
import re
from bs4 import BeautifulSoup
from typing import List, Dict, Any

from .base import (
    _normalizar,
    _coincide_producto,
    _extraer_autor_libro,
    _es_libro_wonderland_magic,
)


# ─── API pública ──────────────────────────────────────────────────────────────

CACHE_FILE = os.path.join(os.path.dirname(__file__), 'wonderland_magic_products_cache.json')

def _construir_cache_wonderland_magic() -> List[Dict]:
    """Construye caché - el sitio original ya no existe (redirige a magictricks.com)."""
    return []

def buscar_productos(query: str) -> List[Dict[str, Any]]:
    """Busca en Wonderland Magic (solo caché local, el sitio ya no está operativo)."""
    # Cargar caché local
    catalogo = []
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, 'r', encoding='utf-8') as f:
                catalogo = json.load(f)
        except (OSError, json.JSONDecodeError):
            catalogo = []
    if not catalogo:
        catalogo = _construir_cache_wonderland_magic()
        with open(CACHE_FILE, 'w', encoding='utf-8') as f:
            json.dump(catalogo, f, ensure_ascii=False)

    if not query:
        return catalogo

    # Usar variantes de sinónimos (cross-language) para filtrado
    from .base import _variantes_sinonimo_termino
    variantes = _variantes_sinonimo_termino(query)

    def coincide(item):
        titulo = item.get('nombre', '')
        for var in variantes:
            if _coincide_producto(var, titulo, '', _es_libro_wonderland_magic(item.get('url', ''), titulo)):
                return True
        return False

    return [p for p in catalogo if coincide(p)] if variantes else list(catalogo)


def obtener_detalles(soup: BeautifulSoup, detalles: Dict) -> Dict:
    """Extrae detalles de ficha de Wonderland Magic (PrestaShop)."""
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