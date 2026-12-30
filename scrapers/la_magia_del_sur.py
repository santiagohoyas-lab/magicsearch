"""
Scraper para La Magia del Sur (tiendalamagiadelsur.es)
Usa WooCommerce Store API para catálogo y búsqueda web para consultas.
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
    _enriquecer_autores_catalogo,
)


# ─── Construcción de caché ────────────────────────────────────────────────────

def _formatear_precio_sur(prices: Dict) -> str:
    """Formatea el precio de la Store API igual que el HTML del sitio."""
    try:
        minor = int(prices['price'])
        unidad = 10 ** int(prices.get('currency_minor_unit', 2))
        dec = prices.get('currency_decimal_separator', ',')
        miles = prices.get('currency_thousand_separator', '.')
        ent, cent = divmod(minor, unidad)
        numero = f'{ent:,}'.replace(',', '@').replace('.', miles).replace('@', dec)
        numero += dec + f'{cent:0{len(str(unidad)) - 1}d}'
        return numero + prices.get('currency_suffix', ' €')
    except (KeyError, TypeError, ValueError):
        return 'Sin precio'


def _construir_cache_magia_del_sur(cache_file: str) -> List[Dict]:
    """Construye el caché de libros de La Magia del Sur usando la Store API de WooCommerce."""
    api = 'https://tiendalamagiadelsur.es/wp-json/wc/store/v1/'
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    
    def get_json(url: str) -> Any:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout_tienda('La Magia del Sur')) as response:
            return json.loads(response.read())
    
    cats = get_json(api + 'products/categories?per_page=100')
    libros_id = next((c['id'] for c in cats if c['slug'] == 'libros'), 56)
    dvds_id = next((c['id'] for c in cats if c['slug'] == 'dvds'), 57)
    
    catalogo = []
    for pag in range(1, 21):
        datos = get_json(f'{api}products?category={libros_id}&per_page=100&page={pag}')
        if not datos:
            break
        for p in datos:
            nombre = html.unescape(p.get('name', ''))
            cats_prod = {c['id'] for c in p.get('categories', [])}
            if libros_id not in cats_prod or dvds_id in cats_prod:
                continue
            if re.search(r'\b(dvd|dvds|cd|blu-?ray)\b', nombre, re.I):
                continue
            desc = BeautifulSoup(p.get('short_description', '') or '', 'html.parser').get_text(' ', strip=True)
            imagenes = p.get('images') or []
            catalogo.append({
                'nombre': nombre,
                'precio': _formatear_precio_sur(p.get('prices', {})),
                'url': p.get('permalink', ''),
                'imagen': imagenes[0].get('src', '') if imagenes else '',
                'stock': 'En stock' if p.get('is_in_stock') else 'Agotado',
                'en_stock': bool(p.get('is_in_stock')),
                'tienda': 'La Magia del Sur',
                'es_libro': True,
                'autores': _extraer_autor_libro(nombre, desc)
            })
        if len(datos) < 100:
            break
    
    with open(cache_file, 'w', encoding='utf-8') as f:
        json.dump(catalogo, f, ensure_ascii=False)
    print(f'Cache La Magia del Sur guardado: {len(catalogo)} libros')
    return catalogo


# ─── Búsqueda en sitio web ────────────────────────────────────────────────────

def _buscar_en_sitio_magia_del_sur(query: str) -> Any:
    """Usa el buscador del propio sitio (comportamiento original)."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://tiendalamagiadelsur.es/?s={query_encoded}&post_type=product"
    
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    req = urllib.request.Request(url, headers=headers)
    
    try:
        with urllib.request.urlopen(req, timeout=timeout_tienda('La Magia del Sur')) as response:
            page = response.read()
            soup = BeautifulSoup(page, 'html.parser')
            productos = soup.find_all('li', class_='product')
            resultados = []
            
            for p in productos:
                nombre_elem = p.find('h2', class_='woocommerce-loop-product__title')
                nombre = nombre_elem.get_text(strip=True) if nombre_elem else "Sin nombre"
                
                clases = p.get('class', [])
                en_stock = 'instock' in clases
                estado_stock = "En stock" if en_stock else ("Agotado" if 'outofstock' in clases else "Desconocido")
                
                precio_elem = p.find('span', class_='price')
                if precio_elem:
                    amount_elem = precio_elem.find('span', class_='woocommerce-Price-amount')
                    precio = amount_elem.get_text(strip=True) if amount_elem else precio_elem.get_text(strip=True)
                else: 
                    precio = "Sin precio"
                
                link_elem = p.find('a', class_='woocommerce-LoopProduct-link')
                url_prod = link_elem.get('href') if link_elem else ""
                img_elem = p.find('img')
                imagen = img_elem.get('src') if img_elem else ""
                
                resultados.append({
                    'nombre': nombre, 'precio': precio, 'url': url_prod,
                    'imagen': imagen, 'stock': estado_stock, 'en_stock': en_stock,
                    'tienda': 'La Magia del Sur'
                })
            return resultados
    except Exception as e: 
        return f"Error Magia del Sur: {e}"


# ─── API pública ──────────────────────────────────────────────────────────────

def buscar_productos(query: str) -> List[Dict[str, Any]]:
    """Busca en La Magia del Sur por título y, solo para libros, por autor."""
    cache_file = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'magia_del_sur_products_cache.json')
    catalogo = None
    if (os.path.exists(cache_file)
            and time.time() - os.path.getmtime(cache_file) < 86400):
        try:
            with open(cache_file, 'r', encoding='utf-8') as f:
                catalogo = json.load(f)
        except (OSError, json.JSONDecodeError):
            catalogo = None
    if catalogo is None:
        catalogo = _construir_cache_magia_del_sur(cache_file)
    catalogo = _enriquecer_autores_catalogo(catalogo, cache_file)
    
    if not query:
        return _buscar_en_sitio_magia_del_sur(query)
    
    resultados_sitio = _buscar_en_sitio_magia_del_sur(query)
    if isinstance(resultados_sitio, str):
        return resultados_sitio
    
    termino = _normalizar(query)
    
    def coincide(item):
        titulo = item.get('nombre', '')
        autor = item.get('autores', '')
        return _coincide_producto(termino, titulo, autor, item.get('es_libro'))
    
    return [p for p in resultados_sitio if coincide(p)] if termino else list(resultados_sitio)


def obtener_detalles(soup: BeautifulSoup, detalles: Dict) -> Dict:
    """Extrae detalles de la ficha de producto de La Magia del Sur."""
    # La Magia del Sur usa WooCommerce estándar
    nombre_h1 = soup.find('h1', class_='product_title')
    if nombre_h1:
        detalles['nombre_completo'] = nombre_h1.get_text(strip=True)
    
    precio_elem = soup.select_one('p.price ins .amount bdi, p.price .amount bdi')
    if precio_elem:
        detalles['precio_detalle'] = precio_elem.get_text(strip=True)
    
    stock_elem = soup.select_one('p.stock')
    if stock_elem:
        detalles['disponibilidad'] = stock_elem.get_text(strip=True)
    
    # Descripción
    desc = soup.select_one('.woocommerce-product-details__short-description, .product-description')
    if desc:
        detalles['descripcion_corta'] = desc.get_text(' ', strip=True)[:500]
    
    # Autor desde caché si es libro
    if detalles.get('es_libro'):
        import os
        cache_file = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'magia_del_sur_products_cache.json')
        if os.path.exists(cache_file):
            try:
                with open(cache_file, 'r', encoding='utf-8') as f:
                    for p in json.load(f):
                        if p.get('url') == detalles.get('url') and p.get('autores'):
                            detalles['autores'] = p['autores']
                            break
            except (OSError, json.JSONDecodeError):
                pass
    
    return detalles