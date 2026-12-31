"""Scraper para Caballo del Malo (caballodelmalo.com)
WooCommerce + Divi - lista todo el catálogo y filtra localmente.
"""

import os
import json
import time
import urllib.request
import urllib.parse
import re
from concurrent.futures import ThreadPoolExecutor
from bs4 import BeautifulSoup
from typing import List, Dict, Any

from .base import (
    timeout_tienda,
    _normalizar,
    _coincide_producto,
    _extraer_autor_libro,
)


# ─── Caché de autores (solo para libros) ────────────────────────────────────────

_CABALLO_CACHE_FILE = os.path.join(os.path.dirname(__file__), 'caballo_del_malo_products_cache.json')


def _obtener_autores_caballo_del_malo(urls, headers):
    """
    Obtiene los autores de los libros de Caballo del Malo desde la ficha de cada
    producto y los guarda en caché 24 h (la tienda no expone autores en el listado).
    Devuelve un dict: url_producto -> cadena de autores.
    """
    cache = {}
    if (os.path.exists(_CABALLO_CACHE_FILE)
            and time.time() - os.path.getmtime(_CABALLO_CACHE_FILE) < 86400):
        try:
            with open(_CABALLO_CACHE_FILE, 'r', encoding='utf-8') as f:
                cache = json.load(f)
            if all(u in cache for u in urls):
                return cache
        except (OSError, json.JSONDecodeError):
            cache = {}

    etiquetas_autor = ('escrito por', 'autor', 'autores', 'textos', 'idea original')

    def extraer_autores(url):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=30) as response:
                soup = BeautifulSoup(response.read(), 'html.parser')
        except Exception:
            return url, ''

        autores = []
        tabs = soup.find('div', class_=lambda x: x and 'et_pb_wc_tabs' in x)
        if tabs:
            for fila in tabs.select('table.woocommerce-product-attributes tr'):
                th, td = fila.find('th'), fila.find('td')
                if not (th and td):
                    continue
                clave = th.get_text(' ', strip=True).lower()
                if any(clave == et or clave.startswith(et + ' ') for et in etiquetas_autor):
                    valor = td.get_text(' ', strip=True)
                    if valor and valor not in autores:
                        autores.append(valor)

        # Respaldo: descripción del JSON-LD ("de Autor y Autor")
        if not autores:
            for script in soup.find_all('script', type='application/ld+json'):
                if not script.string:
                    continue
                try:
                    data = json.loads(script.string)
                except json.JSONDecodeError:
                    continue
                items = data.get('@graph', []) if isinstance(data, dict) else (
                    data if isinstance(data, list) else [data])
                for item in items:
                    if isinstance(item, dict) and item.get('@type') == 'Product':
                        desc = item.get('description', '')
                        if isinstance(desc, str) and desc.lower().startswith('de '):
                            autores.append(desc[3:].strip())
                        break
        return url, ', '.join(autores)

    with ThreadPoolExecutor(max_workers=4) as executor:
        for url, autores in executor.map(extraer_autores, urls):
            cache[url] = autores

    try:
        with open(_CABALLO_CACHE_FILE, 'w', encoding='utf-8') as f:
            json.dump(cache, f, ensure_ascii=False)
    except OSError:
        pass
    return cache


# ─── Búsqueda pública ───────────────────────────────────────────────────────────


def buscar_productos(query: str) -> List[Dict[str, Any]]:
    """Busca productos en Caballo del Malo (WooCommerce)."""
    # Esta tienda no tiene buscador, listamos todo y filtramos localmente
    url = "https://caballodelmalo.com/tienda/"
    headers = {'User-Agent': 'Mozilla/5.0'}

    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout_tienda('Caballo del Malo')) as response:
            html = response.read()
            soup = BeautifulSoup(html, 'html.parser')
            # Basado en la inspección: <li class="product ...">
            productos = soup.find_all('li', class_=lambda x: x and 'product' in x.lower())
            resultados = []

            # Solo los productos de la categoría "libros" admiten búsqueda por autor
            urls = []
            for p in productos:
                link_elem = p.find('a', href=True)
                urls.append(link_elem.get('href', '') if link_elem else '')
            autores_cache = _obtener_autores_caballo_del_malo(urls, headers)

            for p, url_prod in zip(productos, urls):
                # Nombre
                nombre_elem = p.find('h2', class_='woocommerce-loop-product__title') or p.find('h3')
                nombre = nombre_elem.get_text(strip=True) if nombre_elem else "Sin nombre"

                # Precio
                precio_elem = p.find('span', class_='price')
                if precio_elem:
                    ins = precio_elem.select_one('ins .woocommerce-Price-amount, ins .amount')
                    amount_el = ins or precio_elem.select_one('.woocommerce-Price-amount, .amount')
                    precio = amount_el.get_text(strip=True) if amount_el else precio_elem.get_text(strip=True)
                    if 'El precio original' in precio:
                        ins2 = precio_elem.select_one('ins .woocommerce-Price-amount, ins .amount')
                        if ins2:
                            precio = ins2.get_text(strip=True)
                        else:
                            m = re.findall(r'\d+[.,]\d{2}\s*€', precio)
                            if m:
                                precio = m[-1].strip()
                    # Remove IVA text and normalize
                    precio = re.sub(r'\s*\(?\s*IVA\s*(incluido|incl\.?)?\s*\)?', '', precio, flags=re.IGNORECASE).strip()
                    m = re.match(r'^(\d+[.,]\d{2})\s*€$', precio)
                    if m:
                        precio = f"{m.group(1)} €"
                else:
                    precio = "Sin precio"

                # Imagen
                img_elem = p.find('img')
                imagen = img_elem.get('src') if img_elem else ""

                # Stock: todos los productos de Caballo del Malo se marcan en stock
                en_stock = True
                estado_stock = "En stock"

                es_libro = 'product_cat-libros' in p.get('class', [])
                autores = autores_cache.get(url_prod, '') if es_libro else ''

                resultados.append({
                    'nombre': nombre, 'precio': precio, 'url': url_prod,
                    'imagen': imagen, 'stock': estado_stock, 'en_stock': en_stock,
                    'tienda': 'Caballo del Malo',
                    'es_libro': es_libro, 'autores': autores
                })

            if query:
                termino = _normalizar(query)
                resultados = [p for p in resultados
                              if _coincide_producto(termino, p['nombre'],
                                                    p.get('autores', ''), p['es_libro'])]
            return resultados
    except Exception as e:
        return f"Error Caballo del Malo: {e}"


# ─── Extracción de detalles ─────────────────────────────────────────────────────


def obtener_detalles(soup: BeautifulSoup, detalles: Dict) -> Dict:
    """Lógica para Caballo del Malo (Divi + WooCommerce)."""
    # Nombre
    nombre_h1 = soup.find('h1')
    if nombre_h1:
        detalles['nombre_completo'] = nombre_h1.get_text(strip=True)

    # Descripción: tabs de Divi (et_pb_wc_tabs), primer tab = Descripción
    tabs = soup.find('div', class_=lambda x: x and 'et_pb_wc_tabs' in x)
    if tabs:
        tab_contents = tabs.select('.et_pb_tab_content')
        if tab_contents:
            full_text = tab_contents[0].get_text(' ', strip=True)
            detalles['descripcion_completa'] = full_text[:1500] + '...' if len(full_text) > 1500 else full_text

        # Atributos del producto (tab "Información adicional")
        atributos = {}
        for tab_content in tab_contents[1:]:
            for fila in tab_content.select('table.woocommerce-product-attributes tr'):
                th = fila.find('th')
                td = fila.find('td')
                if th and td:
                    clave = th.get_text(' ', strip=True)
                    valor = td.get_text(' ', strip=True)
                    if clave and valor:
                        atributos[clave] = valor
        if atributos:
            detalles['atributos'] = atributos

    # Fallback: descripción WooCommerce estándar
    if 'descripcion_completa' not in detalles:
        desc_tab = soup.find('div', id='tab-description')
        if desc_tab:
            full_text = desc_tab.get_text(' ', strip=True)
            detalles['descripcion_completa'] = full_text[:1500] + '...' if len(full_text) > 1500 else full_text

    # Descripción corta del JSON-LD (si existe)
    for script in soup.find_all('script', type='application/ld+json'):
        if not script.string:
            continue
        try:
            data = json.loads(script.string)
        except json.JSONDecodeError:
            continue
        items = data if isinstance(data, list) else [data]
        for item in items:
            if not isinstance(item, dict):
                continue
            if item.get('@type') == 'Product':
                if not detalles.get('descripcion_corta') and item.get('description'):
                    detalles['descripcion_corta'] = item['description']
                if item.get('sku') and not detalles.get('sku'):
                    detalles['sku'] = str(item['sku'])
            elif item.get('@type') == 'WebPage' and item.get('description'):
                # El JSON-LD de WebPage incluye un resumen del libro
                if not detalles.get('descripcion_corta'):
                    detalles.setdefault('_resumen_web', item['description'])
    if '_resumen_web' in detalles:
        detalles['descripcion_corta'] = detalles.pop('_resumen_web')

    # SKU (etiqueta WooCommerce)
    sku_elem = soup.find('span', class_='sku')
    if sku_elem and sku_elem.get_text(strip=True):
        detalles['sku'] = sku_elem.get_text(strip=True)

    # Categorías: clases product_cat-* en el listado/detalle del producto
    cats = []
    for elem in soup.find_all(class_=lambda x: x and any(str(c).startswith('product_cat-') for c in (x if isinstance(x, list) else [x]))):
        for clase in elem.get('class', []):
            if clase.startswith('product_cat-') and clase not in cats:
                cats.append(clase)
    nombres_cats = []
    for c in cats:
        slug = c.replace('product_cat-', '').replace('-', ' ')
        if slug != 'sin categoria':
            nombres_cats.append(slug.capitalize())
    if nombres_cats:
        detalles['categorias'] = ', '.join(nombres_cats)

    # Precio mostrado en página
    precio_elem = soup.find('p', class_='price')
    if precio_elem:
        detalles['precio_detalle'] = precio_elem.get_text(strip=True)

    return detalles