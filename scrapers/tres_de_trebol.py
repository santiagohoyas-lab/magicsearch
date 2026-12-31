"""Scraper para 3 de Trébol (3detrebol.com)
Tienda creada con crear-tienda.es (plataforma Reality).
"""

import os
import json
import urllib.request
import urllib.parse
import re
from bs4 import BeautifulSoup
from typing import List, Dict, Any

from .base import (
    timeout_tienda,
    _normalizar,
    _coincide_producto,
    _es_libro_3detrebol,
    _curl_cffi_get,
)


def _buscar_en_sitio_tres_de_trebol(query: str) -> Any:
    """Busca en 3 de Trébol usando su motor de búsqueda."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://3detrebol.com/escuelademagia-net/search-engine.htm?slovo={query_encoded}&search_submit=&hledatjak=2"

    try:
        html_text = None
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, timeout=timeout_tienda('3 de Trébol')) as resp:
                html_text = resp.read().decode('utf-8', errors='ignore')
        except Exception:
            html_text = _curl_cffi_get(url, timeout=timeout_tienda('3 de Trébol'))
        if not html_text:
            return "Error 3 de Trébol: no se pudo obtener resultados"

        soup = BeautifulSoup(html_text, 'html.parser')
        productos = soup.select('.product')
        resultados = []

        for item in productos:
            # Nombre y URL
            nombre = (item.get('data-name') or '').strip()
            link = item.select_one('a.product-box-link[href], .productTitle a[href], a[href]')
            href = link.get('href', '') if link else ''
            if not nombre and link:
                nombre = link.get_text(strip=True)
            if not nombre or not href:
                continue
            if href.startswith('/'):
                href = 'https://3detrebol.com' + href
            elif not href.startswith('http'):
                href = 'https://3detrebol.com/' + href.lstrip('/')

            # Imagen
            img = item.select_one('img.lupa, .img_box img[src*="/fotky"], img')
            imagen = ''
            if img:
                imagen = img.get('src') or img.get('data-src') or ''
                if imagen.startswith('/'):
                    imagen = 'https://3detrebol.com' + imagen
                # skip empty placeholder
                if 'empty.gif' in imagen:
                    # try another img
                    for im in item.select('img'):
                        src = im.get('src') or im.get('data-src') or ''
                        if src and 'empty.gif' not in src:
                            imagen = ('https://3detrebol.com' + src) if src.startswith('/') else src
                            break

            # Precio
            precio_el = item.select_one('.product_price_text, .price, .cena')
            precio = precio_el.get_text(strip=True) if precio_el else 'Consultar'
            if precio and precio != 'Consultar':
                m = re.search(r'(\d+[.,]\d{2})\s*€', precio)
                if m:
                    precio = f"{m.group(1)} €"

            # Stock
            stock = 'Consultar'
            en_stock = True
            text = item.get_text(' ', strip=True).lower()
            if 'agotado' in text or 'no disponible' in text:
                stock = 'Agotado'
                en_stock = False
            elif 'disponibl' in text or 'ver disponiblidad' in text or 'en stock' in text:
                # "VER DISPONIBLIDAD" appears on this site even when available-ish; treat as consultable
                stock = 'Consultar'
                en_stock = True

            resultados.append({
                'nombre': nombre,
                'precio': precio,
                'url': href,
                'imagen': imagen,
                'stock': stock,
                'en_stock': en_stock,
                'tienda': '3 de Trébol'
            })
        return resultados
    except Exception as e:
        return f"Error 3 de Trébol: {e}"


def buscar_productos(query: str) -> List[Dict[str, Any]]:
    """Busca en 3 de Trébol."""
    resultados = _buscar_en_sitio_tres_de_trebol(query)
    if isinstance(resultados, str):
        return resultados

    if not query:
        return resultados

    termino = _normalizar(query)
    from .base import _variantes_sinonimo_termino
    variantes = _variantes_sinonimo_termino(query)

    def coincide(item):
        titulo = item.get('nombre', '')
        titulo_norm = _normalizar(titulo)
        for var in variantes:
            if _coincide_producto(var, titulo, '', _es_libro_3detrebol(item.get('url', ''), titulo)):
                return True
        for var in variantes:
            if len(var) > 3 and var in titulo_norm:
                return True
        return False

    filtrados = [p for p in resultados if coincide(p)]
    return filtrados if filtrados else list(resultados)


def obtener_detalles(soup: BeautifulSoup, detalles: Dict) -> Dict:
    """Extrae detalles de ficha de 3 de Trébol."""
    h1 = soup.find('h1')
    if h1:
        detalles['nombre_completo'] = h1.get_text(strip=True)

    # descripción
    desc = soup.select_one('.product_description, .popis, .detail_description, #product_description')
    if desc:
        txt = desc.get_text(strip=True, separator=' ')
        if txt:
            detalles['descripcion_completa'] = txt[:1000]

    price_el = soup.select_one('.product_price_text, .cena, .price')
    if price_el:
        detalles['precio_detalle'] = price_el.get_text(strip=True)

    return detalles
