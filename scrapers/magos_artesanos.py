"""
Scraper para Magos Artesanos (magosartesanos.com)
ShopFactory con caché de productos y JSON-LD para detalles.
"""

import os
import json
import time
import urllib.request
import urllib.parse
from urllib.parse import urljoin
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
                        'en_stock': None,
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
    """Busca en Magos Artesanos usando su endpoint CSV (evita JS)."""
    query_encoded = urllib.parse.quote(query)
    # El endpoint CSV devuelve todo el catálogo; filtramos localmente
    url = f"https://www.magosartesanos.com/contents/es/search.csv?searchphrase={query_encoded}"
    
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    req = urllib.request.Request(url, headers=headers)
    
    try:
        with urllib.request.urlopen(req, timeout=timeout_tienda('Magos Artesanos')) as resp:
            csv_text = resp.read().decode('utf-8')
        
        # Parsear CSV simple
        lines = csv_text.strip().split('\n')
        if len(lines) < 2:
            return []
        
        # Headers: ID,Type,Title,Intro,Description,Footnote,URL,ImageURL,LongDescription,CatalogNumber,Price,...
        resultados = []
        termino = _normalizar(query)
        for line in lines[1:]:  # Skip header
            if not line.strip():
                continue
            
            # Parse CSV line (simple parser for this format)
            fields = []
            current = ''
            in_quotes = False
            i = 0
            while i < len(line):
                char = line[i]
                if char == '"' and (i == 0 or line[i-1] != '\\'):
                    in_quotes = not in_quotes
                elif char == ',' and not in_quotes:
                    fields.append(current)
                    current = ''
                else:
                    current += char
                i += 1
            fields.append(current)
            
            # Clean up fields (remove surrounding quotes)
            fields = [f.strip().strip('"') for f in fields]
            
            if len(fields) < 11:
                continue
                
            nombre = html.unescape(fields[2])  # Title
            url_rel = fields[6]  # URL (relative)
            precio = fields[10]  # Price
            imagen_rel = fields[7]  # ImageURL
            descripcion = html.unescape(fields[4])  # Description
            keywords = html.unescape(fields[27]) if len(fields) > 27 else ''  # Keywords
            
            if not nombre or not url_rel:
                continue
            
            # Filtrar por término de búsqueda (prioridad: nombre; fallback: texto completo)
            if termino:
                nombre_norm = _normalizar(nombre)
                texto_norm = _normalizar(f"{nombre} {descripcion} {keywords}".lower())
                palabras_q = [p for p in termino.split() if p]
                def _token_en_texto(tok, txt):
                    if len(tok) <= 3:
                        return re.search(r'(?<![a-z0-9])' + re.escape(tok) + r'(?![a-z0-9])', txt) is not None
                    return tok in txt
                if not palabras_q:
                    pass
                elif len(palabras_q) == 1 and len(palabras_q[0]) <= 3:
                    # Para términos cortos (<=3) exigir límite de palabra (evita "gea" en "geante")
                    if not _token_en_texto(palabras_q[0], nombre_norm) and not _token_en_texto(palabras_q[0], texto_norm):
                        continue
                else:
                    # Todas las palabras deben aparecer en el nombre; si no, en el texto completo
                    match_nombre = all(_token_en_texto(p, nombre_norm) for p in palabras_q)
                    match_texto = all(_token_en_texto(p, texto_norm) for p in palabras_q)
                    if not match_nombre and not match_texto:
                        continue
                    # Si solo coincide en descripción/keywords (no en nombre), descartar resultados ruidosos:
                    # exigir que al menos 2 palabras o una palabra "distintiva" (>4 chars) aparezcan en nombre.
                    if not match_nombre:
                        en_nombre = sum(1 for p in palabras_q if _token_en_texto(p, nombre_norm))
                        distintivas_en_nombre = sum(1 for p in palabras_q if len(p) > 4 and _token_en_texto(p, nombre_norm))
                        if en_nombre < 1 or distintivas_en_nombre < 1:
                            continue
            
            # Convert to absolute URLs
            href = f"https://www.magosartesanos.com/contents/es/{url_rel}" if not url_rel.startswith('http') else url_rel
            # CSV images are relative to /contents/es/ (e.g., ../media/xxx.png -> /media/xxx.png)
            if imagen_rel and not imagen_rel.startswith('http'):
                # Resolve relative path: ../media/xxx.png -> /media/xxx.png
                from urllib.parse import urljoin
                imagen = urljoin('https://www.magosartesanos.com/contents/es/', imagen_rel)
            else:
                imagen = imagen_rel
            
            # Format price
            if precio and precio != '0.00':
                try:
                    precio_fmt = f"{float(precio):.2f} €"
                except ValueError:
                    precio_fmt = 'Consultar'
            else:
                precio_fmt = 'Consultar'
            
            resultados.append({
                'nombre': nombre,
                'precio': precio_fmt,
                'url': href,
                'imagen': imagen,
                'stock': 'Consultar',
                'en_stock': None,
                'tienda': 'Magos Artesanos'
            })
        return resultados
    except Exception as e:
        return f"Error Magos Artesanos: {e}"


# ─── API pública ──────────────────────────────────────────────────────────────

def buscar_productos(query: str) -> List[Dict[str, Any]]:
    """Busca en Magos Artesanos usando el endpoint CSV (evita JS)."""
    if not query:
        # Sin query: usar caché para listado general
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
        return _enriquecer_autores_catalogo(catalogo, CACHE_FILE)
    
    # Con query: búsqueda en vivo vía CSV
    resultados = _buscar_en_sitio_magos_artesanos(query)
    if isinstance(resultados, str):  # Error
        # Fallback a caché si falla la búsqueda en vivo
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
        
        termino = _normalizar(query)
        def coincide(item):
            titulo = item.get('nombre', '')
            autor = item.get('autores', '')
            return _coincide_producto(termino, titulo, autor, item.get('es_libro'))
        return [p for p in catalogo if coincide(p)] if termino else list(catalogo)
    
    # Enriquecer resultados en vivo con info de libros/autores
    for item in resultados:
        item['es_libro'] = _es_libro_magos_artesanas(item.get('nombre', ''), item.get('url', ''))
        item['autores'] = _extraer_autor_magos_artesanas(item.get('nombre', ''))
    
    return resultados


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
                        if en_stock:
                            detalles['stock_detalle'] = "En stock"
                            detalles['stock'] = "En stock"
                            detalles['en_stock'] = True
                        elif 'OutOfStock' in availability:
                            detalles['stock_detalle'] = "Agotado"
                            detalles['stock'] = "¡SIN STOCK!"
                            detalles['en_stock'] = False
                        else:
                            detalles['stock_detalle'] = "Desconocido"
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