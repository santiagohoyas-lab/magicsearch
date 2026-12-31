"""
Scraper para La Casa Mágica (lacasamagica.es)
PrestaShop con búsqueda web y caché de productos.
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
    _extraer_autor_casa_magica,
    _enriquecer_autores_catalogo,
)


# ─── Construcción de caché ────────────────────────────────────────────────────

def _construir_cache_la_casa_magica(cache_file: str) -> List[Dict]:
    """Construye el caché de La Casa Mágica usando su API de búsqueda."""
    base = 'https://lacasamagica.es/module/ps_searchbar/ps_searchbar/search'
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    catalogo = []
    
    # Obtener todas las categorías de libros
    for cat_id in [4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20]:
        for pag in range(1, 11):
            url = f"{base}?category={cat_id}&page={pag}&orderby=position&orderway=asc"
            try:
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=timeout_tienda('La Casa Mágica')) as resp:
                    data = json.loads(resp.read().decode('utf-8'))
                products = data.get('products', [])
                if not products:
                    break
                for p in products:
                    nombre = html.unescape(p.get('name', ''))
                    precio = p.get('price_amount', '')
                    if precio:
                        precio = f"{float(precio):.2f}".replace('.', ',') + ' €'
                    catalogo.append({
                        'nombre': nombre,
                        'precio': precio or 'Consultar',
                        'url': p.get('link', ''),
                        'imagen': p.get('image', {}).get('large', {}).get('url', '') if p.get('image') else '',
                        'stock': 'En stock' if p.get('available_now') else 'Agotado',
                        'en_stock': bool(p.get('available_now')),
                        'tienda': 'La Casa Mágica',
                        'es_libro': True,
                        'autores': _extraer_autor_casa_magica(nombre, '')
                    })
            except Exception:
                break
        else:
            continue
        break
    
    with open(cache_file, 'w', encoding='utf-8') as f:
        json.dump(catalogo, f, ensure_ascii=False)
    print(f'Cache La Casa Mágica guardado: {len(catalogo)} productos')
    return catalogo


# ─── Búsqueda en sitio web ────────────────────────────────────────────────────

def _buscar_en_sitio_la_casa_magica(query: str) -> Any:
    """Busca en La Casa Mágica usando su módulo de búsqueda."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://lacasamagica.es/busqueda?controller=search&s={query_encoded}"
    
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    req = urllib.request.Request(url, headers=headers)
    
    try:
        with urllib.request.urlopen(req, timeout=timeout_tienda('La Casa Mágica')) as resp:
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
                if any(x in txt for x in ['disponible', 'en stock', 'ultimas unidades', 'últimas unidades', 'pocas unidades', 'inmediata', 'ultimas unidades', 'últimas unidades', 'pocas unidades']):
                    en_stock = True
                    stock = 'En stock'
                elif any(x in txt for x in ['agotado', 'sin stock', 'no disponible']):
                    en_stock = False
                    stock = 'Agotado'
            
            resultados.append({
                'nombre': nombre, 'precio': precio, 'url': href,
                'imagen': imagen, 'stock': stock, 'en_stock': en_stock,
                'tienda': 'La Casa Mágica'
            })
        return resultados
    except Exception as e:
        return f"Error La Casa Mágica: {e}"


# ─── API pública ──────────────────────────────────────────────────────────────

def buscar_productos(query: str) -> List[Dict[str, Any]]:
    """Busca en La Casa Mágica."""
    cache_file = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'la_casa_magica_products_cache.json')
    catalogo = None
    if (os.path.exists(cache_file)
            and time.time() - os.path.getmtime(cache_file) < 86400):
        try:
            with open(cache_file, 'r', encoding='utf-8') as f:
                catalogo = json.load(f)
        except (OSError, json.JSONDecodeError):
            catalogo = None
    if catalogo is None:
        catalogo = _construir_cache_la_casa_magica(cache_file)
    catalogo = _enriquecer_autores_catalogo(catalogo, cache_file)
    
    if not query:
        return _buscar_en_sitio_la_casa_magica(query)
    
    resultados_sitio = _buscar_en_sitio_la_casa_magica(query)
    if isinstance(resultados_sitio, str):
        return resultados_sitio
    
    termino = _normalizar(query)
    
    def coincide(item):
        titulo = item.get('nombre', '')
        autor = item.get('autores', '')
        return _coincide_producto(termino, titulo, autor, item.get('es_libro'))
    
    return [p for p in resultados_sitio if coincide(p)] if termino else list(resultados_sitio)


def obtener_detalles(soup: BeautifulSoup, detalles: Dict) -> Dict:
    """Extrae detalles de ficha de La Casa Mágica (PrestaShop)."""
    # Nombre
    h1 = soup.find('h1', class_='h1')
    if h1:
        detalles['nombre_completo'] = h1.get_text(strip=True)
    
    # Autor
    short_desc_elem = soup.find('div', class_='product-short-desc')
    if h1:
        autor = _extraer_autor_casa_magica(
            h1.get_text(' ', strip=True),
            short_desc_elem.get_text(' ', strip=True) if short_desc_elem else '')
        if autor:
            detalles['autores'] = autor
    
    # Descripción corta
    if short_desc_elem:
        detalles['descripcion_corta'] = short_desc_elem.get_text(strip=True)
    
    # Descripción completa
    full_desc = soup.find('div', class_='product-description') or soup.find('div', id='description')
    if full_desc:
        full_text = full_desc.get_text(strip=True, separator=' ')
        detalles['descripcion_completa'] = full_text[:1000] + '...' if len(full_text) > 1000 else full_text
    
    # SKU
    ref_elem = soup.find('div', class_='product-reference')
    if ref_elem:
        ref_text = ref_elem.get_text(strip=True)
        detalles['sku'] = ref_text.replace('Referencia', '').strip() if 'Referencia' in ref_text else ref_text
    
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