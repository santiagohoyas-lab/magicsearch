"""
Scraper para Magos Artesanos (magosartesanos.com)
ShopFactory con caché de productos y JSON-LD para detalles.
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
    _extraer_autor_magos_artesanas,
    _es_libro_magos_artesanas,
    _enriquecer_autores_catalogo,
)


# ─── Construcción de caché ────────────────────────────────────────────────────

CACHE_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'magos_artesanos_products_cache.json')


def _construir_cache_magos_artesanos(cache_file: str = CACHE_FILE) -> List[Dict]:
    """Construye el caché de Magos Artesanos."""
    base = 'https://www.magosartesanos.com/busqueda'
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    catalogo = []
    
    # Scraping de categorías de libros
    for cat in ['libros', 'libros-de-magia', 'teoria-y-historia', 'cartomagia', 'monedas', 'mentalismo']:
        for pag in range(1, 11):
            url = f"https://www.magosartesanos.com/{cat}?page={pag}"
            try:
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=timeout_tienda('Magos Artesanos')) as resp:
                    html = resp.read().decode('utf-8')
                soup = BeautifulSoup(html, 'html.parser')
                items = soup.select('.product-miniature, .product-item, article.product')
                if not items:
                    break
                for item in items:
                    a = item.select_one('a.product-title, h3 a, h2 a, .product-name a')
                    if not a:
                        continue
                    nombre = a.get_text(strip=True)
                    href = a.get('href', '')
                    if not nombre or not href:
                        continue
                    
                    img = item.select_one('img')
                    imagen = img.get('data-src') or img.get('src') or '' if img else ''
                    
                    price = item.select_one('.price, .product-price')
                    precio = price.get_text(strip=True) if price else 'Consultar'
                    
                    catalogo.append({
                        'nombre': nombre,
                        'precio': precio,
                        'url': href,
                        'imagen': imagen,
                        'stock': 'Consultar',
                        'en_stock': True,
                        'tienda': 'Magos Artesanos',
                        'es_libro': _es_libro_magos_artesanas(nombre, href),
                        'autores': _extraer_autor_magos_artesanas(nombre)
                    })
            except Exception:
                break
        else:
            continue
        break
    
    with open(cache_file, 'w', encoding='utf-8') as f:
        json.dump(catalogo, f, ensure_ascii=False)
    print(f'Cache Magos Artesanos guardado: {len(catalogo)} productos')
    return catalogo


# ─── Búsqueda en sitio web ────────────────────────────────────────────────────

def _buscar_en_sitio_magos_artesanos(query: str) -> Any:
    """Busca en Magos Artesanos usando su buscador."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://www.magosartesanos.com/busqueda?controller=search&s={query_encoded}"
    
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    req = urllib.request.Request(url, headers=headers)
    
    try:
        with urllib.request.urlopen(req, timeout=timeout_tienda('Magos Artesanos')) as resp:
            html = resp.read().decode('utf-8')
        soup = BeautifulSoup(html, 'html.parser')
        productos = soup.select('.product-miniature, .product-item, article.product')
        resultados = []
        
        for item in productos:
            a = item.select_one('a.product-title, h3 a, h2 a, .product-name a')
            if not a:
                continue
            nombre = a.get_text(strip=True)
            href = a.get('href', '')
            if not nombre or not href:
                continue
            
            img = item.select_one('img')
            imagen = img.get('data-src') or img.get('src') or '' if img else ''
            
            price = item.select_one('.price, .product-price')
            precio = price.get_text(strip=True) if price else 'Consultar'
            
            stock = 'Consultar'
            en_stock = True
            avail = item.select_one('.availability, .product-availability')
            if avail:
                txt = avail.get_text(strip=True).lower()
                if any(x in txt for x in ['agotado', 'sin stock', 'no disponible']):
                    en_stock = False
                    stock = 'Agotado'
                elif any(x in txt for x in ['disponible', 'en stock']):
                    stock = 'En stock'
            
            resultados.append({
                'nombre': nombre, 'precio': precio, 'url': href,
                'imagen': imagen, 'stock': stock, 'en_stock': en_stock,
                'tienda': 'Magos Artesanos'
            })
        return resultados
    except Exception as e:
        return f"Error Magos Artesanos: {e}"


# ─── API pública ──────────────────────────────────────────────────────────────

def buscar_productos(query: str) -> List[Dict[str, Any]]:
    """Busca en Magos Artesanos."""
    catalogo = None
    if (os.path.exists(CACHE_FILE)
            and time.time() - os.path.getmtime(CACHE_FILE) < 86400):
        try:
            with open(CACHE_FILE, 'r', encoding='utf-8') as f:
                catalogo = json.load(f)
        except (OSError, json.JSONDecodeError):
            catalogo = None
    if catalogo is None:
        catalogo = _construir_cache_magos_artesanos()
    catalogo = _enriquecer_autores_catalogo(catalogo, CACHE_FILE)
    
    if not query:
        return _buscar_en_sitio_magos_artesanos(query)
    
    resultados_sitio = _buscar_en_sitio_magos_artesanos(query)
    if isinstance(resultados_sitio, str):
        return resultados_sitio
    
    termino = _normalizar(query)
    
    def coincide(item):
        titulo = item.get('nombre', '')
        autor = item.get('autores', '')
        return _coincide_producto(termino, titulo, autor, item.get('es_libro'))
    
    return [p for p in resultados_sitio if coincide(p)] if termino else list(resultados_sitio)


def obtener_detalles(soup: BeautifulSoup, detalles: Dict) -> Dict:
    """Extrae detalles de ficha de Magos Artesanos (JSON-LD + fallback)."""
    # Buscar JSON-LD en la página del producto
    scripts = soup.find_all('script', type='application/ld+json')
    for script in scripts:
        try:
            data_json = json.loads(script.string)
            items = data_json if isinstance(data_json, list) else [data_json]
            for item in items:
                if isinstance(item, dict) and item.get('@type') == 'Product':
                    if item.get('name'): detalles['nombre_completo'] = item.get('name')
                    if item.get('description'): detalles['descripcion_completa'] = item.get('description')[:1000]
                    if item.get('sku'): detalles['sku'] = item.get('sku')
                    
                    offers = item.get('offers', {})
                    if isinstance(offers, dict):
                        availability = offers.get('availability', '')
                        en_stock = 'InStock' in availability
                        detalles['stock_detalle'] = "En stock" if en_stock else ("Agotado" if 'OutOfStock' in availability else "Desconocido")
                    break
        except json.JSONDecodeError:
            continue
    
    # Fallback: buscar en HTML si no hay JSON-LD
    if 'nombre_completo' not in detalles:
        h1 = soup.find('h1')
        if h1: detalles['nombre_completo'] = h1.get_text(strip=True)
    
    # Autor (solo libros)
    if 'autores' not in detalles and _es_libro_magos_artesanas(
            detalles.get('nombre_completo', '') or '', detalles.get('url', '')):
        detalles['autores'] = _extraer_autor_magos_artesanas(
            detalles.get('nombre_completo', '') or '')
    
    if 'descripcion_completa' not in detalles:
        desc = soup.find('div', class_=re.compile(r'product.*description|description.*product', re.I))
        if desc: detalles['descripcion_completa'] = desc.get_text(strip=True)[:1000]
    
    return detalles