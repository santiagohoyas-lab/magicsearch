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
    """Busca en Tienda Magia Tamariz (WooCommerce)."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://tiendamagiatamariz.com/?s={query_encoded}&post_type=product"

    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    req = urllib.request.Request(url, headers=headers)

    try:
        with urllib.request.urlopen(req, timeout=timeout_tienda('Tienda Magia Tamariz')) as resp:
            html = resp.read().decode('utf-8')
        soup = BeautifulSoup(html, 'html.parser')
        # WooCommerce product selectors - theme-specific (Customizr/czr)
        productos = soup.select('li.product.type-product, li.type-product')
        resultados = []

        for item in productos:
            # Title and link
            a = item.select_one('a.woocommerce-LoopProduct-link, a.woocommerce-loop-product__link')
            if not a:
                continue
            # Title is in h2.woocommerce-loop-product__title
            h2 = item.select_one('h2.woocommerce-loop-product__title')
            nombre = h2.get_text(strip=True) if h2 else a.get_text(strip=True)
            href = a.get('href', '')
            if not nombre or not href:
                continue

            # Image
            img = item.select_one('img')
            imagen = img.get('data-src') or img.get('src') or '' if img else ''

            # Price - prefer amount element (avoid container that includes "IVA Incluido"/stock text)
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
            # Clean WooCommerce screen-reader duplicated price text
            if precio and 'El precio original' in precio:
                ins = item.select_one('.price ins .woocommerce-Price-amount, .price ins .amount')
                if ins:
                    precio = ins.get_text(strip=True)
                else:
                    m = re.findall(r'\d+[.,]\d{2}\s*€', precio)
                    if m:
                        precio = m[-1].strip()
            # Normalize format: "20,00€" -> "20,00 €"
            if precio and precio != 'Consultar':
                m = re.match(r'^(\d+[.,]\d{2})\s*€$', precio)
                if m:
                    precio = f"{m.group(1)} €"

            # Stock - check for .stock.in-stock or .stock.outofstock
            stock = 'Consultar'
            en_stock = False
            avail = item.select_one('.stock, .product-availability')
            if avail:
                txt = avail.get_text(strip=True).lower()
                classes = avail.get('class', [])
                if 'in-stock' in classes or 'in_stock' in txt or 'hay existencias' in txt:
                    en_stock = True
                    stock = 'En stock'
                elif 'outofstock' in classes or 'out-of-stock' in classes or 'agotado' in txt or 'sin stock' in txt:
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

    # Usar variantes de sinónimos (cross-language) para filtrado, como MagicaPlanet
    from .base import _variantes_sinonimo_termino, _normalizar
    variantes = _variantes_sinonimo_termino(query)

    # También añadir palabras sueltas del término normalizado para matching parcial
    termino_norm = _normalizar(query)
    palabras = termino_norm.split()
    for p in palabras:
        if len(p) > 3:
            variantes.append(p)
            # Raíces comunes
            if p.endswith('s'):
                variantes.append(p[:-1])
            if p.endswith('es'):
                variantes.append(p[:-2])
            if p.endswith('ia'):
                variantes.append(p[:-2] + 'i')
            if p.endswith('ía'):
                variantes.append(p[:-2] + 'i')
            # Para palabras compuestas como "cartomagia", extraer la raíz final
            if len(p) > 6:
                # Buscar sufijos comunes: -magia, -logía, -grafía, etc.
                for sufijo in ['magia', 'logia', 'logía', 'grafia', 'grafía', 'terapia', 'manía', 'mania']:
                    if p.endswith(sufijo):
                        variantes.append(sufijo)
                        break
            # Variantes morfológicas específicas español
            if p == 'libro':
                variantes.extend(['librito', 'libros', 'book'])
            if p == 'librito':
                variantes.extend(['libro', 'libros'])
            if p == 'truco':
                variantes.extend(['trucos', 'trick'])
            if p == 'carta':
                variantes.extend(['cartas', 'card', 'carte'])
            if p == 'varita':
                variantes.extend(['varitas', 'wand', 'baguette'])
            if p == 'moneda':
                variantes.extend(['monedas', 'coin'])
            if p == 'espejo':
                variantes.extend(['espejos', 'mirror', 'miroir'])
    
    variantes = list(dict.fromkeys(variantes))

    def coincide(item):
        titulo = item.get('nombre', '')
        titulo_norm = _normalizar(titulo)
        
        # 1. Matching exacto con variantes (incluye sinónimos cross-language)
        for var in variantes:
            if _coincide_producto(var, titulo, '', _es_libro_tienda_magia_tamariz(item.get('url', ''))):
                return True
        
        # 2. Matching por palabras: si alguna palabra significativa del query está en el título
        query_words = [w for w in termino_norm.split() if len(w) > 3]
        titulo_words = set(titulo_norm.split())
        if any(w in titulo_words for w in query_words):
            return True
        
        # 3. Matching por subcadena para variantes largas
        for var in variantes:
            if len(var) > 4 and var in titulo_norm:
                return True
        
        return False

    return [p for p in resultados if coincide(p)]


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