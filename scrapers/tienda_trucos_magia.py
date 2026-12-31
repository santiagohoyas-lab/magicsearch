"""Scraper para Tienda Trucos Magia (tiendatrucosmagia.com)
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
    _es_libro_tiendatrucosmagia,
)


# ─── Búsqueda en sitio web ────────────────────────────────────────────────────

def _buscar_en_sitio_tienda_trucos_magia(query: str) -> Any:
    """Busca en Tienda Trucos Magia (WooCommerce)."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://tiendatrucosmagia.com/?s={query_encoded}&post_type=product"

    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    req = urllib.request.Request(url, headers=headers)

    try:
        with urllib.request.urlopen(req, timeout=timeout_tienda('Tienda Trucos Magia')) as resp:
            html = resp.read().decode('utf-8')
        soup = BeautifulSoup(html, 'html.parser')
        # WooCommerce product selectors
        productos = soup.select('li.product, .product-item, article.product, .wc-block-grid__product')
        resultados = []

        for item in productos:
            # Prefer specific title element to avoid grabbing categories/price from wrapper links
            title_el = item.select_one(
                '.woocommerce-loop-product__title, '
                'h2.woocommerce-loop-product__title, '
                '.product-title, '
                'h2 a, h3 a, h2, h3'
            )
            link_el = item.select_one('a.woocommerce-LoopProduct-link, a.woocommerce-loop-product__link, h2 a, h3 a, a[href*="/product/"]')
            if not link_el:
                link_el = item.select_one('a[href]')
            if not link_el:
                continue

            nombre = ''
            if title_el:
                nombre = title_el.get_text(strip=True)
            if not nombre:
                nombre = link_el.get_text(strip=True)
            href = link_el.get('href', '')
            if not nombre or not href:
                continue

            img = item.select_one('img')
            imagen = img.get('data-src') or img.get('src') or '' if img else ''

            # Prefer sale price (ins) over original (del); avoid screen-reader text
            price_el = (
                item.select_one('.price ins .woocommerce-Price-amount')
                or item.select_one('.price ins .amount')
                or item.select_one('.price > .woocommerce-Price-amount')
                or item.select_one('.price > .amount')
                or item.select_one('.price .woocommerce-Price-amount')
                or item.select_one('.price .amount')
                or item.select_one('.product-price')
                or item.select_one('.price')
            )
            precio = price_el.get_text(strip=True) if price_el else 'Consultar'
            if precio and 'El precio original' in precio:
                ins = item.select_one('.price ins .woocommerce-Price-amount, .price ins .amount')
                if ins:
                    precio = ins.get_text(strip=True)
                else:
                    m = re.findall(r'\d+[.,]\d{2}\s*€', precio)
                    if m:
                        precio = m[-1].strip()
            if precio and precio != 'Consultar':
                m = re.match(r'^(\d+[.,]\d{2})\s*€$', precio)
                if m:
                    precio = f"{m.group(1)} €"

            # Defensive cleanup: remove price accidentally concatenated into title
            if nombre and precio and precio != 'Consultar':
                nombre_clean = nombre
                if nombre_clean.endswith(precio):
                    nombre_clean = nombre_clean[: -len(precio)].strip()
                precio_compact = precio.replace(' ', '')
                if nombre_clean.endswith(precio_compact):
                    nombre_clean = nombre_clean[: -len(precio_compact)].strip()
                nombre_clean = re.sub(r'(\d+[.,]\d{2}\s*€\s*)+$', '', nombre_clean).strip()
                if nombre_clean:
                    nombre = nombre_clean

            stock = 'Consultar'
            en_stock = False
            avail = item.select_one('.stock, .product-availability, .availability')
            if avail:
                txt = avail.get_text(strip=True).lower()
                classes = avail.get('class', [])
                if 'in-stock' in classes or 'in_stock' in txt or 'hay existencias' in txt or 'disponible' in txt:
                    en_stock = True
                    stock = 'En stock'
                elif 'outofstock' in classes or 'out-of-stock' in classes or 'agotado' in txt or 'sin stock' in txt or 'sold out' in txt:
                    en_stock = False
                    stock = 'Agotado'

            resultados.append({
                'nombre': nombre, 'precio': precio, 'url': href,
                'imagen': imagen, 'stock': stock, 'en_stock': en_stock,
                'tienda': 'Tienda Trucos Magia'
            })
        return resultados
    except Exception as e:
        return f"Error Tienda Trucos Magia: {e}"


# ─── API pública ──────────────────────────────────────────────────────────────

def buscar_productos(query: str) -> List[Dict[str, Any]]:
    """Busca en Tienda Trucos Magia."""
    resultados = _buscar_en_sitio_tienda_trucos_magia(query)
    if isinstance(resultados, str):
        return resultados

    if not query:
        return resultados

    termino = _normalizar(query)

    def coincide(item):
        titulo = item.get('nombre', '')
        return _coincide_producto(termino, titulo, '', _es_libro_tiendatrucosmagia(item.get('url', ''), titulo))

    return [p for p in resultados if coincide(p)] if termino else list(resultados)


def obtener_detalles(soup: BeautifulSoup, detalles: Dict) -> Dict:
    """Extrae detalles de ficha de Tienda Trucos Magia (PrestaShop)."""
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