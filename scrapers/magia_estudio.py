"""
Scraper para Magia Estudio (magiaestudio.com)
PrestaShop con caché de productos.
"""

import os
import json
import time
import urllib.request
import urllib.parse
import re
import html
import threading
from bs4 import BeautifulSoup
from typing import List, Dict, Any

from .base import (
    timeout_tienda,
    _normalizar,
    _coincide_producto,
    _extraer_autor_libro,
    _enriquecer_autores_catalogo,
)


# ─── Sincronización de catálogo en background ────────────────────────────────────

_MAGIA_ESTUDIO_SYNC_TS = 0

def _ruta_cache_magia_estudio() -> str:
    return os.path.join(os.path.dirname(os.path.dirname(__file__)), 'magia_estudio_products_cache.json')

def _sincronizar_catalogo_magia_estudio() -> None:
    """Descarga el catálogo completo de Magia Estudio en background."""
    global _MAGIA_ESTUDIO_SYNC_TS
    ahora = time.time()
    if ahora - _MAGIA_ESTUDIO_SYNC_TS < 6 * 3600:  # máx. cada 6 horas
        return
    _MAGIA_ESTUDIO_SYNC_TS = ahora
    cache_file = _ruta_cache_magia_estudio()
    try:
        # Si el caché es reciente (< 2h), no sobrescribir
        if os.path.exists(cache_file) and ahora - os.path.getmtime(cache_file) < 7200:
            return
        # Reconstruir caché (esto llama a la API PrestaShop)
        _construir_cache_magia_estudio(cache_file)
    except Exception:
        pass

def _lanzar_sync_catalogo_magia_estudio() -> None:
    """Lanza la sincronización en background sin bloquear."""
    threading.Thread(target=_sincronizar_catalogo_magia_estudio,
                     name='magia-estudio-catalog-sync', daemon=True).start()


# ─── Construcción de caché ────────────────────────────────────────────────────

def _construir_cache_magia_estudio(cache_file: str) -> List[Dict]:
    """Construye el caché de Magia Estudio."""
    base = 'https://magiaestudio.com/api/products'
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    catalogo = []
    
    for pag in range(1, 50):
        url = f"{base}?page={pag}&per_page=100"
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout_tienda('Magia Estudio')) as resp:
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
                    'tienda': 'Magia Estudio',
                    'es_libro': 'libro' in nombre.lower(),
                    'autores': _extraer_autor_libro(nombre, '')
                })
        except Exception:
            break
    
    with open(cache_file, 'w', encoding='utf-8') as f:
        json.dump(catalogo, f, ensure_ascii=False)
    print(f'Cache Magia Estudio guardado: {len(catalogo)} productos')
    return catalogo


# ─── Búsqueda en sitio web ────────────────────────────────────────────────────

def _buscar_en_sitio_magia_estudio(query: str) -> Any:
    """Busca en Magia Estudio usando su buscador."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://magiaestudio.com/busqueda?controller=search&s={query_encoded}"
    
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    req = urllib.request.Request(url, headers=headers)
    
    try:
        with urllib.request.urlopen(req, timeout=timeout_tienda('Magia Estudio')) as resp:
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
                'tienda': 'Magia Estudio'
            })
        return resultados
    except Exception as e:
        return f"Error Magia Estudio: {e}"


# ─── API pública ──────────────────────────────────────────────────────────────

def buscar_productos(query: str) -> List[Dict[str, Any]]:
    """Busca en Magia Estudio."""
    cache_file = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'magia_estudio_products_cache.json')
    catalogo = None
    if (os.path.exists(cache_file)
            and time.time() - os.path.getmtime(cache_file) < 86400):
        try:
            with open(cache_file, 'r', encoding='utf-8') as f:
                catalogo = json.load(f)
        except (OSError, json.JSONDecodeError):
            catalogo = None
    if catalogo is None:
        catalogo = _construir_cache_magia_estudio(cache_file)
    catalogo = _enriquecer_autores_catalogo(catalogo, cache_file)
    
    if not query:
        return _buscar_en_sitio_magia_estudio(query)
    
    resultados_sitio = _buscar_en_sitio_magia_estudio(query)
    if isinstance(resultados_sitio, str):
        return resultados_sitio
    
    termino = _normalizar(query)
    
    def coincide(item):
        titulo = item.get('nombre', '')
        autor = item.get('autores', '')
        return _coincide_producto(termino, titulo, autor, item.get('es_libro'))
    
    return [p for p in resultados_sitio if coincide(p)] if termino else list(resultados_sitio)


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