"""
Scraper para Magia Estudio (magiaestudio.com)
WooCommerce (WordPress) con búsqueda en vivo y fallback a caché.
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

def _buscar_en_sitio_magia_estudio(query: str) -> Any:
    """Busca en Magia Estudio (WooCommerce) usando su buscador."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://magiaestudio.com/?s={query_encoded}&post_type=product"
    
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    req = urllib.request.Request(url, headers=headers)
    
    try:
        html_text = None
        try:
            with urllib.request.urlopen(req, timeout=timeout_tienda('Magia Estudio')) as resp:
                html_text = resp.read().decode('utf-8')
        except Exception:
            html_text = _curl_cffi_get(url, timeout=timeout_tienda('Magia Estudio'))
        if not html_text:
            return "Error Magia Estudio: no se pudo obtener resultados"
        soup = BeautifulSoup(html_text, 'html.parser')
        # WooCommerce product selectors
        # WooCommerce product selectors - Magia Estudio uses product-col wrappers
        productos = soup.select('li.product, .product-col.product, .product-type-simple, .product-type-variable, article.product')
        resultados = []
        
        for item in productos:
            # Magia Estudio uses .product-loop-title for product links
            a = item.select_one('a.product-loop-title, a.woocommerce-LoopProduct-link, .product-title a, h2 a, h3 a, a[href*="/product/"]')
            if not a:
                continue
            nombre = a.get_text(strip=True)
            href = a.get('href', '')
            if not nombre or not href:
                continue
            
            img = item.select_one('img')
            imagen = img.get('data-src') or img.get('src') or '' if img else ''
            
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
            
            stock = 'Consultar'
            en_stock = True
            avail = item.select_one('.stock, .availability, .product-stock')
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
                'tienda': 'Magia Estudio'
            })
        return resultados
    except Exception as e:
        return f"Error Magia Estudio: {e}"


# ─── API pública ──────────────────────────────────────────────────────────────

CACHE_FILE = os.path.join(os.path.dirname(__file__), 'magia_estudio_products_cache.json')

def buscar_productos(query: str) -> List[Dict[str, Any]]:
    """Busca en Magia Estudio (WooCommerce) con fallback a caché."""
    # Intentar búsqueda en vivo
    resultados_sitio = _buscar_en_sitio_magia_estudio(query)
    
    # Si falla (sitio caído), usar caché local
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
    """Extrae detalles de ficha de Magia Estudio (PrestaShop)."""
    # Nombre
    h1 = soup.find('h1', class_='h1')
    if h1: 
        detalles['nombre_completo'] = h1.get_text(strip=True)
    
    # Descripción corta
    short_desc = soup.find('div', id=re.compile(r'product-description-short')) or soup.find('div', class_='product-description-short')
    if short_desc: 
        detalles['descripcion_corta'] = short_desc.get_text(strip=True)
    
    # Descripción completa
    full_desc = soup.find('div', class_='product-description') or soup.find('div', id='description')
    if full_desc:
        full_text = full_desc.get_text(strip=True, separator=' ')
        detalles['descripcion_completa'] = full_text[:1000] + '...' if len(full_text) > 1000 else full_text
    
    # Referencia
    ref_elem = soup.find('div', class_='product-reference')
    if ref_elem: 
        detalles['sku'] = ref_elem.get_text(strip=True).replace('Referencia', '').strip()
    
    # Categorías
    breadcrumb = soup.find('nav', class_='breadcrumb')
    if breadcrumb:
        cats = [a.get_text(strip=True) for a in breadcrumb.find_all('a')]
        if len(cats) > 1: 
            detalles['categorias'] = ' > '.join(cats[1:])
    
    # Precio
    price_el = soup.select_one('.current-price .price, .product-price, .current-price')
    if price_el:
        detalles['precio_detalle'] = price_el.get_text(strip=True)
    
    # Disponibilidad
    avail = soup.select_one('#product-availability, .product-availability')
    if avail:
        detalles['disponibilidad'] = avail.get_text(strip=True)
    
    return detalles