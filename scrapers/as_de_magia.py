"""
Scraper para As de Magia (tienda.asdemagia.com)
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
    _extraer_autor_as_de_magia,
    _enriquecer_autores_catalogo,
    _indice_titulos_autores_as,
)


# ─── Construcción de caché ────────────────────────────────────────────────────

def _construir_cache_as_de_magia(cache_file: str) -> List[Dict]:
    """Construye el caché de As de Magia."""
    base = 'https://tienda.asdemagia.com/api/products'
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    catalogo = []
    
    # Intentar obtener productos vía API o scraping
    for pag in range(1, 50):
        url = f"{base}?page={pag}&per_page=100"
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout_tienda('As de Magia')) as resp:
                data = json.loads(resp.read().decode('utf-8'))
            products = data.get('products', [])
            if not products:
                break
            for p in products:
                nombre = html.unescape(p.get('name', ''))
                precio = p.get('price', '')
                if precio:
                    precio = f"{float(precio):.2f}".replace('.', ',') + ' €'
                catalogo.append({
                    'nombre': nombre,
                    'precio': precio or 'Consultar',
                    'url': p.get('link', ''),
                    'imagen': p.get('image', {}).get('large', {}).get('url', '') if p.get('image') else '',
                    'stock': 'En stock' if p.get('quantity', 0) > 0 else 'Agotado',
                    'en_stock': p.get('quantity', 0) > 0,
                    'tienda': 'As de Magia',
                    'es_libro': 'libro' in nombre.lower(),
                    'autores': _extraer_autor_as_de_magia(nombre, '')
                })
        except Exception:
            break
    
    with open(cache_file, 'w', encoding='utf-8') as f:
        json.dump(catalogo, f, ensure_ascii=False)
    print(f'Cache As de Magia guardado: {len(catalogo)} productos')
    return catalogo


# ─── Búsqueda en sitio web ────────────────────────────────────────────────────

def _buscar_en_sitio_as_de_magia(query: str) -> Any:
    """Busca en As de Magia usando su buscador."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://tienda.asdemagia.com/busqueda?controller=search&s={query_encoded}"
    
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    req = urllib.request.Request(url, headers=headers)
    
    try:
        with urllib.request.urlopen(req, timeout=timeout_tienda('As de Magia')) as resp:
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
                'tienda': 'As de Magia'
            })
        return resultados
    except Exception as e:
        return f"Error As de Magia: {e}"


# ─── API pública ──────────────────────────────────────────────────────────────

def buscar_productos(query: str) -> List[Dict[str, Any]]:
    """Busca en As de Magia."""
    cache_file = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'as_de_magia_products_cache.json')
    catalogo = None
    if (os.path.exists(cache_file)
            and time.time() - os.path.getmtime(cache_file) < 86400):
        try:
            with open(cache_file, 'r', encoding='utf-8') as f:
                catalogo = json.load(f)
        except (OSError, json.JSONDecodeError):
            catalogo = None
    if catalogo is None:
        catalogo = _construir_cache_as_de_magia(cache_file)
    catalogo = _enriquecer_autores_catalogo(catalogo, cache_file)
    
    if not query:
        return _buscar_en_sitio_as_de_magia(query)
    
    resultados_sitio = _buscar_en_sitio_as_de_magia(query)
    if isinstance(resultados_sitio, str):
        return resultados_sitio
    
    termino = _normalizar(query)
    indice_autores = _indice_titulos_autores_as()
    
    def coincide(item):
        titulo = item.get('nombre', '')
        autor = item.get('autores', '') or indice_autores.get(_normalizar(titulo), '')
        return _coincide_producto(termino, titulo, autor, item.get('es_libro'))
    
    return [p for p in resultados_sitio if coincide(p)] if termino else list(resultados_sitio)


def obtener_detalles(soup: BeautifulSoup, detalles: Dict) -> Dict:
    """Extrae detalles de ficha de As de Magia (PrestaShop)."""
    # Nombre
    nombre_h1 = soup.find('h1', class_='h1')
    if nombre_h1: 
        detalles['nombre_completo'] = nombre_h1.get_text(strip=True)
    
    # Descripción corta
    short_desc = soup.find('div', id=re.compile(r'product-description-short')) or soup.find('div', class_='product-description-short')
    if short_desc: 
        detalles['descripcion_corta'] = short_desc.get_text(strip=True)
    
    # Autor (solo libros)
    titulo_det = detalles.get('nombre_completo', '')
    if _es_libro_as_de_magia(detalles.get('url', ''), titulo_det):
        autor = _extraer_autor_as_de_magia(titulo_det, detalles.get('descripcion_corta', ''))
        if autor:
            detalles['autores'] = autor
    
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
    
    return detalles


def _es_libro_as_de_magia(url: str, nombre: str) -> bool:
    u = (url or '').lower()
    n = (nombre or '').lower()
    return '/libro' in u or 'libro' in n