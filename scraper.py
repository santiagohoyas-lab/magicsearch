import urllib.request
import http.cookiejar
from bs4 import BeautifulSoup
import urllib.parse
import re
import json
import html
import threading
import atexit
import os
import time
import logging

logger = logging.getLogger('magicsearch')

# --- Configuración de robustez por tienda -------------------------------------
# timeout en segundos para las peticiones, retries = reintentos adicionales.
# Se puede sobreescribir sin tocar el código con:
#   MAGICSEARCH_TIMEOUT=25  MAGICSEARCH_RETRIES=2
#   MAGICSEARCH_TIENDAMAGIA_TIMEOUT=60  (por tienda)
CONFIG_POR_DEFECTO = {'timeout': 20, 'retries': 1, 'backoff': 1.0}
CONFIG_TIENDAS = {
    'La Casa Mágica': {'timeout': 20},
    'La Magia del Sur': {'timeout': 20},
    'As de Magia': {'timeout': 15},
    'Magos Artesanos': {'timeout': 15},
    'Magia Estudio': {'timeout': 20},
    'Gimmick & Co.': {'timeout': 20},
    'Libros de Magia': {'timeout': 20},
    'Caballo del Malo': {'timeout': 20},
    'MagicaPlanet': {'timeout': 20},
    'CloseUpMagicShop': {'timeout': 20},
    'TiendaMagia': {'timeout': 20, 'retries': 1},
    'Magilandia': {'timeout': 12, 'retries': 0},
    'Wonderland Magic': {'timeout': 20},
    'Tienda Magia Tamariz': {'timeout': 20},
    'Ventamagia': {'timeout': 20},
    'MagiaCadabra': {'timeout': 20},
    'Selecciones Mágicas': {'timeout': 15},
    '3 de Trébol': {'timeout': 15},
    'Tienda Trucos Magia': {'timeout': 15},
    'Magicus': {'timeout': 15},
    'Alakazam': {'timeout': 20},
    'International Magic': {'timeout': 20, 'retries': 1, 'backoff': 0.8},
    'Vanishing Inc.': {'timeout': 12, 'retries': 0},
}


def config_tienda(nombre):
    """Devuelve timeout/retries/backoff efectivos para una tienda."""
    cfg = dict(CONFIG_POR_DEFECTO)
    cfg.update(CONFIG_TIENDAS.get(nombre, {}))
    clave = re.sub(r'[^A-Z0-9]+', '_', (nombre or '').upper()).strip('_')
    for campo in ('timeout', 'retries', 'backoff'):
        for env in (f'MAGICSEARCH_{clave}_{campo.upper()}', f'MAGICSEARCH_{campo.upper()}'):
            val = os.environ.get(env)
            if val:
                try:
                    cfg[campo] = float(val) if campo == 'backoff' else int(val)
                except ValueError:
                    logger.warning('Variable de entorno inválida %s=%s', env, val)
    cfg['retries'] = max(0, cfg['retries'])
    return cfg


def timeout_tienda(nombre, defecto=20):
    """Timeout en segundos configurado para la tienda indicada."""
    return config_tienda(nombre)['timeout']

def _formatear_precio_sur(prices):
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


def _construir_cache_magia_del_sur(cache_file):
    """Construye el caché de libros de La Magia del Sur usando la Store API de WooCommerce."""
    api = 'https://tiendalamagiadelsur.es/wp-json/wc/store/v1/'
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}

    def get_json(url):
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as response:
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


def _buscar_en_sitio_magia_del_sur(query):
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
                else: precio = "Sin precio"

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
    except Exception as e: return f"Error Magia del Sur: {e}"


def buscar_productos_magia_del_sur(query):
    """Busca en La Magia del Sur por título y, solo para libros, por autor."""
    import os
    import time

    cache_file = os.path.join(os.path.dirname(__file__), 'magia_del_sur_products_cache.json')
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
        titulo = item.get('titulo_completo') or item.get('nombre', '')
        autor = item.get('autores', '')
        return _coincide_producto(termino, titulo, autor, item.get('es_libro'))

    por_url = {p['url']: p for p in catalogo}
    vistos = set()
    resultados = []
    for p in resultados_sitio:
        if p['url'] in vistos:
            continue
        meta = por_url.get(p['url'])
        if meta:
            p['titulo_completo'] = meta['nombre']
            p['autores'] = meta.get('autores', '')
            p['es_libro'] = True
            if not p.get('en_stock'):
                p['stock'] = meta['stock']
        if coincide(p):
            resultados.append(p)
            vistos.add(p['url'])

    for p in catalogo:
        if p['url'] in vistos:
            continue
        item = dict(p, titulo_completo=p['nombre'])
        if coincide(item):
            resultados.append(item)
            vistos.add(p['url'])

    return resultados

def _buscar_en_sitio_la_casa_magica(query):
    """Usa el buscador del propio sitio (comportamiento original)."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://lacasamagica.es/busqueda?controller=search&s={query_encoded}"

    headers = {'User-Agent': 'Mozilla/5.0'}
    req = urllib.request.Request(url, headers=headers)

    try:
        with urllib.request.urlopen(req, timeout=timeout_tienda('La Casa Mágica')) as response:
            html = response.read()
            soup = BeautifulSoup(html, 'html.parser')
            articulos = soup.find_all('article', class_='product-miniature')
            resultados = []

            for p in articulos:
                # Nombre y URL
                h1 = p.find('h1', class_='h3')
                a_title = h1.find('a') if h1 else None
                nombre = a_title.get_text(strip=True) if a_title else h1.get_text(strip=True) if h1 else "Sin nombre"

                url_prod = a_title.get('href') if a_title else ''

                # Imagen
                img_elem = p.find('img')
                imagen = img_elem.get('src') if img_elem else ''

                # Precio (formato europeo: "13,99 €")
                precio_elem = p.find('span', class_='price')
                precio = precio_elem.get_text(strip=True) if precio_elem else "Sin precio"

                # Stock - verificar flags
                en_stock = True
                flags = p.find('ul', class_='product-flags')
                if flags:
                    for li in flags.find_all('li'):
                        if 'out-of-stock' in li.get('class', []) or 'stock-available' not in li.get('class', []):
                            en_stock = False

                estado_stock = "En stock" if en_stock else "Agotado"

                resultados.append({
                    'nombre': nombre, 'precio': precio, 'url': url_prod,
                    'imagen': imagen, 'stock': estado_stock, 'en_stock': en_stock,
                    'tienda': 'La Casa Mágica'
                })
            return resultados
    except Exception as e: return f"Error La Casa Mágica: {e}"


_PALABRAS_NO_AUTOR_CASA = {
    'a', 'al', 'aire', 'alcance', 'avanzada', 'cartas', 'cartomagia', 'con', 'de', 'del',
    'donde', 'en', 'forma', 'fundamental', 'grande', 'grandes', 'ilusiones', 'iniciacion',
    'iniciación', 'juego', 'juegos', 'las', 'leyenda', 'libro', 'libros', 'los', 'magia',
    'magos', 'manos', 'matematicas', 'matemáticas', 'mejores', 'mesa', 'nace', 'obra',
    'o', 'para', 'pequenas', 'pequeñas', 'por', 'practico', 'práctico', 'prestidigador',
    'prestidigadores', 'revelacion', 'revelación', 'salon', 'salón',
    'secretos', 'sobremesa', 'sobre', 'tecnica', 'técnica', 'todo', 'todos', 'tomo',
    'trucos', 'un', 'una', 'vol', 'y'
}


def _extraer_autor_casa_magica(titulo, descripcion_corta=''):
    """Extrae el autor del título completo o de la descripción corta."""
    autor = ''
    # 1) Separadores explícitos en el título: "Título - Autor", "Título | Autor"
    m = re.search(r'\s+[-–|]\s+([^-–|]{3,})$', titulo)
    if m:
        autor = m.group(1).strip(' .')
    if not autor:
        m = re.search(r'\s+by\s+(.+)$', titulo, re.I)
        if m:
            autor = m.group(1).strip(' .')
    # 2) Patrón "Escrito por X" / "Autor: X" o "X, mago/autor ..." en la descripción
    if not autor and descripcion_corta:
        m = re.search(
            r'(?:Escrito por|Autor(?:es)?)\s*:?\s*([A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñ\s]+?)'
            r'(?=\s+(?:uno|una|es|que|,|\.|$))',
            descripcion_corta)
        if m:
            autor = m.group(1).strip()
        if not autor:
            m = re.match(
                r'^([A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñ]+(?:\s+[A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñ]+){1,3})'
                r'\s*,\s*(?:mago|autor|escritor|prestidigitador)\b',
                descripcion_corta)
            if m:
                autor = m.group(1).strip()
    # 3) Fallback: últimas dos palabras capitalizadas del título que no sean genéricas
    if not autor:
        palabras = titulo.split()
        if len(palabras) >= 3 and all(p[:1].isupper() for p in palabras[-2:] if p[:1].isalpha()):
            candidato = ' '.join(palabras[-2:])
            if (not re.search(r'\d', candidato)
                    and not any(_normalizar(w).strip() in _PALABRAS_NO_AUTOR_CASA
                                for w in palabras[-2:])):
                autor = candidato
    return autor


def _construir_cache_la_casa_magica(cache_file):
    """Construye el cache de libros de La Casa Mágica con sus autores."""
    import os
    import time
    from concurrent.futures import ThreadPoolExecutor

    headers = {'User-Agent': 'Mozilla/5.0'}
    base = 'https://lacasamagica.es/39-libros-de-magia'

    def obtener_pagina(pag):
        url = base + (f'?page={pag}' if pag > 1 else '')
        try:
            s = BeautifulSoup(urllib.request.urlopen(
                urllib.request.Request(url, headers=headers), timeout=30).read(), 'html.parser')
            items = []
            for a in s.find_all('article', class_='product-miniature'):
                h1 = a.find('h1', class_='h3')
                link = h1.find('a') if h1 else None
                if not link:
                    continue
                href = link.get('href', '')
                # Solo la categoría de libros
                if '/libros-de-magia/' not in href:
                    continue
                img = a.find('img')
                precio_elem = a.find('span', class_='price')
                precio = precio_elem.get_text(strip=True) if precio_elem else 'Sin precio'
                en_stock = True
                flags = a.find('ul', class_='product-flags')
                if flags:
                    for li in flags.find_all('li'):
                        if ('out-of-stock' in li.get('class', [])
                                or 'stock-available' not in li.get('class', [])):
                            en_stock = False
                items.append({
                    'nombre': link.get_text(' ', strip=True), 'precio': precio,
                    'url': href, 'imagen': img.get('src') if img else '',
                    'stock': 'En stock' if en_stock else 'Agotado',
                    'en_stock': en_stock, 'tienda': 'La Casa Mágica',
                    'es_libro': True
                })
            return items
        except Exception:
            return []

    try:
        html0 = urllib.request.urlopen(urllib.request.Request(base, headers=headers), timeout=30).read()
        s0 = BeautifulSoup(html0, 'html.parser')
        nums = [int(m.group(1)) for a in s0.find_all('a', href=True)
                if (m := re.search(r'[?&]page=(\d+)', a['href']))]
        ultima = max(nums) if nums else 1
    except Exception:
        ultima = 1

    libros = {}
    with ThreadPoolExecutor(max_workers=6) as executor:
        for items in executor.map(obtener_pagina, range(1, ultima + 1)):
            for item in items:
                libros[item['url']] = item

    # Completar título completo y autor desde la ficha
    def completar(item):
        try:
            req = urllib.request.Request(item['url'], headers=headers)
            d = BeautifulSoup(urllib.request.urlopen(req, timeout=30).read(), 'html.parser')
            h1 = d.find('h1', class_='h1')
            if h1:
                item['titulo_completo'] = h1.get_text(' ', strip=True)
            short = d.find('div', id='product-description-short')
            desc = short.get_text(' ', strip=True) if short else ''
            item['autores'] = _extraer_autor_casa_magica(item.get('titulo_completo', item['nombre']), desc)
        except Exception:
            item['autores'] = _extraer_autor_casa_magica(item['nombre'])
        return item

    with ThreadPoolExecutor(max_workers=8) as executor:
        catalogo = list(executor.map(completar, libros.values()))

    with open(cache_file, 'w', encoding='utf-8') as f:
        json.dump(catalogo, f, ensure_ascii=False)
    print(f'Cache La Casa Mágica guardado: {len(catalogo)} libros')
    return catalogo


def buscar_productos_la_casa_magica(query):
    """Busca en La Casa Mágica por título y, solo para libros, por autor."""
    import os
    import time

    cache_file = os.path.join(os.path.dirname(__file__), 'la_casa_magica_products_cache.json')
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

    termino = _normalizar(query)

    def coincide(p):
        titulo = p.get('titulo_completo') or p.get('nombre', '')
        autor = p.get('autores', '')
        return _coincide_producto(termino, titulo, autor, p.get('es_libro'))

    # 1) Resultados del buscador del sitio, validados para evitar ruido
    resultados = _buscar_en_sitio_la_casa_magica(query)
    if isinstance(resultados, str):
        return resultados
    por_url = {p['url']: p for p in catalogo}
    vistos = set()
    filtrados_sitio = []
    for p in resultados:
        if p['url'] in vistos:
            continue
        meta = por_url.get(p['url'])
        if meta:
            p['autores'] = meta.get('autores', '')
            p['es_libro'] = True
            p['titulo_completo'] = meta.get('titulo_completo', p['nombre'])
            if meta.get('titulo_completo'):
                p['nombre'] = meta['titulo_completo']
        if coincide(p):
            filtrados_sitio.append(p)
            vistos.add(p['url'])
    resultados = filtrados_sitio

    # 2) Coincidencias adicionales por título completo o autor (solo libros)
    for p in catalogo:
        if p['url'] in vistos:
            continue
        titulo = p.get('titulo_completo', p['nombre'])
        autor = p.get('autores', '')
        item = {
            'nombre': titulo, 'precio': p['precio'], 'url': p['url'],
            'imagen': p['imagen'], 'stock': p['stock'], 'en_stock': p['en_stock'],
            'tienda': 'La Casa Mágica', 'autores': autor, 'es_libro': True
        }
        if coincide(item):
            resultados.append(item)
            vistos.add(p['url'])

    return resultados

_AUTORES_EXTRA_AS_DE_MAGIA = [
    'Woody Aragón', 'Jon Zabal', 'Ignacio López', 'Luis Olmedo', 'Gustavo Raley',
    'Marcos Cobreto', 'Christian Miró', 'Max Maven', 'Dani DaOrtiz',
    'Alberto de Figueiredo', 'Fernando Arribas', 'Iñaki Zabaletta', 'Derek Dingle',
    'Alex Elmsley', 'Larry Jennings', 'J.B. Bobo', 'Shoot Ogawa', 'Magic Peter',
    'Arturo de Ascanio', 'Juan Tamariz', 'Roberto Giobbi', 'Pit Hartling',
    'Miguel Ángel Gea', 'Darwin Ortiz', 'Dai Vernon', 'René Lavand', 'Pepe Carrol',
    'Harlan Tarbell', 'Marko', 'Jeisenfer', 'Jörg Alexander', 'Riversson',
    'Christian Engblom', 'Antonio Romero', 'Mariano Goni', 'Luisiam', 'Mago Migue',
    'Jorge Pardo', 'Xuliana', 'Javier García', 'Fernando Gómez', 'Juan Carlos',
    'Boris Wild', 'Xuxo Ruíz', 'Xuxo Ruiz', 'Ramón Martínez', 'Darío Hueta', 'Dario Hueta',
    'Tony Corinda', 'Corinda', 'Andrew Mayne', 'Armando de Miguel', 'Vicente Canuto'
]
_AUTORES_CONOCIDOS_CACHE = None
_NO_AUTOR_AS = {
    'al', 'alcance', 'annemann', 'apuntes', 'arte', 'asombro', 'avanzada', 'baraja',
    'barajas', 'bambalinas', 'bobo', 'cartas', 'cartomagia', 'ciencias', 'coleccion',
    'con', 'conferencia', 'curly', 'de', 'del', 'donde', 'efectos', 'en',
    'escenario', 'esp', 'essential', 'experto', 'forma', 'fundamental', 'gags',
    'ilusion', 'ilusión', 'ajeno', 'escena', 'fundamentos', 'la', 'lo',
    'grande', 'grandes', 'ilusiones', 'iniciacion', 'iniciación', 'juego', 'juegos',
    'las', 'leyenda', 'libro', 'libros', 'lento', 'los', 'magia', 'magico', 'mágico',
    'magos', 'manos', 'matematicas', 'matemáticas', 'mejores', 'mentalismo', 'mesa',
    'monedas', 'nace', 'naypes', 'notas', 'obra', 'o', 'para', 'pequenas', 'pequeñas',
    'por', 'practico', 'práctico', 'prestidigador', 'prestidigadores', 'puesta',
    'revelacion', 'revelación', 'salon', 'salón', 'secretos', 'sobremesa', 'sobre',
    'tablas', 'tecnica', 'técnica', 'todo', 'todos', 'tomo', 'trampa', 'trucos',
    'un', 'una', 'veinte', 'vol', 'y', 'anos', 'años'
}
_PALABRAS_TITULO_NO_AUTOR_AS = {
    'baraja', 'barajas', 'cartas', 'cartomagia', 'conferencia', 'ilusiones', 'libro',
    'libros', 'magia', 'magico', 'mágico', 'magos', 'mentalismo', 'monedas',
    'numismagia', 'sobremesa', 'trucos'
}


def _cargar_autores_conocidos():
    """Recopila nombres de autor de los caches de otras tiendas + lista base."""
    global _AUTORES_CONOCIDOS_CACHE
    if _AUTORES_CONOCIDOS_CACHE is not None:
        return _AUTORES_CONOCIDOS_CACHE

    import os
    autores = set(_AUTORES_EXTRA_AS_DE_MAGIA)
    base = os.path.dirname(__file__)

    def añadir(texto):
        for parte in re.split(r'[,;]|\s+y\s+|\s+and\s+|\s*&\s*|\s*/\s*', texto or ''):
            parte = re.sub(r'^(?:Recopilado por|Escrito por|Autor(?:es)?)\s*:?\s*', '', parte.strip(), flags=re.I).strip(' .')
            if len(parte) >= 4:
                autores.add(parte)

    for nombre_cache in ('libros_de_magia_products_cache.json', 'la_casa_magica_products_cache.json'):
        ruta = os.path.join(base, nombre_cache)
        if os.path.exists(ruta):
            try:
                with open(ruta, 'r', encoding='utf-8') as f:
                    datos = json.load(f)
                if isinstance(datos, list):
                    for p in datos:
                        if isinstance(p, dict):
                            añadir(p.get('autores', ''))
            except (OSError, json.JSONDecodeError):
                pass

    ruta = os.path.join(base, 'caballo_del_malo_products_cache.json')
    if os.path.exists(ruta):
        try:
            with open(ruta, 'r', encoding='utf-8') as f:
                datos = json.load(f)
            values = datos.values() if isinstance(datos, dict) else datos
            for v in values:
                añadir(v if isinstance(v, str) else (v.get('autores', '') if isinstance(v, dict) else ''))
        except (OSError, json.JSONDecodeError):
            pass

    _AUTORES_CONOCIDOS_CACHE = sorted(autores, key=len, reverse=True)
    return _AUTORES_CONOCIDOS_CACHE


def _es_libro_as_de_magia(url, titulo=''):
    """Solo se considera libro si pertenece a una categoría de libros y no es DVD/CD."""
    partes = urllib.parse.urlparse(url).path.strip('/').split('/')
    cat = partes[0] if partes else ''
    if cat != 'libros-y-dvds' and not cat.startswith('libros-'):
        return False
    if re.search(r'\b(dvd|dvds|cd|blu-?ray)\b', titulo, re.I):
        return False
    return True


def _limpiar_autor_as(txt):
    txt = txt.strip()
    # Paréntesis sin abrir (p. ej. "Salón) de Roberto Mansilla")
    if txt.count(')') > txt.count('('):
        txt = txt.rsplit(')', 1)[-1].strip()
    txt = re.sub(r'\s*[-,:]?\s*(?:Tomo|Vol(?:umen)?\.?|Parte|N[º°])\s*[IVX\d]+.*$', '', txt, flags=re.I)
    txt = re.sub(r'\s*\([^()]*\)\s*', ' ', txt)
    # Cortar tras separadores de información adicional
    txt = re.split(r'\s*(?:–|—|//|\|)\s*', txt)[0]
    if ',' in txt:
        txt = txt.split(',')[0]
    txt = re.sub(r'^(?:de|del|por|by)\s+', '', txt.strip())
    return txt.strip(' .,-–|:')


def _autor_plausible_as(cand):
    cand = _limpiar_autor_as(cand)
    if len(cand) < 4 or re.search(r'\d', cand):
        return False
    palabras = cand.split()
    norm = [_normalizar(w) for w in palabras]
    if norm[0] in _NO_AUTOR_AS or norm[-1] in _NO_AUTOR_AS:
        return False
    if any(w in _PALABRAS_TITULO_NO_AUTOR_AS for w in norm):
        return False
    if not any(w[:1].isupper() for w in palabras):
        return False
    return True


def _coincidir_autor_conocido(texto, autores):
    """Devuelve el autor conocido cuya coincidencia aparezca más al final del texto."""
    norm = _normalizar(texto)
    mejor = None
    for autor in autores:
        na = _normalizar(autor)
        if len(na) < 4:
            continue
        m = re.search(r'(?<!\w)' + re.escape(na) + r'(?!\w)', norm)
        if m:
            clave = (m.start(), len(na))
            if mejor is None or clave > mejor[0]:
                mejor = (clave, autor)
    if mejor is None:
        # Variantes con puntuación intermedia ("Miguel Ángel, Gea")
        compacto = _compactar(texto)
        for autor in autores:
            ca = _compactar(autor)
            if len(ca) >= 9 and ca in compacto:
                pos = compacto.rfind(ca) + len(ca)
                if mejor is None or pos > mejor[0]:
                    mejor = (pos, autor)
    return mejor[1] if mejor else ''


_INDICE_TITULOS_AUTORES_CACHE = None
_ROMANOS_AS = {'i': '1', 'ii': '2', 'iii': '3', 'iv': '4', 'v': '5',
               'vi': '6', 'vii': '7', 'viii': '8', 'ix': '9', 'x': '10'}


def _clave_titulo_libro(titulo):
    """Clave normalizada de título para emparejar el mismo libro entre tiendas."""
    t = _normalizar(titulo or '')
    t = re.sub(r'\b(i|ii|iii|iv|v|vi|vii|viii|ix|x)\b',
               lambda m: _ROMANOS_AS[m.group(1)], t)
    t = re.sub(r'\b(?:tomo|vol|volumen)\.?\s*', '', t)
    t = re.sub(r'\b(cinco|5)\b', '5', t)
    return _compactar(t)


def _quitar_prefijo_titulo(titulo):
    return re.sub(r'^(?:curso de magia|el libro de|libro de|coleccion)\s+', '',
                  _normalizar(titulo or ''))


def _indice_titulos_autores_as():
    """Títulos con autor conocido en otras tiendas, para libros sin autor en el título."""
    global _INDICE_TITULOS_AUTORES_CACHE
    if _INDICE_TITULOS_AUTORES_CACHE is not None:
        return _INDICE_TITULOS_AUTORES_CACHE

    import os
    indice = {}
    base = os.path.dirname(__file__)
    for nombre_cache in ('libros_de_magia_products_cache.json', 'la_casa_magica_products_cache.json'):
        ruta = os.path.join(base, nombre_cache)
        if not os.path.exists(ruta):
            continue
        try:
            with open(ruta, 'r', encoding='utf-8') as f:
                datos = json.load(f)
        except (OSError, json.JSONDecodeError):
            continue
        for p in datos if isinstance(datos, list) else []:
            if not isinstance(p, dict) or not p.get('autores'):
                continue
            titulo = p.get('titulo_completo') or p.get('nombre', '')
            autor = p['autores']
            variants = [titulo]
            # Título sin el sufijo del autor ("Gran Escuela Cartomágica 1 - Roberto Giobbi")
            sin_autor = re.sub(r'\s*[-–|:]\s*' + re.escape(autor) + r'\s*$', '', titulo, flags=re.I)
            if sin_autor != titulo:
                variants.append(sin_autor)
            claves = []
            for v in variants:
                claves.append(_clave_titulo_libro(v))
                claves.append(_compactar(_quitar_prefijo_titulo(v)))
            for clave in claves:
                if len(clave) >= 8 and clave not in indice:
                    indice[clave] = autor
    _INDICE_TITULOS_AUTORES_CACHE = indice
    return indice


_ALIAS_AUTORES = {
    'pit harling': 'Pit Hartling',
    'jorg alexander': 'Jörg Alexander',
    'miguel a gea': 'Miguel Ángel Gea',
    'ramon rioboo': 'Ramón Riobóo',
    'wenseslao ciuro': 'Wenceslao Ciuró',
    'pepe carroll': 'Pepe Carrol',
    'ken weber': 'Ken Webber'
}


def _corregir_alias_autor(autor):
    """Corrige variantes ortográficas conocidas de nombres de autores."""
    if not autor:
        return autor
    return _ALIAS_AUTORES.get(_normalizar(autor), autor)


def _extraer_autor_libro(titulo, descripcion=''):
    """Extrae el autor de un libro a partir del título, descripción u otras tiendas."""
    titulo = html.unescape(titulo or '')
    descripcion = html.unescape(descripcion or '')
    autores = _cargar_autores_conocidos()
    autor = _coincidir_autor_conocido(titulo, autores)

    # Separadores explícitos: primero "de/por/by X", luego "- X", "| X", ": X"
    if not autor:
        # Probar cada "de/por/by" de derecha a izquierda hasta hallar un nombre válido
        for m in reversed(list(re.finditer(r'\s+(?:by|por|de)\s+', titulo, re.I))):
            cand = _limpiar_autor_as(titulo[m.end():])
            if _coincidir_autor_conocido(cand, autores) or (
                    _autor_plausible_as(cand) and len(cand.split()) >= 2):
                autor = cand
                break
    if not autor:
        for patron in (r'\s+[-–|]\s+([^-–|]{3,})$', r'\s*:\s*([^:]{3,})$'):
            m = re.search(patron, titulo, re.I)
            if m:
                cand = _limpiar_autor_as(m.group(1))
                if _coincidir_autor_conocido(cand, autores) or _autor_plausible_as(cand):
                    autor = cand
                    break

    # Descripción: "Escrito por X", "Autor: X", "este libro de X"
    if not autor and descripcion:
        for patron, flags in (
            (r'(?i:Escrito\s+por|Autor(?:es)?\s*:?)\s*([A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñ\s]+?)'
             r'(?=\s+(?:uno|una|es|que|,|\.|$))', 0),
            (r'(?i:(?:este\s+)?libro\s+de)\s+([A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñ\s]+?)'
             r'(?=\s+(?:que|con|,|\.|$))', 0),
            (r'(?i:\bpor)\s+([A-ZÁÉÍÓÚÑ][a-záéíóúñ]+(?:\s+(?:(?:de(?:l)?|la|los|las|y|e)\s+)?[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+){1,3})', 0),
        ):
            m = re.search(patron, descripcion, flags)
            if m:
                cand = _limpiar_autor_as(m.group(1))
                conocido = _coincidir_autor_conocido(cand, autores)
                if conocido:
                    autor = conocido
                    break
                if _autor_plausible_as(cand):
                    # Si la descripción menciona un autor conocido, preferirlo (evita prólogos/colaboradores).
                    conocido_desc = _coincidir_autor_conocido(descripcion, autores)
                    if conocido_desc and _normalizar(conocido_desc) != _normalizar(cand):
                        autor = conocido_desc
                        break
                    autor = cand
                    break
        if not autor:
            autor = _coincidir_autor_conocido(descripcion, autores)

    # Emparejamiento por título idéntico en los catálogos de otras tiendas
    if not autor:
        indice = _indice_titulos_autores_as()
        autor = (indice.get(_clave_titulo_libro(titulo))
                 or indice.get(_compactar(_quitar_prefijo_titulo(titulo)), ''))
    return _corregir_alias_autor(autor)


_extraer_autor_as_de_magia = _extraer_autor_libro


def _indice_autores_libros_otras_caches(excluir_archivo=None):
    """Indice nombre_normalizado -> lista de autores conocidos de otras caches de libros."""
    import os
    indice = {}
    base = os.path.dirname(__file__)
    for fn in ('libros_de_magia_products_cache.json', 'magia_del_sur_products_cache.json',
               'as_de_magia_products_cache.json', 'magia_estudio_products_cache.json',
               'gimmick_and_co_products_cache.json', 'tiendamagia_products_cache.json',
               'magilandia_products_cache.json'):
        path = os.path.join(base, fn)
        if excluir_archivo and os.path.abspath(path) == os.path.abspath(excluir_archivo):
            continue
        if not os.path.exists(path):
            continue
        try:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
        except Exception:
            continue
        items = data if isinstance(data, list) else []
        for p in items:
            if not isinstance(p, dict):
                continue
            nombre = (p.get('titulo_completo') or p.get('nombre') or '').strip()
            autor = (p.get('autores') or '').strip()
            if not nombre or not autor:
                continue
            if not p.get('es_libro', True):
                continue
            key = re.sub(r'\s+', ' ', _normalizar(nombre)).strip()
            if len(key) < 4:
                continue
            indice.setdefault(key, [])
            if autor not in indice[key]:
                indice[key].append(autor)
    return indice


def _enriquecer_autores_catalogo(catalogo, cache_file=None):
    """Completa autores de libros usando otras caches cuando el titulo coincide."""
    try:
        indice = _indice_autores_libros_otras_caches(excluir_archivo=cache_file)
    except Exception:
        return catalogo
    if not indice:
        return catalogo
    for p in catalogo:
        if not p.get('es_libro'):
            continue
        nombre = (p.get('titulo_completo') or p.get('nombre') or '').strip()
        key = re.sub(r'\s+', ' ', _normalizar(nombre)).strip()
        if not key:
            continue
        alternativos = indice.get(key, [])
        if not alternativos:
            continue
        actual = (p.get('autores') or '').strip()
        if not actual:
            p['autores'] = alternativos[0]
            continue
        actual_norm = _normalizar(actual)
        extras = [a for a in alternativos if _normalizar(a) and _normalizar(a) not in actual_norm and actual_norm not in _normalizar(a)]
        if extras:
            p['autores'] = actual + ', ' + ', '.join(extras)
    return catalogo


def _construir_cache_as_de_magia(cache_file):
    """Construye el caché de libros de As de Magia con sus autores."""
    import os
    import time
    from concurrent.futures import ThreadPoolExecutor

    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    base = 'https://tienda.asdemagia.com/12-libros-y-dvds'

    def obtener_pagina(pag):
        url = base + (f'?page={pag}' if pag > 1 else '')
        try:
            s = BeautifulSoup(urllib.request.urlopen(
                urllib.request.Request(url, headers=headers), timeout=30).read(), 'html.parser')
            items = []
            for a in s.find_all('article', class_='product-miniature'):
                h2 = a.find('h2', class_='product-title')
                link = h2.find('a') if h2 else None
                if not link:
                    continue
                href = link.get('href', '')
                nombre = link.get_text(' ', strip=True)
                if not _es_libro_as_de_magia(href, nombre):
                    continue
                img = a.find('img')
                precio_elem = a.find('span', class_='price')
                en_stock = not any('agotado' in f.get_text().lower()
                                   for f in a.find_all('li', class_='product-flag'))
                items.append({
                    'nombre': nombre,
                    'precio': precio_elem.get_text(strip=True) if precio_elem else 'Sin precio',
                    'url': href, 'imagen': img.get('src') if img else '',
                    'stock': 'En stock' if en_stock else 'Agotado',
                    'en_stock': en_stock, 'tienda': 'As de Magia', 'es_libro': True
                })
            return items
        except Exception:
            return []

    try:
        s0 = BeautifulSoup(urllib.request.urlopen(
            urllib.request.Request(base, headers=headers), timeout=30).read(), 'html.parser')
        nums = [int(m.group(1)) for a in s0.find_all('a', href=True)
                if (m := re.search(r'[?&]page=(\d+)', a['href']))]
        ultima = max(nums) if nums else 1
    except Exception:
        ultima = 1

    libros = {}
    with ThreadPoolExecutor(max_workers=6) as executor:
        for items in executor.map(obtener_pagina, range(1, ultima + 1)):
            for item in items:
                libros[item['url']] = item

    def completar(item):
        try:
            d = BeautifulSoup(urllib.request.urlopen(
                urllib.request.Request(item['url'], headers=headers), timeout=30).read(), 'html.parser')
            h1 = d.find('h1', class_='h1')
            if h1:
                item['titulo_completo'] = h1.get_text(' ', strip=True)
            sh = d.find('div', id=re.compile(r'product-description-short')) or d.find('div', class_='product-description-short')
            desc = sh.get_text(' ', strip=True) if sh else ''
            item['autores'] = _extraer_autor_as_de_magia(item.get('titulo_completo', item['nombre']), desc)
        except Exception:
            item['autores'] = _extraer_autor_as_de_magia(item['nombre'])
        return item

    with ThreadPoolExecutor(max_workers=8) as executor:
        catalogo = list(executor.map(completar, libros.values()))

    with open(cache_file, 'w', encoding='utf-8') as f:
        json.dump(catalogo, f, ensure_ascii=False)
    print(f'Cache As de Magia guardado: {len(catalogo)} libros')
    return catalogo


def _buscar_en_sitio_as_de_magia(query):
    """Usa el buscador del propio sitio (comportamiento original)."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://tienda.asdemagia.com/buscar?controller=search&s={query_encoded}"

    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    req = urllib.request.Request(url, headers=headers)

    try:
        with urllib.request.urlopen(req, timeout=timeout_tienda('As de Magia')) as response:
            html = response.read()
            soup = BeautifulSoup(html, 'html.parser')
            productos = soup.find_all('article', class_='product-miniature')
            resultados = []

            for p in productos:
                nombre_elem = p.find('h2', class_='product-title')
                nombre = nombre_elem.get_text(strip=True) if nombre_elem else "Sin nombre"

                en_stock = True
                estado_stock = "En stock"
                flags = p.find_all('li', class_='product-flag')
                for f in flags:
                    if 'agotado' in f.get_text().lower():
                        en_stock = False
                        estado_stock = "Agotado"

                precio_elem = p.find('span', class_='price')
                precio = precio_elem.get_text(strip=True) if precio_elem else "Sin precio"

                link_elem = p.find('a', class_='product-thumbnail') or (nombre_elem.find('a') if nombre_elem else None)
                url_prod = link_elem.get('href') if link_elem else ""
                img_elem = p.find('img')
                imagen = img_elem.get('src') if img_elem else ""

                resultados.append({
                    'nombre': nombre, 'precio': precio, 'url': url_prod,
                    'imagen': imagen, 'stock': estado_stock, 'en_stock': en_stock,
                    'tienda': 'As de Magia'
                })
            return resultados
    except Exception as e: return f"Error As de Magia: {e}"


def buscar_productos_as_de_magia(query):
    """Busca en As de Magia por título y, solo para libros, por autor."""
    import os
    import time

    cache_file = os.path.join(os.path.dirname(__file__), 'as_de_magia_products_cache.json')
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

    def coincide(item):
        titulo = item.get('titulo_completo') or item.get('nombre', '')
        autor = item.get('autores', '')
        return _coincide_producto(termino, titulo, autor, item.get('es_libro'))

    por_url = {p['url']: p for p in catalogo}
    vistos = set()
    resultados = []
    for p in resultados_sitio:
        if p['url'] in vistos:
            continue
        meta = por_url.get(p['url'])
        if meta:
            p['autores'] = meta.get('autores', '')
            p['es_libro'] = True
            p['titulo_completo'] = meta.get('titulo_completo', p['nombre'])
            if meta.get('titulo_completo'):
                p['nombre'] = meta['titulo_completo']
        if coincide(p):
            resultados.append(p)
            vistos.add(p['url'])

    for p in catalogo:
        if p['url'] in vistos:
            continue
        titulo = p.get('titulo_completo', p['nombre'])
        item = {
            'nombre': titulo, 'precio': p['precio'], 'url': p['url'],
            'imagen': p['imagen'], 'stock': p['stock'], 'en_stock': p['en_stock'],
            'tienda': 'As de Magia', 'autores': p.get('autores', ''), 'es_libro': True
        }
        if coincide(item):
            resultados.append(item)
            vistos.add(p['url'])

    return resultados


def _buscar_en_sitio_magia_estudio(query):
    import time

    query_encoded = urllib.parse.quote(query)
    url = f"https://magiaestudio.com/?s={query_encoded}&post_type=product"

    # El servidor de Magia Estudio devuelve 502 con User-Agent de Chrome completo;
    # con 'Mozilla/5.0' responde correctamente.
    headers = {'User-Agent': 'Mozilla/5.0'}

    last_err = None
    for intento in range(2):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout_tienda('Magia Estudio')) as response:
                html = response.read()
            soup = BeautifulSoup(html, 'html.parser')
            productos = soup.find_all('li', class_='product')
            resultados = []

            for p in productos:
                nombre_elem = (p.find('h2', class_='woocommerce-loop-product__title')
                               or p.find('h3', class_='woocommerce-loop-product__title')
                               or p.find('a', class_='product-loop-title'))
                nombre = nombre_elem.get_text(strip=True) if nombre_elem else "Sin nombre"

                clases = p.get('class', [])
                en_stock = 'instock' in clases and 'outofstock' not in clases
                estado_stock = "En stock" if en_stock else ("Agotado" if 'outofstock' in clases else "Desconocido")

                precio_elem = p.find('span', class_='price')
                if precio_elem:
                    amount_elems = precio_elem.find_all('span', class_='woocommerce-Price-amount')
                    if amount_elems:
                        # El último suele ser el precio actual (en ofertas hay tachado + actual)
                        precio = amount_elems[-1].get_text(strip=True)
                    else:
                        precio = precio_elem.get_text(strip=True)
                else:
                    precio = "Sin precio"

                link_elem = (p.find('a', class_='product-loop-title')
                             or p.find('a', class_='woocommerce-LoopProduct-link')
                             or p.find('a', href=True))
                url_prod = link_elem.get('href', '') if link_elem else ''

                img_elem = p.find('img')
                imagen = ''
                if img_elem:
                    imagen = img_elem.get('data-src') or img_elem.get('src') or ''

                resultados.append({
                    'nombre': nombre, 'precio': precio, 'url': url_prod,
                    'imagen': imagen, 'stock': estado_stock, 'en_stock': en_stock,
                    'tienda': 'Magia Estudio'
                })
            return resultados
        except Exception as e:
            last_err = e
            if intento == 0:
                time.sleep(1)
    return f"Error Magia Estudio: {last_err}"


def _construir_cache_magia_estudio(cache_file):
    """Construye el caché de libros de Magia Estudio usando la Store API de WooCommerce."""
    api = 'https://magiaestudio.com/wp-json/wc/store/v1/'
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleKit/537.36'}

    def get_json(url):
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as response:
            return json.loads(response.read())

    cats = get_json(api + 'products/categories?per_page=100')
    libros_id = next((c['id'] for c in cats if c['slug'] == 'libros'), 19)
    ebooks_id = next((c['id'] for c in cats if c['slug'] == 'e-book'), 18)

    catalogo = []
    for pag in range(1, 21):
        datos = get_json(f'{api}products?category={libros_id}&per_page=100&page={pag}')
        if not datos:
            break
        for p in datos:
            nombre = html.unescape(p.get('name', ''))
            cats_prod = {c['id'] for c in p.get('categories', [])}
            if ebooks_id in cats_prod or re.search(r'\b(dvd|dvds|cd|blu-?ray)\b', nombre, re.I):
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
                'tienda': 'Magia Estudio',
                'es_libro': True,
                'autores': _extraer_autor_libro(nombre, desc)
            })
        if len(datos) < 100:
            break

    with open(cache_file, 'w', encoding='utf-8') as f:
        json.dump(catalogo, f, ensure_ascii=False)
    print(f'Cache Magia Estudio guardado: {len(catalogo)} libros')
    return catalogo


def buscar_productos_magia_estudio(query):
    """Busca en Magia Estudio por título y, solo para libros, por autor."""
    import os
    import time

    cache_file = os.path.join(os.path.dirname(__file__), 'magia_estudio_products_cache.json')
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
        titulo = item.get('titulo_completo') or item.get('nombre', '')
        autor = item.get('autores', '')
        return _coincide_producto(termino, titulo, autor, item.get('es_libro'))

    por_url = {p['url']: p for p in catalogo}
    vistos = set()
    resultados = []
    for p in resultados_sitio:
        if p['url'] in vistos:
            continue
        meta = por_url.get(p['url'])
        if meta:
            p['titulo_completo'] = meta['nombre']
            p['autores'] = meta.get('autores', '')
            p['es_libro'] = True
        if coincide(p):
            resultados.append(p)
            vistos.add(p['url'])

    for p in catalogo:
        if p['url'] in vistos:
            continue
        item = dict(p, titulo_completo=p['nombre'])
        if coincide(item):
            resultados.append(item)
            vistos.add(p['url'])

    return resultados


def _buscar_en_sitio_gimmick_and_co(query):
    """Busca productos en Gimmick & Co. (PrestaShop, several páginas de resultados)."""
    from concurrent.futures import ThreadPoolExecutor

    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                      '(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'es-ES,es;q=0.9,en;q=0.8',
        'Referer': 'https://gimmickandco.com/',
    }
    query_encoded = urllib.parse.quote(query)
    base_url = f"https://gimmickandco.com/busqueda?controller=search&s={query_encoded}"
    term = query.lower()

    def obtener_pagina(pagina):
        url = base_url if pagina == 1 else f"{base_url}&page={pagina}"
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout_tienda('Gimmick & Co.')) as response:
                return response.read()
        except Exception:
            return b''

    try:
        resultados = []
        vistos = set()
        with ThreadPoolExecutor(max_workers=3) as executor:
            paginas = list(executor.map(obtener_pagina, range(1, 4)))

        for html in paginas:
            if not html:
                continue
            soup = BeautifulSoup(html, 'html.parser')
            for p in soup.find_all('article', class_='product-miniature'):
                nombre_elem = (p.find('h2', class_='product-title')
                               or p.find('h3', class_='product-title'))
                nombre = nombre_elem.get_text(strip=True) if nombre_elem else "Sin nombre"

                link_elem = (p.find('a', class_='product-thumbnail')
                             or (nombre_elem.find('a') if nombre_elem else None))
                url_prod = link_elem.get('href', '') if link_elem else ''
                if url_prod in vistos:
                    continue
                vistos.add(url_prod)

                flags = [f.get_text(' ', strip=True).lower()
                         for f in p.find_all('li', class_='product-flag')]
                sin_stock = any('sin stock' in f or 'agotado' in f for f in flags)
                en_stock = not sin_stock
                estado_stock = "Agotado" if sin_stock else "En stock"

                precio_elem = p.find('span', class_='price')
                if precio_elem:
                    # En ofertas PrestaShop incluye <del> con el precio anterior
                    amounts = precio_elem.find_all('span', class_='woocommerce-Price-amount')
                    if amounts:
                        precio = amounts[-1].get_text(strip=True)
                    else:
                        precio = (precio_elem.ins.get_text(strip=True) if precio_elem.ins
                                 else precio_elem.get_text(strip=True))
                else:
                    precio = "Sin precio"

                img_elem = p.find('img')
                imagen = ''
                if img_elem:
                    imagen = img_elem.get('data-src') or img_elem.get('src') or ''

                resultados.append({
                    'nombre': nombre, 'precio': precio, 'url': url_prod,
                    'imagen': imagen, 'stock': estado_stock, 'en_stock': en_stock,
                    'tienda': 'Gimmick & Co.'
                })
        return resultados
    except Exception as e:
        return f"Error Gimmick & Co.: {e}"


def _construir_cache_gimmick_and_co(cache_file):
    """Construye el caché de libros de Gimmick & Co. desde la categoría Libros de Magia."""
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                      '(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36',
        'Accept-Language': 'es-ES,es;q=0.9,en;q=0.8',
    }

    def obtener_pagina(url):
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=20) as response:
            return BeautifulSoup(response.read(), 'html.parser')

    # Recoger productos de la categoría libros-y-dvds (y paginación por si crece)
    productos = {}
    for pag in range(1, 6):
        url = 'https://gimmickandco.com/libros-y-dvds' + (f'?page={pag}' if pag > 1 else '')
        try:
            soup = obtener_pagina(url)
        except Exception:
            break
        arts = soup.find_all('article', class_='product-miniature')
        if not arts:
            break
        for a in arts:
            nombre_elem = a.find(['h2', 'h3'], class_='product-title')
            link = nombre_elem.find('a') if nombre_elem else None
            if not link:
                continue
            href = link.get('href', '')
            nombre = link.get_text(' ', strip=True)
            precio_elem = a.find('span', class_='price')
            precio = (precio_elem.ins.get_text(strip=True) if precio_elem and precio_elem.ins
                      else (precio_elem.get_text(strip=True) if precio_elem else 'Sin precio'))
            img = a.find('img')
            imagen = (img.get('data-src') or img.get('src') or '') if img else ''
            flags = [f.get_text(' ', strip=True).lower() for f in a.find_all('li', class_='product-flag')]
            sin_stock = any('sin stock' in f or 'agotado' in f for f in flags)
            productos[href] = {
                'nombre': nombre, 'precio': precio, 'url': href,
                'imagen': imagen, 'stock': 'Agotado' if sin_stock else 'En stock',
                'en_stock': not sin_stock, 'tienda': 'Gimmick & Co.'
            }
        # Si la página devolvió menos de lo habitual, no hay más
        if len(arts) < 9:
            break

    catalogo = []
    for item in productos.values():
        try:
            d = obtener_pagina(item['url'])
        except Exception:
            continue
        bc = d.find('nav', class_='breadcrumb') or d.find('ol', class_='breadcrumb')
        bc_txt = bc.get_text(' ', strip=True).lower() if bc else ''
        nombre = item['nombre']
        # Solo libros reales: en categoría Libros de Magia, o nombre indica libro; excluir DVDs/kits.
        nombre_l = nombre.lower()
        bc_ok = 'libros de magia' in bc_txt
        nombre_ok = 'libro' in nombre_l or 'book' in nombre_l
        kit = (bool(re.search(r'\b(dvd|dvds|videodescarga|blu-?ray)\b', nombre, re.I))
               or 'baraja-video-online' in item['url'].lower())
        es_libro = (bc_ok or nombre_ok) and not kit
        if not es_libro:
            continue
        h1 = d.find('h1')
        titulo = h1.get_text(' ', strip=True) if h1 else nombre
        short = d.find('div', class_='product-description-short') or d.find('div', id=re.compile('short'))
        desc = d.find('div', class_='product-description')
        short_txt = short.get_text(' ', strip=True) if short else ''
        desc_txt = desc.get_text(' ', strip=True) if desc else ''
        autor = _extraer_autor_libro(titulo, short_txt + ' ' + desc_txt)
        # Fallback: "Nombre · Nombre" al final de la descripción corta (p.ej. Hipnosis desde cero)
        m = re.search(r'([A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñ\-]+(?:\s+[A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñ\-]+){1,3})\s*[·•]\s*([A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñ\-]+(?:\s+[A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñ\-]+){0,3})\s*$', short_txt)
        if m:
            autor_nombres = (m.group(1).strip() + ' y ' + m.group(2).strip()).strip()
            # Preferir si el extractor no encontró nada o encontró solo uno de los nombres
            if not autor or (autor_nombres and autor.lower() in autor_nombres.lower() and autor.lower() != autor_nombres.lower()):
                autor = autor_nombres
        autor = (autor or '').replace('\u00ad', '').replace('Huet-a', 'Hueta').strip()
        item['titulo_completo'] = titulo
        item['es_libro'] = True
        item['autores'] = autor
        catalogo.append(item)

    with open(cache_file, 'w', encoding='utf-8') as f:
        json.dump(catalogo, f, ensure_ascii=False)
    print(f'Cache Gimmick & Co. guardado: {len(catalogo)} libros')
    return catalogo


def buscar_productos_gimmick_and_co(query):
    """Busca en Gimmick & Co. por título y, solo para libros, por autor."""
    import os
    import time

    cache_file = os.path.join(os.path.dirname(__file__), 'gimmick_and_co_products_cache.json')
    catalogo = None
    if (os.path.exists(cache_file)
            and time.time() - os.path.getmtime(cache_file) < 86400):
        try:
            with open(cache_file, 'r', encoding='utf-8') as f:
                catalogo = json.load(f)
        except (OSError, json.JSONDecodeError):
            catalogo = None
    if catalogo is None:
        catalogo = _construir_cache_gimmick_and_co(cache_file)
    catalogo = _enriquecer_autores_catalogo(catalogo, cache_file)

    if not query:
        return _buscar_en_sitio_gimmick_and_co(query)

    resultados_sitio = _buscar_en_sitio_gimmick_and_co(query)
    if isinstance(resultados_sitio, str):
        return resultados_sitio

    termino = _normalizar(query)

    def coincide(item):
        titulo = item.get('titulo_completo') or item.get('nombre', '')
        autor = item.get('autores', '')
        return _coincide_producto(termino, titulo, autor, item.get('es_libro'))

    por_url = {p['url']: p for p in catalogo}
    vistos = set()
    resultados = []
    for p in resultados_sitio:
        if p['url'] in vistos:
            continue
        meta = por_url.get(p['url'])
        if meta:
            p['titulo_completo'] = meta.get('titulo_completo', meta['nombre'])
            p['autores'] = meta.get('autores', '')
            p['es_libro'] = True
        if coincide(p):
            resultados.append(p)
            vistos.add(p['url'])

    for p in catalogo:
        if p['url'] in vistos:
            continue
        item = dict(p, titulo_completo=p.get('titulo_completo', p['nombre']))
        if coincide(item):
            resultados.append(item)
            vistos.add(p['url'])

    return resultados


def _url_segura(url):
    """Codifica los caracteres no ASCII de la ruta (urllib.request exige ASCII)."""
    partes = urllib.parse.urlsplit(url)
    ruta = urllib.parse.quote(partes.path, safe='/()!$,;:@&=+\'%.-_~')
    consulta = urllib.parse.quote(partes.query, safe='=&?/%+,;:@\'.-_~')
    return urllib.parse.urlunsplit((partes.scheme, partes.netloc, ruta, consulta, partes.fragment))


def _magos_fetch(url, headers, timeout=12):
    """Descarga el contenido de una URL de Magos Artesanos."""
    req = urllib.request.Request(_url_segura(url), headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read().decode('utf-8', errors='ignore')


def _magos_decode_prices(js_text):
    """
    Decodifica los registros de precios hexadecimales de ShopFactory (var _prc = [...]).
    Devuelve un dict: 'P<sku>' -> (precio_base, tipo_descuento, valor_descuento, limite_tiempo)
    """
    m = re.search(r'var _prc=\[(.*?)\];', js_text, re.DOTALL)
    precios = {}
    if not m:
        return precios
    for hx in re.findall(r"'([0-9A-Fa-f]+)'", m.group(1)):
        try:
            campos = bytes.fromhex(hx).decode('latin1').split('~')
        except (ValueError, UnicodeDecodeError):
            continue
        if len(campos) < 8 or not campos[0].startswith('P'):
            continue
        try:
            base = float(campos[1])
        except ValueError:
            continue
        precios[campos[0]] = (base, campos[5], campos[6], campos[7])
    return precios


def _magos_descuento_activo(tlim, ahora=None):
    """Comprueba si un descuento con rango de fechas ShopFactory está vigente."""
    if not tlim:
        return True
    partes = tlim.split(',')
    if len(partes) == 1 or partes[0] == '':
        return True
    ahora = ahora if ahora is not None else time.time()
    try:
        desde, hasta = int(partes[0]), int(partes[1])
        rep = int(partes[2]) if len(partes) > 2 and partes[2] else 0
        freq = int(partes[3]) if len(partes) > 3 and partes[3] else 0
    except ValueError:
        return False
    for i in range(rep + 1):
        offset = i * freq * 86400
        if desde + offset <= ahora <= hasta + offset:
            return True
    return False


def _magos_precio_real(registro, ahora=None):
    """Calcula el precio efectivo aplicando el descuento sólo si está vigente."""
    base, tipo, valor, tlim = registro
    if tipo == '1':  # Descuento porcentual
        try:
            pct = float(valor)
        except ValueError:
            return base
        if _magos_descuento_activo(tlim, ahora):
            return round(base * (1 - pct / 100), 2)
    return base


def _construir_cache_magos_artesanos(cache_file):
    """
    Construye el cache completo de Magos Artesanos.
    Los JSON-LD del sitio aplican descuentos caducados (ej. Phone Phreak a 4.50 €
    en vez de 44,95 €), así que los precios reales se obtienen de los ficheros
    dinámicos de ShopFactory (ldjs 'dXX__YY.js'), que contienen el precio base y
    el rango de validez del descuento.
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed
    import time

    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    sitemap_url = "https://www.magosartesanos.com/sitemap.xml"
    xml = _magos_fetch(sitemap_url, headers, timeout=timeout_tienda('Magos Artesanos'))
    urls = re.findall(r'<loc>(https://www\.magosartesanos\.com/contents/es/p\d+(?:_[^<]+)?\.html)</loc>', xml)
    print(f'Total URLs en sitemap: {len(urls)}')

    def procesar_pagina(url):
        try:
            html = _magos_fetch(url, headers)
        except Exception:
            return url, None, []
        # Nombre del JS dinámico con los precios reales
        ldjs = re.findall(r"ldjs\('([^']+\.js)'\)", html)
        soup = BeautifulSoup(html, 'html.parser')
        for script in soup.find_all('script', type='application/ld+json'):
            if not script.string:
                continue
            try:
                data_json = json.loads(script.string)
            except json.JSONDecodeError:
                continue
            items = data_json if isinstance(data_json, list) else [data_json]
            for item in items:
                if isinstance(item, dict) and item.get('@type') == 'Product':
                    return url, item, ldjs
        return url, None, ldjs

    productos = []
    js_files = set()
    with ThreadPoolExecutor(max_workers=16) as executor:
        futuros = [executor.submit(procesar_pagina, url) for url in urls]
        for i, futuro in enumerate(as_completed(futuros), 1):
            url, item, ldjs = futuro.result()
            js_files.update(ldjs)
            if item:
                productos.append((url, item))
            if i % 400 == 0:
                print(f'Procesando {i}/{len(urls)}...')

    # Descargar y decodificar todos los ficheros dinámicos de precios
    mapa_precios = {}
    base_js = "https://www.magosartesanos.com/contents/es/"

    def procesar_js(nombre):
        try:
            js_text = _magos_fetch(base_js + nombre + '?lmd=f', headers)
            return _magos_decode_prices(js_text)
        except Exception:
            return {}

    with ThreadPoolExecutor(max_workers=16) as executor:
        for precios in executor.map(procesar_js, sorted(js_files)):
            mapa_precios.update(precios)
    print(f'Ficheros de precios: {len(js_files)} | Registros: {len(mapa_precios)}')

    ahora = time.time()
    products_cache = []
    for url, item in productos:
        nombre = item.get('name', 'Sin nombre')
        sku = str(item.get('sku', ''))
        offers = item.get('offers', {})
        if isinstance(offers, dict):
            precio_raw = offers.get('price', '0')
            currency = offers.get('priceCurrency', 'EUR')
            precio = f"{precio_raw} {currency}"
            availability = offers.get('availability', '')
            en_stock = 'InStock' in availability
            estado_stock = "En stock" if en_stock else ("Agotado" if 'OutOfStock' in availability else "Desconocido")
        else:
            precio = "Sin precio"
            estado_stock = "Desconocido"
            en_stock = False

        # Precio real desde ShopFactory (sólo aplica descuentos vigentes)
        registro = mapa_precios.get('P' + sku)
        if registro is not None:
            precio = f"{_magos_precio_real(registro, ahora):.2f}".replace('.', ',') + f" {currency}"

        imagen = item.get('image', '')
        if isinstance(imagen, list):
            imagen = imagen[0] if imagen else ''

        products_cache.append({
            'nombre': nombre,
            'precio': precio,
            'url': item.get('url', url),
            'imagen': imagen,
            'stock': estado_stock,
            'en_stock': en_stock,
            'tienda': 'Magos Artesanos',
            'sku': sku
        })

    with open(cache_file, 'w', encoding='utf-8') as f:
        json.dump(products_cache, f, ensure_ascii=False)
    print(f'Cache guardado: {len(products_cache)} productos')
    return products_cache


def _normalizar(texto):
    """Minúsculas sin acentos ni apóstrofos, para búsquedas tolerantes."""
    import unicodedata
    texto = texto.lower().replace('´', '').replace('’', '').replace("'", '')
    return ''.join(c for c in unicodedata.normalize('NFD', texto)
                   if unicodedata.category(c) != 'Mn')


_LIBROS_MA_EXTRA = {
    'el libro de fuego',
    'este libro transformara tu mente',
    'libro de magia pablo minguet 1733'
}


def _es_libro_magos_artesanas(nombre, url=''):
    """Marca como libro los productos tipo '… - Autor - LibroDescarga' y algunos nombres claros."""
    n = nombre.lower().replace(' ', '')
    if 'librodescarga' in n or 'librodescarga' in (url or '').lower():
        return True
    return _normalizar(nombre) in _LIBROS_MA_EXTRA


def _extraer_autor_magos_artesanas(nombre):
    """Extrae el autor de un producto de Magos Artesanas (ebooks tipo 'X - Autor - LibroDescarga')."""
    autores = _cargar_autores_conocidos()
    t = re.sub(r'\s*-\s*LibroDescarga\s*$', '', nombre).strip()

    # Patrón "Título - Autor"
    m = re.search(r'\s+-\s+([^-]+)$', t)
    if m:
        cand = _limpiar_autor_as(m.group(1))
        if (_coincidir_autor_conocido(cand, autores)
                or (_autor_plausible_as(cand) and len(cand.split()) >= 2)):
            return _corregir_alias_autor(cand)

    # Patrón "Título de Autor" / "por Autor" / "by Autor"
    for patron in (r'\s+(?:de|por|by)\s+(.+)$',):
        m = re.search(patron, t, re.I)
        if m:
            cand = _limpiar_autor_as(m.group(1))
            if _coincidir_autor_conocido(cand, autores) or _autor_plausible_as(cand):
                return _corregir_alias_autor(cand)
    return ''


def buscar_productos_magos_artesanos(query):
    """
    Busca productos en Magos Artesanos usando cache completo de productos.
    El cache se actualiza cada 24 horas con precios reales de ShopFactory.
    """
    import os
    import time

    CACHE_FILE = os.path.join(os.path.dirname(__file__), 'magos_artesanos_products_cache.json')
    CACHE_TTL = 86400  # 24 horas

    # Alias de nombres habituales en español/inglés para el mismo truco
    alias = {'bota': ['bota', 'bounce']}
    terminos = []
    for term in _normalizar(query).split():
        alternativas = alias.get(term, [term])
        terminos.append([_normalizar(a) for a in alternativas])

    try:
        products_cache = None
        if os.path.exists(CACHE_FILE):
            mtime = os.path.getmtime(CACHE_FILE)
            if time.time() - mtime < CACHE_TTL:
                with open(CACHE_FILE, 'r', encoding='utf-8') as f:
                    products_cache = json.load(f)
                print(f'Usando cache de productos: {len(products_cache)} productos')

        if products_cache is None:
            print('Construyendo cache completo de productos...')
            products_cache = _construir_cache_magos_artesanos(CACHE_FILE)

        for prod in products_cache:
            prod['es_libro'] = _es_libro_magos_artesanas(prod.get('nombre', ''), prod.get('url', ''))
            if prod['es_libro']:
                prod['autores'] = _extraer_autor_magos_artesanas(prod.get('nombre', ''))

        resultados = []
        for prod in products_cache:
            nombre = _normalizar(prod.get('nombre', ''))
            slug = _normalizar(prod.get('url', '').rsplit('/', 1)[-1])
            haystack = nombre + ' ' + slug
            if not all(any(_coincide_termino(haystack, alt) for alt in alternativas)
                       for alternativas in terminos):
                # Autor solo para libros (es_libro)
                if not (prod.get('es_libro')
                        and all(any(_coincide_termino(prod.get('autores', ''), alt)
                                    for alt in alternativas)
                                for alternativas in terminos)):
                    continue
            resultados.append(prod)

        return resultados

    except Exception as e:
        return f"Error Magos Artesanos: {e}"


def _construir_cache_libros_de_magia(cache_file):
    """Construye el cache completo del catálogo de Libros de Magia con autores."""
    import os
    import time
    from concurrent.futures import ThreadPoolExecutor

    headers = {'User-Agent': 'Mozilla/5.0'}
    base = 'https://www.librosdemagia.com/catalogo/libros'

    def obtener_pagina(pag):
        url = base + (f'/pagina/{pag}' if pag > 1 else '')
        try:
            req = urllib.request.Request(url, headers=headers)
            html = urllib.request.urlopen(req, timeout=30).read()
            s = BeautifulSoup(html, 'html.parser')
            items = []
            for p in s.select('.product'):
                title_div = p.find('div', class_='product-title')
                h3 = title_div.find('h3') if title_div else None
                if not h3:
                    continue
                a_h3 = h3.find('a')
                nombre = h3.get_text(strip=True)
                href = a_h3.get('href', '') if a_h3 else ''
                if href.startswith('/'):
                    href = f'https://www.librosdemagia.com{href}'

                img_link = p.find('a', class_='product-image')
                if not href and img_link:
                    href = img_link.get('href', '')
                    if href.startswith('/'):
                        href = f'https://www.librosdemagia.com{href}'

                img_elem = p.find('img')
                imagen = img_elem.get('src') if img_elem else ''
                if imagen.startswith('/'):
                    imagen = f'https://www.librosdemagia.com{imagen}'
                elif imagen.startswith('Documentos'):
                    imagen = f'https://www.librosdemagia.com/{imagen}'

                precio_elem = p.select_one('.product-price ins')
                precio = precio_elem.get_text(strip=True) if precio_elem else 'Sin precio'
                if precio and '€' not in precio:
                    precio += ' €'

                items.append({
                    'nombre': nombre, 'precio': precio, 'url': href,
                    'imagen': imagen, 'stock': 'En stock', 'en_stock': True,
                    'tienda': 'Libros de Magia'
                })
            return items
        except Exception:
            return []

    # Descubrir el número total de páginas del catálogo
    try:
        html0 = urllib.request.urlopen(urllib.request.Request(base, headers=headers), timeout=30).read()
        s0 = BeautifulSoup(html0, 'html.parser')
        nums = [int(m.group(1)) for a in s0.find_all('a', href=True)
                if (m := re.search(r'/pagina/(\d+)', a['href']))]
        ultima = max(nums) if nums else 1
    except Exception:
        ultima = 1

    productos = {}
    with ThreadPoolExecutor(max_workers=10) as executor:
        for items in executor.map(obtener_pagina, range(1, ultima + 1)):
            for item in items:
                if item['url']:
                    productos[item['url']] = item

    # Completar el autor desde la ficha ([itemprop="author"])
    def completar_autor(item):
        try:
            req = urllib.request.Request(item['url'], headers=headers)
            with urllib.request.urlopen(req, timeout=30) as response:
                d = BeautifulSoup(response.read(), 'html.parser')
            autor = d.select_one('[itemprop="author"]')
            if autor:
                item['autores'] = autor.get_text(' ', strip=True)
        except Exception:
            pass
        item.setdefault('autores', '')
        # Excluir merchandising (p. ej. tote bags) de la búsqueda por autor
        item['es_libro'] = 'tote bag' not in item['nombre'].lower()
        return item

    with ThreadPoolExecutor(max_workers=12) as executor:
        catalogo = list(executor.map(completar_autor, productos.values()))

    with open(cache_file, 'w', encoding='utf-8') as f:
        json.dump(catalogo, f, ensure_ascii=False)
    print(f'Cache Libros de Magia guardado: {len(catalogo)} productos')
    return catalogo


def _compactar(texto):
    """Minúsculas sin acentos, espacios ni puntuación (para comparar nombres de autores)."""
    return re.sub(r'[^a-z0-9]', '', _normalizar(texto or ''))


# Sinónimos ES/EN para búsquedas cross-idioma (tiendas UK/ES).
_SINONIMOS_GRUPOS = [
    {'baraja', 'barajas', 'deck', 'decks', 'card', 'cards', 'carta', 'cartas'},
    {'moneda', 'monedas', 'coin', 'coins'},
    {'libro', 'libros', 'book', 'books', 'ebook', 'ebooks'},
    {'cuerda', 'cuerdas', 'rope', 'ropes', 'cord', 'string'},
    {'anillo', 'anillos', 'ring', 'rings'},
    {'pelota', 'pelotas', 'bola', 'bolas', 'ball', 'balls', 'spongeball', 'spongeballs'},
    {'panuelo', 'panuelos', 'silk', 'silks', 'handkerchief', 'foulard'},
    {'copa', 'copas', 'cup', 'cups'},
    {'mentalismo', 'mentalism', 'mental', 'mentalist'},
    {'goma', 'gomas', 'elastico', 'elasticos', 'elasticas', 'rubber', 'rubberband'},
    {'billete', 'billetes', 'bill', 'bills', 'note', 'banknote'},
    {'guante', 'guantes', 'glove', 'gloves'},
    {'caja', 'cajas', 'box', 'boxes'},
    {'bolsa', 'bolsas', 'bag', 'bags'},
    {'varita', 'varitas', 'wand', 'wands'},
    {'descarga', 'descargas', 'download', 'downloads'},
    {'video', 'videos', 'dvd', 'dvds'},
    {'rutina', 'rutinas', 'routine', 'routines'},
    {'trucos', 'truco', 'trick', 'tricks'},
    {'aparecer', 'aparicion', 'appear', 'appearance', 'production'},
    {'desaparecer', 'desaparicion', 'disappear', 'vanish', 'vanishing'},
    {'cambio', 'cambios', 'change', 'changes', 'transformation'},
    {'prediccion', 'prediction'},
    {'levitacion', 'levitation', 'levitate'},
    {'suspension', 'suspension', 'floating', 'float'},
    {'closeup', 'close-up'},
]
_SINONIMO_POR_TOKEN = {}
for _g in _SINONIMOS_GRUPOS:
    for _t in _g:
        _SINONIMO_POR_TOKEN.setdefault(_t, set()).update(_g - {_t})


# Frases equivalentes ES/EN (normalizadas) para matching y búsqueda.
_SINONIMOS_FRASES = [
    ('fuera de este mundo', 'out of this world'),
    ('fuera de este mundo', 'out of this world ootw'),
    ('fuera de este mundo', 'ootw'),
    ('cartas al numero', 'cards to number'),
    ('carta al numero', 'card to number'),
    ('carta ambiciosa', 'ambitious card'),
    ('cartas ambiciosas', 'ambitious card'),
    ('monte de tres cartas', 'three card monte'),
    ('tres cartas monte', 'three card monte'),
    ('asamblea de ases', 'ace assembly'),
    ('ace assembly', 'asamblea de ases'),
    ('triunfo', 'triumph'),
    ('viaje de ases', 'travelers'),
    ('los viajeros', 'travelers'),
    ('aceitosos', 'oilers'),
    ('aceitosas', 'oilers'),
    ('la mujer del mago', 'magicians wife'),
    ('sueño de ases', 'ace dream'),
]

_SINONIMO_PREFERIDO = {
    'baraja': 'deck', 'barajas': 'decks', 'carta': 'card', 'cartas': 'cards',
    'deck': 'baraja', 'decks': 'barajas', 'card': 'carta', 'cards': 'cartas',
    'moneda': 'coin', 'monedas': 'coins', 'coin': 'moneda', 'coins': 'monedas',
    'libro': 'book', 'libros': 'books', 'book': 'libro', 'books': 'libros',
    'cuerda': 'rope', 'cuerdas': 'ropes', 'rope': 'cuerda', 'ropes': 'cuerdas',
    'anillo': 'ring', 'anillos': 'rings', 'ring': 'anillo', 'rings': 'anillos',
    'pelota': 'ball', 'pelotas': 'balls', 'bola': 'ball', 'bolas': 'balls', 'ball': 'pelota', 'balls': 'pelotas',
    'panuelo': 'silk', 'panuelos': 'silks', 'silk': 'panuelo', 'silks': 'panuelos',
    'copa': 'cup', 'copas': 'cups', 'cup': 'copa', 'cups': 'copas',
    'mentalismo': 'mentalism', 'mentalism': 'mentalismo',
    'goma': 'rubber', 'gomas': 'rubber', 'elastico': 'rubber', 'elasticos': 'rubber', 'rubber': 'goma', 'rubberband': 'goma',
    'billete': 'bill', 'billetes': 'bills', 'bill': 'billete', 'bills': 'billetes',
    'guante': 'glove', 'guantes': 'gloves', 'glove': 'guante', 'gloves': 'guantes',
    'caja': 'box', 'cajas': 'boxes', 'box': 'caja', 'boxes': 'cajas',
    'bolsa': 'bag', 'bolsas': 'bags', 'bag': 'bolsa', 'bags': 'bolsas',
    'varita': 'wand', 'varitas': 'wands', 'wand': 'varita', 'wands': 'varitas',
    'descarga': 'download', 'descargas': 'downloads', 'download': 'descarga', 'downloads': 'descargas',
    'truco': 'trick', 'trucos': 'tricks', 'trick': 'truco', 'tricks': 'trucos',
    'rutina': 'routine', 'rutinas': 'routines', 'routine': 'rutina', 'routines': 'rutinas',
    'aparecer': 'appear', 'aparicion': 'appearance', 'appear': 'aparecer', 'appearance': 'aparicion', 'production': 'aparicion',
    'desaparecer': 'vanish', 'desaparicion': 'vanishing', 'vanish': 'desaparecer', 'vanishing': 'desaparicion', 'disappear': 'desaparecer',
    'cambio': 'change', 'cambios': 'changes', 'change': 'cambio', 'changes': 'cambios', 'transformation': 'cambio',
    'prediccion': 'prediction', 'prediction': 'prediccion',
    'levitacion': 'levitation', 'levitation': 'levitacion', 'levitate': 'levitacion',
    'flotacion': 'floating', 'floating': 'levitacion', 'float': 'levitacion',
}


def _variantes_sinonimo_termino(termino):
    """Devuelve variantes del término sustituyendo tokens/frases por sinónimos ES/EN."""
    if not termino:
        return []
    vistos = set()
    out = []

    def _add(v):
        v = (v or '').strip()
        if v and v != termino and v not in vistos:
            vistos.add(v)
            out.append(v)

    # Frases equivalentes (p. ej. "fuera de este mundo" <-> "out of this world")
    norm = termino
    for a, b in _SINONIMOS_FRASES:
        if a in norm:
            _add(norm.replace(a, b))
        if b in norm:
            _add(norm.replace(b, a))
    # también probar si la query completa es una frase conocida
    for a, b in _SINONIMOS_FRASES:
        if norm == a:
            _add(b)
        if norm == b:
            _add(a)

    tokens = termino.split()
    # sustituir un token a la vez (evita explosión combinatoria)
    for i, tok in enumerate(tokens):
        sins = list(_SINONIMO_POR_TOKEN.get(tok, []))
        pref = _SINONIMO_PREFERIDO.get(tok)
        sins.sort(key=lambda s: (0 if s == pref else 1, 0 if len(s) <= 5 else 1, s))
        for sin in sins:
            alt = tokens[:i] + [sin] + tokens[i + 1:]
            _add(' '.join(alt))
    return out[:8]


def _consultas_busqueda_tienda(query, tienda=''):
    """Lista de consultas a intentar en una tienda (original + sinónimos si aplica)."""
    q = (query or '').strip()
    if not q:
        return ['']
    consultas = [q]
    norm = _normalizar(q)
    # Para tiendas UK, probar también sinónimos (su buscador suele ser monolingüe)
    tiendas_uk = {'Alakazam', 'International Magic', 'Vanishing Inc.'}
    tokens = norm.split()
    if tienda in tiendas_uk or len(tokens) <= 2:
        for alt in _variantes_sinonimo_termino(norm):
            # evitar consultas demasiado genéricas
            if alt and alt not in {_normalizar(c) for c in consultas}:
                consultas.append(alt)
    # no disparar demasiadas peticiones
    return consultas[:4]


def _coincide_termino(texto, termino):
    """Coincidencia por palabra completa, tolerando acentos y separadores variables.

    Evita falsos positivos como "sara" dentro de "cesaral" o "gea" dentro de
    "géantes", y admite variantes de puntuación/espaciado ("sandwich 3s" /
    "sandwich3s") y unión/separación de palabras ("arcoiris" / "arco iris").
    También admite sinónimos ES/EN comunes (baraja/deck, moneda/coin, etc.).
    """
    if not termino:
        return False

    def _coincide_termino_simple(texto_norm, termino_norm):
        def _raiz_plural(w):
            # Tolerancia simple singular/plural (ES/EN) para mejorar recall.
            if len(w) >= 5 and w.endswith('es') and w not in ('jueves', 'lunes', 'martes', 'miercoles'):
                return w[:-2]
            if len(w) >= 4 and w.endswith('s') and not w.endswith(('ss', 'us', 'is')):
                return w[:-1]
            return w

        palabras = [w for w in termino_norm.split() if w]
        if not palabras:
            return False
        partes = []
        for w in palabras:
            root = _raiz_plural(w)
            if root != w and len(root) >= 3:
                partes.append(re.escape(root) + r'(?:es|s)?')
            elif len(w) >= 4:
                partes.append(re.escape(w) + r'(?:es|s)?')
            else:
                partes.append(re.escape(w))
        patron = (r'(?<![a-z0-9])' + r'[^a-z0-9]*'.join(partes)
                  + r'(?![a-z0-9])')
        if re.search(patron, texto_norm):
            return True
        compact = re.sub(r'[^a-z0-9]', '', termino_norm)
        if len(compact) >= 5:
            patron_flexible = r'(?<![a-z0-9])' + r'\s*'.join(re.escape(c) for c in compact) + r'(?![a-z0-9])'
            if re.search(patron_flexible, texto_norm):
                return True
        # Variante compacta tolerando plural simple al final
        compact_root = _raiz_plural(compact)
        if compact_root != compact and len(compact_root) >= 5:
            patron_flexible = r'(?<![a-z0-9])' + r'\s*'.join(re.escape(c) for c in compact_root) + r'(?:es|s)?' + r'(?![a-z0-9])'
            if re.search(patron_flexible, texto_norm):
                return True
        if len(termino_norm) >= 6 and re.search(r'[a-z]\d|\d[a-z]', termino_norm):
            from difflib import SequenceMatcher
            digitos = re.findall(r'\d+', termino_norm)
            for token in re.findall(r'[a-z0-9]+', texto_norm):
                if (re.findall(r'\d+', token) == digitos
                        and abs(len(token) - len(termino_norm)) <= 2
                        and SequenceMatcher(None, token, termino_norm).ratio() >= 0.9):
                    return True
        return False

    norm = _normalizar(texto or '')
    if _coincide_termino_simple(norm, termino):
        return True
    for alt in _variantes_sinonimo_termino(termino):
        if _coincide_termino_simple(norm, alt):
            return True
    return False


def _coincide_producto(termino, titulo, autor='', es_libro=False):
    """Coincide por palabra completa en título y en autor (si está disponible)."""
    if _coincide_termino(titulo, termino):
        return True
    return bool(autor and _coincide_termino(autor, termino))


def _buscar_en_sitio_libros_de_magia(query):
    """Usa el buscador del propio sitio (respeta su comportamiento original)."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://www.librosdemagia.com/catalogo/libros/busqueda/{query_encoded}"
    headers = {'User-Agent': 'Mozilla/5.0'}
    req = urllib.request.Request(url, headers=headers)

    try:
        with urllib.request.urlopen(req, timeout=timeout_tienda('Libros de Magia')) as response:
            soup = BeautifulSoup(response.read(), 'html.parser')
        resultados = []

        for p in soup.select('.product'):
            title_div = p.find('div', class_='product-title')
            h3 = title_div.find('h3') if title_div else None
            if h3:
                nombre = h3.get_text(strip=True)
                a_h3 = h3.find('a')
                href = a_h3.get('href', '') if a_h3 else ''
            else:
                nombre = title_div.get_text(strip=True) if title_div else "Sin nombre"
                href = ''

            if href.startswith('/'):
                href = f'https://www.librosdemagia.com{href}'

            img_link = p.find('a', class_='product-image')
            if not href and img_link:
                href = img_link.get('href', '')
                if href.startswith('/'):
                    href = f'https://www.librosdemagia.com{href}'

            img_elem = p.find('img')
            imagen = img_elem.get('src') if img_elem else ''
            if imagen.startswith('/'):
                imagen = f'https://www.librosdemagia.com{imagen}'
            elif imagen.startswith('Documentos'):
                imagen = f'https://www.librosdemagia.com/{imagen}'

            precio_elem = p.select_one('.product-price ins')
            precio = precio_elem.get_text(strip=True) if precio_elem else 'Sin precio'
            if precio and '€' not in precio:
                precio += ' €'

            resultados.append({
                'nombre': nombre, 'precio': precio, 'url': href,
                'imagen': imagen, 'stock': 'En stock', 'en_stock': True,
                'tienda': 'Libros de Magia'
            })
        return resultados
    except Exception:
        return []


def buscar_productos_libros_de_magia(query):
    """Busca en Libros de Magia por título y, solo si es libro, por autor."""
    import os
    import time

    cache_file = os.path.join(os.path.dirname(__file__), 'libros_de_magia_products_cache.json')
    catalogo = None
    if (os.path.exists(cache_file)
            and time.time() - os.path.getmtime(cache_file) < 86400):
        try:
            with open(cache_file, 'r', encoding='utf-8') as f:
                catalogo = json.load(f)
        except (OSError, json.JSONDecodeError):
            catalogo = None
    if catalogo is None:
        catalogo = _construir_cache_libros_de_magia(cache_file)
    catalogo = _enriquecer_autores_catalogo(catalogo, cache_file)

    if not query:
        return catalogo

    # 1) Resultados del buscador del sitio (p. ej. "jose que soy yo" -> "Jose QueSoyYo")
    resultados = _buscar_en_sitio_libros_de_magia(query)
    por_url = {p['url']: p for p in catalogo}
    vistos = set()
    for p in resultados:
        vistos.add(p['url'])
        # Enriquecer con autor/es_libro del cache cuando esté disponible
        meta = por_url.get(p['url'])
        if meta:
            p['autores'] = meta.get('autores', '')
            p['es_libro'] = meta.get('es_libro', True)

    # 2) Coincidencias adicionales por título o autor desde el cache completo
    termino = _normalizar(query)
    for p in catalogo:
        if p['url'] in vistos:
            continue
        coincide = _coincide_producto(termino, p['nombre'],
                                      p.get('autores', ''), p.get('es_libro'))
        if coincide:
            resultados.append(dict(p))
            vistos.add(p['url'])

    return resultados


def _obtener_autores_caballo_del_malo(urls, headers):
    """
    Obtiene los autores de los libros de Caballo del Malo desde la ficha de cada
    producto y los guarda en cache 24 h (la tienda no expone autores en el listado).
    Devuelve un dict: url_producto -> cadena de autores.
    """
    import os
    import time
    from concurrent.futures import ThreadPoolExecutor

    cache_file = os.path.join(os.path.dirname(__file__), 'caballo_del_malo_products_cache.json')
    cache = {}
    if (os.path.exists(cache_file)
            and time.time() - os.path.getmtime(cache_file) < 86400):
        try:
            with open(cache_file, 'r', encoding='utf-8') as f:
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
        with open(cache_file, 'w', encoding='utf-8') as f:
            json.dump(cache, f, ensure_ascii=False)
    except OSError:
        pass
    return cache


def buscar_productos_caballo_del_malo(query):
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
                precio = precio_elem.get_text(strip=True) if precio_elem else "Sin precio"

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
    except Exception as e: return f"Error Caballo del Malo: {e}"

def _es_libro_magicaplanet(url, nombre=''):
    """Libros en MagicaPlanet: categoría 14 en la URL del producto."""
    if re.search(r'detalle_vuelta_magia_\d+_14_', url or ''):
        return True
    return False


def _extraer_autor_magicaplanet(nombre, h1='', descripcion=''):
    """Extrae autor desde h1/nombre/descripción de MagicaPlanet."""
    # h1 suele ser: "Card College Volume 1 (Roberto Giobbi) 1"
    for texto in (h1, nombre, descripcion):
        texto = (texto or '').strip()
        if not texto:
            continue
        m = re.search(r'\(([^()]{4,80})\)\s*\d*\s*$', texto)
        if m:
            cand = m.group(1).strip()
            if _coincidir_autor_conocido(cand, _cargar_autores_conocidos()) or _autor_plausible_as(cand):
                return _corregir_alias_autor(_limpiar_autor_as(cand))
    # fallback genérico
    autor = _extraer_autor_libro(h1 or nombre, descripcion)
    if not autor:
        for texto in (h1, nombre):
            m = re.search(r'\b(?:de|por|by)\s+([A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñ]+(?:\s+(?:de(?:l)?|la|los|las|y|e)\s+)?(?:[A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñ]+){0,3})\s*$', texto or '')
            if m:
                cand = _limpiar_autor_as(m.group(1))
                if _coincidir_autor_conocido(cand, _cargar_autores_conocidos()) or _autor_plausible_as(cand):
                    autor = _corregir_alias_autor(cand)
                    break
    return autor


def _closeup_get(url, headers=None, timeout=20):
    """GET con tolerancia al problema SSL/conexión de closeupmagicshop."""
    import time as _t
    import requests, urllib3
    import subprocess
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    hdrs = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Connection': 'close'}
    if headers:
        hdrs.update(headers)
    last = None
    # curl.exe primero: en este entorno es más fiable para este dominio.
    for i in range(3):
        try:
            cmd = ['curl.exe', '-s', '-L', '-A', 'Mozilla/5.0',
                   '-H', 'Connection: close',
                   '--max-time', str(timeout), '--retry', '2', '--retry-delay', '1', url]
            r = subprocess.run(cmd, capture_output=True, timeout=timeout + 15)
            text = r.stdout.decode('utf-8', errors='ignore')
            if text.strip():
                return text
            last = Exception(f'curl empty (rc={r.returncode})')
        except Exception as e:
            last = e
        _t.sleep(1)
    # Fallback: requests
    for i in range(2):
        try:
            r = requests.get(url, headers=hdrs, timeout=timeout, verify=False)
            r.encoding = r.apparent_encoding or 'utf-8'
            if r.status_code == 200 and r.text:
                return r.text
            last = Exception(f'HTTP {r.status_code}')
        except Exception as e:
            last = e
        _t.sleep(0.5)
    raise last


def _es_libro_closeupmagicshop(url, nombre=''):
    # Los libros se determinan por pertenecer a la categoría de libros (caché).
    return bool(re.search(r'/libros', (url or '').lower())) or bool(re.search(r'\blibro\b', (nombre or '').lower()))


def _construir_cache_closeupmagicshop(cache_file):
    """Construye caché de libros de CloseUpMagicShop desde la categoría Libros (238)."""
    from concurrent.futures import ThreadPoolExecutor

    base = 'https://www.closeupmagicshop.com/238-libros'
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
               'Accept-Language': 'es-ES,es;q=0.9,en;q=0.8', 'Connection': 'close'}

    def obtener_pagina(pag):
        url = base if pag == 1 else f"{base}?page={pag}"
        try:
            soup = BeautifulSoup(_closeup_get(url, headers, timeout=20), 'html.parser')
            items = []
            for p in soup.select('article.product-miniature'):
                a = p.select_one('.product-title a, h2 a, h3 a')
                if not a:
                    continue
                nombre = a.get_text(' ', strip=True)
                href = a.get('href', '')
                precio_el = p.select_one('.product-price, .price')
                precio = precio_el.get_text(' ', strip=True) if precio_el else 'Sin precio'
                img = p.select_one('img')
                imagen = (img.get('data-full-size-image-url') or img.get('data-src') or img.get('src') or '') if img else ''
                flags = [f.get_text(' ', strip=True).lower() for f in p.select('.product-flag')]
                sin_stock = any('agotado' in f or 'out of stock' in f or 'sin stock' in f for f in flags)
                avail = p.select_one('.product-availability, .availability')
                if avail:
                    t = avail.get_text(' ', strip=True).lower()
                    if 'agotado' in t or 'sin stock' in t:
                        sin_stock = True
                items.append({
                    'nombre': nombre,
                    'precio': precio,
                    'url': href,
                    'imagen': imagen,
                    'stock': 'Agotado' if sin_stock else 'En stock',
                    'en_stock': not sin_stock,
                    'tienda': 'CloseUpMagicShop',
                    'es_libro': True
                })
            return items
        except Exception:
            return []

    try:
        s0 = BeautifulSoup(_closeup_get(base, headers, timeout=20), 'html.parser')
        nums = [int(m.group(1)) for a in s0.find_all('a', href=True)
                if (m := re.search(r'[?&]page=(\d+)', a['href']))]
        ultima = max(nums) if nums else 1
    except Exception:
        ultima = 1

    libros = {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        for items in ex.map(obtener_pagina, range(1, ultima + 1)):
            for item in items:
                if item['url']:
                    libros[item['url']] = item

    def completar(item):
        try:
            d = BeautifulSoup(_closeup_get(item['url'], headers, timeout=20), 'html.parser')
            h1 = d.find('h1')
            h1txt = h1.get_text(' ', strip=True) if h1 else item['nombre']
            desc_el = d.select_one('.product-description-short, .product-description, #description')
            desc = desc_el.get_text(' ', strip=True) if desc_el else ''
            item['titulo_completo'] = h1txt
            autor = _extraer_autor_libro(h1txt, desc)
            conocido = _coincidir_autor_conocido(autor, _cargar_autores_conocidos()) if autor else ''
            if not conocido:
                # Probar con descripción/título invertido ("Título - Autor" en desc)
                autor2 = _extraer_autor_libro(desc, '') or _extraer_autor_libro(item['nombre'], desc)
                if autor2:
                    autor = autor2
            item['autores'] = autor
        except Exception:
            item['autores'] = _extraer_autor_libro(item['nombre'], '')
        return item

    with ThreadPoolExecutor(max_workers=6) as ex:
        catalogo = list(ex.map(completar, libros.values()))

    if catalogo:
        with open(cache_file, 'w', encoding='utf-8') as f:
            json.dump(catalogo, f, ensure_ascii=False)
        print(f'Cache CloseUpMagicShop guardado: {len(catalogo)} libros')
    else:
        print('Cache CloseUpMagicShop: no se pudo construir (0 libros)')
    return catalogo


def _buscar_en_sitio_closeupmagicshop(query):
    """Busca en CloseUpMagicShop (PrestaShop + iqitsearch)."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://www.closeupmagicshop.com/module/iqitsearch/searchiqit?s={query_encoded}"
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
               'Accept-Language': 'es-ES,es;q=0.9,en;q=0.8', 'Connection': 'close'}
    try:
        soup = BeautifulSoup(_closeup_get(url, headers, timeout=timeout_tienda('CloseUpMagicShop')),
                             'html.parser')
        resultados = []
        vistos = set()
        for p in soup.select('article.product-miniature'):
            a = p.select_one('.product-title a, h2 a, h3 a')
            if not a:
                continue
            nombre = a.get_text(' ', strip=True)
            href = a.get('href', '')
            if not href or href in vistos:
                continue
            vistos.add(href)
            precio_el = p.select_one('.product-price, .price')
            precio = precio_el.get_text(' ', strip=True) if precio_el else 'Sin precio'
            img = p.select_one('img')
            imagen = (img.get('data-full-size-image-url') or img.get('data-src') or img.get('src') or '') if img else ''
            sin_stock = False
            flags = [f.get_text(' ', strip=True).lower() for f in p.select('.product-flag')]
            if any('agotado' in f or 'sin stock' in f for f in flags):
                sin_stock = True
            avail = p.select_one('.product-availability')
            if avail:
                t = avail.get_text(' ', strip=True).lower()
                if 'agotado' in t or 'sin stock' in t:
                    sin_stock = True
                elif 'disponible' in t or 'en stock' in t:
                    sin_stock = False
            btn = p.select_one('button.add-to-cart')
            if btn and btn.has_attr('disabled'):
                sin_stock = True
            resultados.append({
                'nombre': nombre,
                'precio': precio,
                'url': href,
                'imagen': imagen,
                'stock': 'Agotado' if sin_stock else 'En stock',
                'en_stock': not sin_stock,
                'tienda': 'CloseUpMagicShop'
            })
        return resultados
    except Exception as e:
        return f"Error CloseUpMagicShop: {e}"


def buscar_productos_closeupmagicshop(query):
    """Busca en CloseUpMagicShop por título y, solo para libros, por autor."""
    import os, time

    cache_file = os.path.join(os.path.dirname(__file__), 'closeupmagicshop_products_cache.json')
    catalogo = None
    if (os.path.exists(cache_file)
            and time.time() - os.path.getmtime(cache_file) < 86400):
        try:
            with open(cache_file, 'r', encoding='utf-8') as f:
                catalogo = json.load(f)
        except (OSError, json.JSONDecodeError):
            catalogo = None
    if catalogo is None:
        catalogo = _construir_cache_closeupmagicshop(cache_file)
    catalogo = _enriquecer_autores_catalogo(catalogo, cache_file)

    if not query:
        return _buscar_en_sitio_closeupmagicshop(query)

    resultados_sitio = _buscar_en_sitio_closeupmagicshop(query)
    if isinstance(resultados_sitio, str):
        # Si falla el sitio, usamos solo el caché de libros.
        resultados_sitio = []

    termino = _normalizar(query)

    def coincide(item):
        titulo = item.get('titulo_completo') or item.get('nombre', '')
        autor = item.get('autores', '')
        return _coincide_producto(termino, titulo, autor, item.get('es_libro'))

    por_url = {p['url']: p for p in catalogo}
    vistos = set()
    resultados = []
    for p in resultados_sitio:
        if p['url'] in vistos:
            continue
        meta = por_url.get(p['url'])
        if meta:
            p['titulo_completo'] = meta.get('titulo_completo', meta['nombre'])
            p['autores'] = meta.get('autores', '')
            p['es_libro'] = True
        if coincide(p):
            resultados.append(p)
            vistos.add(p['url'])

    for p in catalogo:
        if p['url'] in vistos:
            continue
        item = dict(p, titulo_completo=p.get('titulo_completo', p['nombre']))
        if coincide(item):
            resultados.append(item)
            vistos.add(p['url'])

    return resultados


def buscar_productos_magicaplanet(query):
    """Busca en MagicaPlanet por título y, solo para libros, por autor."""
    from concurrent.futures import ThreadPoolExecutor

    query_encoded = urllib.parse.quote(query)
    url = f"https://www.magicaplanet.com/esp/800magicatalog.php?rec={query_encoded}&recdet=1&ouet=et"
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    base = 'https://www.magicaplanet.com/esp/'

    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout_tienda('MagicaPlanet')) as response:
            html_text = response.read().decode('utf-8', errors='ignore')
    except Exception as e:
        return f"Error MagicaPlanet: {e}"

    soup = BeautifulSoup(html_text, 'html.parser')
    resultados = []
    vistos = set()
    vistos_ids = set()
    q = (query or '').lower().strip()
    termino = _normalizar(query)

    # Cada affResultRec puede contener varios RecAffDetail (un producto cada uno)
    items = []
    for bloque in soup.find_all('div', class_='affResultRec'):
        details = bloque.find_all('div', class_='RecAffDetail', recursive=False)
        if details:
            items.extend(details)
        else:
            items.append(bloque)
    if not items:
        items = soup.find_all('div', class_='RecAffDetail')

    for item in items:
        cont = item if 'RecAffDetail' in (item.get('class') or []) else item.find('div', class_='RecAffDetail')
        h4 = (cont or item).find('h4', class_='titreRecdetail')
        a = h4.find('a', href=True) if h4 else None
        if not a:
            a = (cont or item).find('a', href=re.compile(r'detalle_vuelta_magia_'))
        if not a:
            continue

        nombre = a.get_text(' ', strip=True)
        href = a.get('href', '').strip()
        url_prod = urllib.parse.urljoin(base, href)
        if not nombre or url_prod in vistos:
            continue
        # MagicaPlanet lista el mismo artículo con varias rutas de categoría
        # (p. ej. ..._11339_3_119_... y ..._11339_8_46_...). El ID es el mismo.
        m_id = re.search(r'detalle_vuelta_magia_(\d+)_', href)
        if m_id:
            id_prod = m_id.group(1)
            if id_prod in vistos_ids:
                continue
            vistos_ids.add(id_prod)
        vistos.add(url_prod)

        scope = cont or item
        # Imagen
        imagen = ''
        img = scope.find(['img', 'image'], src=True)
        if img:
            src = img.get('src', '')
            if src and 'stock-' not in src and 'legende' not in (img.get('class') or []):
                imagen = urllib.parse.urljoin(base, src)

        # Precio
        precio = 'Sin precio'
        prix = scope.find('div', class_='prixaf')
        if prix:
            txt = prix.get_text(' ', strip=True)
            txt = re.sub(r'\s+', ' ', txt).strip()
            if txt:
                precio = txt
        if precio == 'Sin precio':
            m = re.search(r'(\d+[\.,]?\d*)\s*€', scope.get_text(' ', strip=True))
            if m:
                precio = m.group(0).strip()

        # Stock
        etstk = scope.find('img', class_='etstk')
        estado_stock = 'Desconocido'
        en_stock = False
        if etstk:
            src_stock = (etstk.get('src') or '').lower()
            titulo_stock = (etstk.get('title') or '').lower()
            if 'stock-dispo' in src_stock and 'btdispo' not in src_stock and 'rupture' not in src_stock:
                estado_stock = 'En stock'
                en_stock = True
            elif 'btdispo' in src_stock or 'reaprovision' in titulo_stock:
                estado_stock = 'En reaprovisionamiento'
                en_stock = False
            elif 'rupture' in src_stock or 'agotado' in titulo_stock:
                estado_stock = 'Agotado'
                en_stock = False

        # Descripción corta para filtrar ruido del buscador
        desc = ''
        p = scope.find('p')
        if p:
            desc = p.get_text(' ', strip=True)

        es_libro = _es_libro_magicaplanet(url_prod, nombre)
        resultados.append({
            'nombre': nombre,
            'precio': precio,
            'url': url_prod,
            'imagen': imagen,
            'stock': estado_stock,
            'en_stock': en_stock,
            'tienda': 'MagicaPlanet',
            'es_libro': es_libro,
            'descripcion_corta': desc,
        })

    # Filtrado: título/desc siempre; autor solo para libros.
    # Coincidencia por palabra completa para evitar falsos positivos
    # (p. ej. "gea" dentro de "Géantes").
    def coincide_basico(p):
        texto = p.get('nombre', '') + ' ' + p.get('descripcion_corta', '')
        return _coincide_termino(texto, termino)

    candidatos = [p for p in resultados if coincide_basico(p)]
    resto = [p for p in resultados if not coincide_basico(p) and p.get('es_libro')]

    # Para libros que no coinciden por nombre/desc, intentar por autor via ficha (h1)
    def enriquecer(p):
        try:
            req = urllib.request.Request(p['url'], headers=headers)
            with urllib.request.urlopen(req, timeout=timeout_tienda('MagicaPlanet')) as r:
                d = BeautifulSoup(r.read().decode('utf-8', errors='ignore'), 'html.parser')
            h1 = d.find('h1')
            h1txt = h1.get_text(' ', strip=True) if h1 else ''
            meta = d.find('meta', attrs={'name': 'description'})
            meta_desc = meta.get('content', '') if meta else ''
            autor = _extraer_autor_magicaplanet(p['nombre'], h1txt, meta_desc or p.get('descripcion_corta', ''))
            if autor:
                p['autores'] = autor
            if h1txt:
                p['titulo_completo'] = h1txt
        except Exception:
            pass
        return p

    # Enriquecer candidatos libro (para mostrar autor) y resto libro (para match por autor)
    a_enriquecer = [p for p in candidatos if p.get('es_libro')] + resto
    if a_enriquecer:
        with ThreadPoolExecutor(max_workers=6) as ex:
            list(ex.map(enriquecer, a_enriquecer))

    # Filtrado final
    finales = []
    vistos_final = set()
    for p in candidatos + resto:
        if p['url'] in vistos_final:
            continue
        titulo = p.get('titulo_completo') or p.get('nombre', '')
        autor = p.get('autores', '')
        texto_base = p.get('nombre', '') + ' ' + p.get('descripcion_corta', '')
        ok = (coincide_basico(p)
              or (p.get('es_libro') and _coincide_termino(autor, termino))
              or (p.get('es_libro') and _coincide_termino(titulo, termino)))
        if ok:
            # limpiar campo auxiliar
            p.pop('descripcion_corta', None)
            finales.append(p)
            vistos_final.add(p['url'])

    # Si no hubo match por nada (ej. query vacía), devolver candidatos básicos
    if not finales and not q:
        for p in resultados:
            p.pop('descripcion_corta', None)
        return resultados

    return finales


def buscar_productos(query, tiendas=None, on_progress=None):
    '''Busca productos. Si `tiendas` se indica, solo consulta esas tiendas.'''
    tiendas_set = set(tiendas) if tiendas else None
    activos = [(nombre, fn) for nombre, fn in BUSCADORES_TIENDAS
               if tiendas_set is None or nombre in tiendas_set]

    reiniciar_estado_busqueda()
    final = []
    # Paralelo para reducir tiempo total (especialmente con TiendaMagia/Playwright).
    from concurrent.futures import ThreadPoolExecutor, as_completed
    max_workers = min(8, max(1, len(activos)))
    completadas = 0
    total = len(activos)
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futuros = {ex.submit(buscar_en_tienda, nombre, query): nombre
                   for nombre, _ in activos}
        for fut in as_completed(futuros):
            nombre = futuros[fut]
            try:
                res = fut.result()
            except Exception as e:
                res = f"Error: {e}"
            if isinstance(res, list):
                final.extend(res)
            else:
                logger.error('Búsqueda fallida: %s', res)
            completadas += 1
            if on_progress:
                try:
                    on_progress(completadas, total, nombre, res)
                except Exception:
                    pass

    # Filtrar localmente por nombre (los sitios no filtran realmente).
    # Las tiendas con bǧsqueda propia excluyen: ya filtran por nombre y,
    # solo para libros, por autor. El resto de tiendas no se modifica.
    if query:
        tiendas_propias = ('Caballo del Malo', 'Libros de Magia', 'La Casa Mágica',
                           'As de Magia', 'La Magia del Sur', 'Magos Artesanos',
                           'Magia Estudio', 'Gimmick & Co.', 'MagicaPlanet', 'CloseUpMagicShop',
                           'TiendaMagia', 'Magilandia', 'Wonderland Magic', 'Tienda Magia Tamariz',
                           'Ventamagia', 'MagiaCadabra', 'Selecciones Mágicas', '3 de Trébol',
                           'Tienda Trucos Magia', 'Magicus', 'Alakazam',
                           'International Magic', 'Vanishing Inc.')
        final = [p for p in final
                 if p.get('tienda') in tiendas_propias or query.lower() in p.get('nombre','').lower()]

    # Deduplicar por URL (evita repetidos dentro de la misma tienda/búsqueda)
    vistos = set()
    dedup = []
    for p in final:
        url = (p.get('url') or '').strip()
        if url and url in vistos:
            continue
        if url:
            vistos.add(url)
        dedup.append(p)
    final = dedup

    # Ordenar por nombre (opcional)
    final.sort(key=lambda x: x.get('nombre', ''))
    return final


_TM_PW_LOCK = threading.RLock()
_TM_PW_WORKER = None


class _TMPlaywrightWorker:
    """Hilo dedicado que mantiene Chromium y el contexto reutilizables."""

    def __init__(self, name='tm-playwright', headless=True, args=None,
                 locale='es-ES',
                 user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
                 stealth=False):
        import concurrent.futures
        import queue as _queue
        import threading as _threading

        self.headless = headless
        self.args = args or []
        self.locale = locale
        self.user_agent = user_agent
        self.stealth = stealth
        self._jobs = _queue.Queue()
        self._browser = None
        self._context = None
        self._retired = False
        self._init_error = None
        self._ready = _threading.Event()
        self._thread = _threading.Thread(target=self._loop, name=name, daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout=60):
            self.retire()
            raise RuntimeError('Playwright tardó demasiado en iniciar')
        if self._init_error:
            raise self._init_error

    def _ensure_browser(self, p):
        if getattr(self, '_browser', None) is None or not self._browser.is_connected():
            self._context = None
            launch_args = list(self.args)
            if self.headless:
                # El binario completo de Chromium ya está instalado por
                # `playwright install chromium`; el headless_shell a veces no.
                for a in ('--no-sandbox', '--disable-dev-shm-usage'):
                    if a not in launch_args:
                        launch_args.append(a)
            self._browser = p.chromium.launch(
                headless=self.headless,
                args=launch_args,
                channel='chromium' if self.headless else None,
            )
            self._context = self._browser.new_context(
                locale=self.locale,
                viewport={'width': 1366, 'height': 768},
                user_agent=self.user_agent,
            )
            if self.stealth:
                self._context.add_init_script(
                    "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
                )

    def _close_browser(self):
        for attr in ('_context', '_browser'):
            obj = getattr(self, attr, None)
            if obj is not None:
                try:
                    obj.close()
                except Exception:
                    pass
                setattr(self, attr, None)

    def _fetch_one(self, p, url, wait_ms, timeout):
        self._ensure_browser(p)
        page = self._context.new_page()
        try:
            page.goto(url, wait_until='domcontentloaded', timeout=timeout)
            if wait_ms:
                page.wait_for_timeout(wait_ms)
            # Si Cloudflare muestra el reto JS, esperar a que se resuelva
            if self.stealth:
                for _ in range(6):
                    try:
                        titulo = page.title()
                    except Exception:
                        break
                    low_t = titulo.lower()
                    if not any(s in low_t for s in ('just a moment', 'un momento',
                                                    'something went wrong', 'algo sali')):
                        break
                    page.wait_for_timeout(1000)
            return page.content()
        finally:
            try:
                page.close()
            except Exception:
                pass

    def _loop(self):
        from playwright.sync_api import sync_playwright
        try:
            with sync_playwright() as p:
                self._ensure_browser(p)
                self._ready.set()
                while not self._retired:
                    job = self._jobs.get()
                    if job is None:  # señal de cierre
                        break
                    _, url, wait_ms, timeout, fut = job
                    if fut.cancelled():
                        continue
                    try:
                        fut.set_result(self._fetch_one(p, url, wait_ms, timeout))
                    except Exception:
                        # Reinicia navegador/contexto y reintenta una vez
                        try:
                            self._close_browser()
                            fut.set_result(self._fetch_one(p, url, wait_ms, timeout))
                        except Exception as e2:
                            fut.set_exception(e2)
        except Exception as e:
            self._init_error = e
            self._retired = True
            self._ready.set()
        finally:
            self._close_browser()
            while True:
                try:
                    job = self._jobs.get_nowait()
                except Exception:
                    break
                if job is not None and not job[4].done():
                    job[4].set_exception(self._init_error or RuntimeError('TiendaMagia: navegador cerrado'))

    def fetch(self, url, wait_ms, timeout):
        import concurrent.futures
        fut = concurrent.futures.Future()
        self._jobs.put((self, url, wait_ms, timeout, fut))
        return fut.result(timeout=timeout / 1000 + 30)

    def retire(self):
        self._retired = True
        try:
            self._jobs.put(None)
        except Exception:
            pass


_PW_INSTALL_INTENTADO = False
_PW_STARTUP_LANZADO = False
_PW_INSTALL_THREAD = None


def _precalentar_chromium():
    """Deja Chromium abierto en segundo plano para que la primera búsqueda no espere."""
    try:
        _tm_get_pw_worker()
    except Exception:
        pass


def iniciar_instalacion_chromium():
    """Lanza en segundo plano la instalación y el arranque de Chromium si falta."""
    global _PW_STARTUP_LANZADO
    if _PW_STARTUP_LANZADO:
        return
    _PW_STARTUP_LANZADO = True
    import threading
    global _PW_INSTALL_THREAD

    def _tarea():
        _auto_instalar_chromium()
        _precalentar_chromium()

    _PW_INSTALL_THREAD = threading.Thread(target=_tarea, name='pw-install', daemon=True)
    _PW_INSTALL_THREAD.start()


def _chromium_disponible():
    """Comprueba si el binario de Chromium ya está instalado y completo."""
    import glob
    cache = os.path.expanduser('~/.cache/ms-playwright')
    for patron in ('chromium-*/chrome-linux64/chrome',
                   'chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell'):
        for ruta in glob.glob(os.path.join(cache, patron)):
            if os.path.isfile(ruta) and os.access(ruta, os.X_OK):
                return True
    return False


def _auto_instalar_chromium():
    """Instala Chromium de Playwright solo si no está ya disponible."""
    global _PW_INSTALL_INTENTADO
    if _PW_INSTALL_INTENTADO:
        return False
    _PW_INSTALL_INTENTADO = True
    if _chromium_disponible():
        return True
    import subprocess
    import sys
    log_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '_pw_install.log')
    cmds = [
        [sys.executable, '-m', 'playwright', 'install', 'chromium'],
        [sys.executable, '-m', 'playwright', 'install', '--with-deps', 'chromium'],
    ]
    with open(log_path, 'w', encoding='utf-8') as log:
        for cmd in cmds:
            try:
                r = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, timeout=540)
                if r.returncode == 0:
                    return True
            except Exception as e:
                log.write(f'\nError: {e}\n')
    return False


def _tm_get_pw_worker():
    global _TM_PW_WORKER
    _esperar_instalacion_chromium()
    with _TM_PW_LOCK:
        worker = _TM_PW_WORKER
        if worker is None or worker._retired or not worker._thread.is_alive():
            try:
                worker = _TMPlaywrightWorker()
            except Exception as e:
                low = str(e).lower()
                if ("executable doesn't exist" in low or 'playwright install' in low) and _auto_instalar_chromium():
                    worker = _TMPlaywrightWorker()
                else:
                    raise
            _TM_PW_WORKER = worker
        return worker


_CF_PW_LOCK = threading.RLock()
_CF_PW_WORKER = None


def _esperar_instalacion_chromium():
    """Espera unos segundos a la instalación de Chromium; si sigue, falla rápido con aviso claro."""
    hilo = _PW_INSTALL_THREAD
    if hilo is not None and hilo.is_alive():
        hilo.join(timeout=4)
        if hilo.is_alive():
            raise RuntimeError('Chromium se está instalando en el servidor. Prueba de nuevo en un minuto.')


def _cf_get_pw_worker():
    global _CF_PW_WORKER
    _esperar_instalacion_chromium()
    with _CF_PW_LOCK:
        worker = _CF_PW_WORKER
        if worker is None or worker._retired or not worker._thread.is_alive():
            worker = _TMPlaywrightWorker(
                name='cf-playwright',
                headless=True,
                args=['--disable-blink-features=AutomationControlled'],
                stealth=True,
            )
            _CF_PW_WORKER = worker
        return worker


def _tm_pw_shutdown():
    global _TM_PW_WORKER, _CF_PW_WORKER
    cf = _CF_PW_WORKER
    _CF_PW_WORKER = None
    if cf is not None:
        cf.retire()
        cf._thread.join(timeout=5)
    with _TM_PW_LOCK:
        worker = _TM_PW_WORKER
        _TM_PW_WORKER = None
    if worker is not None:
        worker.retire()
        worker._thread.join(timeout=5)


atexit.register(_tm_pw_shutdown)


def _tm_pw_fetch_html(url, wait_ms=2500, timeout=None, cloudflare=False):
    """Obtiene HTML con Playwright reutilizando navegador/contexto (Cloudflare)."""
    if timeout is None:
        timeout = int(timeout_tienda('TiendaMagia') * 1000)
    get_worker = _cf_get_pw_worker if cloudflare else _tm_get_pw_worker
    lock = _CF_PW_LOCK if cloudflare else _TM_PW_LOCK
    worker = get_worker()
    try:
        return worker.fetch(url, wait_ms, timeout)
    except Exception:
        with lock:
            if cloudflare:
                global _CF_PW_WORKER
                if _CF_PW_WORKER is worker:
                    worker.retire()
                    _CF_PW_WORKER = None
            else:
                global _TM_PW_WORKER
                if _TM_PW_WORKER is worker:
                    worker.retire()
                    _TM_PW_WORKER = None
        raise


# --- Worker Playwright para Vanishing Inc. (Cloudflare exige navegador real) --
_VI_PW_LOCK = threading.RLock()
_VI_PW_WORKER = None


def _vi_get_pw_worker():
    global _VI_PW_WORKER
    _esperar_instalacion_chromium()
    with _VI_PW_LOCK:
        worker = _VI_PW_WORKER
        if worker is None or worker._retired or not worker._thread.is_alive():
            # En Linux sin X server (Render) Chromium debe abrirse en headless;
            # en Windows se mantiene visible fuera de pantalla para burlar Cloudflare.
            import sys
            headless = (not sys.platform.startswith('win')) and not os.environ.get('DISPLAY')
            worker = _TMPlaywrightWorker(
                name='vi-playwright',
                headless=headless,
                args=['--disable-blink-features=AutomationControlled',
                      '--window-position=-32000,-32000',
                      '--window-size=1366,768'],
                locale='en-GB',
                user_agent=('Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                            'AppleWebKit/537.36 (KHTML, like Gecko) '
                            'Chrome/126.0.0.0 Safari/537.36'),
                stealth=True,
            )
            _VI_PW_WORKER = worker
        return worker


def _vi_pw_shutdown():
    global _VI_PW_WORKER
    with _VI_PW_LOCK:
        worker = _VI_PW_WORKER
        _VI_PW_WORKER = None
    if worker is not None:
        worker.retire()
        worker._thread.join(timeout=5)


atexit.register(_vi_pw_shutdown)


def _vi_pw_fetch_html(url, wait_ms=2500, timeout=None):
    """Obtiene HTML de Vanishing Inc. con Chromium visible fuera de pantalla."""
    if timeout is None:
        timeout = int(timeout_tienda('Vanishing Inc.') * 1000)
    worker = _vi_get_pw_worker()
    try:
        return worker.fetch(url, wait_ms, timeout)
    except Exception:
        with _VI_PW_LOCK:
            global _VI_PW_WORKER
            if _VI_PW_WORKER is worker:
                worker.retire()
                _VI_PW_WORKER = None
        raise


def _es_libro_tiendamagia(url, nombre=''):
    u = (url or '').lower()
    n = (nombre or '').lower()
    return '/libro' in u or 'libro' in n


_HEADERS_NAVEGADOR = {
    'User-Agent': ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                   'AppleWebKit/537.36 (KHTML, like Gecko) '
                   'Chrome/126.0.0.0 Safari/537.36'),
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
    'Accept-Language': 'es-ES,es;q=0.9,en;q=0.8',
    'Accept-Encoding': 'identity',
    'Upgrade-Insecure-Requests': '1',
    'Sec-Fetch-Dest': 'document',
    'Sec-Fetch-Mode': 'navigate',
    'Sec-Fetch-Site': 'none',
    'Sec-Fetch-User': '?1',
}


_TM_STOCK_CACHE = {}


def _tm_fetch_html(url, timeout=10):
    """Obtiene HTML de una ficha de TiendaMagia sin depender de Chromium."""
    # 1) Huella TLS de navegador (evita bloqueos tipo Cloudflare sin Playwright)
    html = _curl_cffi_get(url, timeout=timeout)
    if html:
        return html
    # 2) Petición directa estándar
    try:
        req = urllib.request.Request(url, headers=_HEADERS_NAVEGADOR)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            html = resp.read().decode('utf-8', errors='ignore')
        if 'just a moment' in html[:4000].lower() or 'cf-browser-verification' in html[:4000].lower():
            return ''
        return html
    except Exception:
        return '' 


def _tm_stock_desde_html(html):
    """Devuelve (stock, en_stock) a partir de la ficha de TiendaMagia."""
    if not html:
        return ('Consultar', None)
    soup = BeautifulSoup(html, 'html.parser')
    for sel in ('.product-quantities', '.product-availability', '#product-details .product-quantities'):
        el = soup.select_one(sel)
        if not el:
            continue
        txt = el.get_text(' ', strip=True)
        low = txt.lower()
        if any(k in low for k in ('agotado', 'sin stock', 'out of stock', 'no disponible')):
            return ('Agotado', False)
        m = re.search(r'(\d+)\s*art', low)
        if 'disponible' in low:
            return (f'En stock ({m.group(1)})' if m else 'En stock', True)
        if txt:
            return (txt, True)
    btn = soup.select_one('.add-to-cart')
    if btn is not None:
        if btn.has_attr('disabled'):
            return ('Agotado', False)
        return ('En stock', True)
    return ('Consultar', None)


def _tm_completar_stock(items):
    """Comprueba el stock real en la ficha de producto, en paralelo."""
    pendientes = [p for p in items if p.get('url') and p['url'] not in _TM_STOCK_CACHE][:25]
    if pendientes:
        from concurrent.futures import ThreadPoolExecutor

        def _cargar(p):
            u = p['url']
            try:
                html = _tm_fetch_html(u, timeout=8)
                stock, en_stock = _tm_stock_desde_html(html)
            except Exception:
                stock, en_stock = ('Consultar', None)
            _TM_STOCK_CACHE[u] = (stock, en_stock)
            return (p, stock, en_stock)

        with ThreadPoolExecutor(max_workers=6) as ex:
            for p, stock, en_stock in ex.map(_cargar, pendientes):
                p['stock'] = stock
                if en_stock is not None:
                    p['en_stock'] = en_stock
    for p in items:
        if p.get('url') in _TM_STOCK_CACHE:
            stock, en_stock = _TM_STOCK_CACHE[p['url']]
            p['stock'] = stock
            if en_stock is not None:
                p['en_stock'] = en_stock
    return items


def _buscar_en_sitio_tiendamagia(query):
    """Busca en TiendaMagia (PrestaShop + ambjolisearch) sin depender de Chromium."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://tiendamagia.com/es/module/ambjolisearch/jolisearch?s={query_encoded}"
    html = _curl_cffi_get(url, timeout=12)
    last_err = None
    if html is None:
        try:
            req = urllib.request.Request(url, headers=_HEADERS_NAVEGADOR)
            with urllib.request.urlopen(req, timeout=12) as resp:
                html = resp.read().decode('utf-8', errors='ignore')
            if 'just a moment' in html[:4000].lower() or 'cf-browser-verification' in html[:4000].lower():
                html = None
                last_err = 'Desafío de Cloudflare'
        except urllib.error.HTTPError as e:
            last_err = f'HTTP {e.code}'
            if e.code not in (403, 429, 503):
                return f"Error TiendaMagia: {last_err}"
        except Exception as e:
            last_err = e
    if html is None:
        return f"Error TiendaMagia: {last_err or 'no se pudo obtener la página'}"

    soup = BeautifulSoup(html, 'html.parser')
    items = soup.select('article.product-miniature, .js-product-miniature')
    resultados = []
    vistos = set()

    for item in items:
        a = item.select_one('.product-title a, h2.product-title a, h3.product-title a, h5.product-title a, h2 a, h3 a, h5 a')
        if not a:
            # fallback: primer enlace con texto
            for cand in item.select('a[href]'):
                txt = cand.get_text(' ', strip=True)
                if txt and len(txt) > 2:
                    a = cand
                    break
        if not a:
            continue
        nombre = a.get_text(' ', strip=True)
        href = a.get('href', '')
        if not nombre or not href or href in vistos:
            continue
        vistos.add(href)

        img_tag = item.select_one('img')
        imagen = ''
        if img_tag:
            imagen = (img_tag.get('data-src') or img_tag.get('src')
                      or img_tag.get('data-full-size-image-url') or '')
            if imagen.startswith('//'):
                imagen = 'https:' + imagen

        price_tag = item.select_one('.product-price-and-shipping .price, .product-price, .price')
        precio = price_tag.get_text(strip=True) if price_tag else 'Consultar'

        # Stock no siempre visible en listado; por defecto Consultar.
        stock = 'Consultar'
        avail = item.select_one('.product-availability')
        if avail:
            txt = avail.get_text(' ', strip=True)
            if txt:
                stock = txt

        es_libro = _es_libro_tiendamagia(href, nombre)
        autor = _extraer_autor_libro(nombre) if es_libro else ''

        resultados.append({
            'nombre': nombre,
            'titulo_completo': nombre,
            'precio': precio,
            'url': href,
            'imagen': imagen,
            'stock': stock,
            'tienda': 'TiendaMagia',
            'es_libro': es_libro,
            'autores': autor,
        })

    return resultados


def buscar_productos_tiendamagia(query):
    """Busca en TiendaMagia por título y, solo para libros, por autor."""
    resultados_sitio = _buscar_en_sitio_tiendamagia(query)
    if isinstance(resultados_sitio, str):
        return resultados_sitio

    termino = _normalizar(query)

    def coincide(item):
        titulo = item.get('titulo_completo') or item.get('nombre', '')
        autor = item.get('autores', '')
        return _coincide_producto(termino, titulo, autor, item.get('es_libro'))

    # La búsqueda del sitio ya devuelve resultados relevantes; para libros
    # aceptamos además match por autor extraído del título.
    finales = [p for p in resultados_sitio if coincide(p)] if termino else list(resultados_sitio)
    if finales:
        _tm_completar_stock(finales)
    return finales


_MAGILANDIA_CATALOGO = None
_MAGILANDIA_MTIME = 0
_MAGILANDIA_SYNC_TS = 0
_MAGILANDIA_UPDATED_AT = ''
_MAGILANDIA_RAW_URL = ('https://raw.githubusercontent.com/santiagohoyas-lab/magicsearch/'
                       'catalogo/magilandia_products_cache.json')


def _ruta_catalogo_magilandia():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        'magilandia_products_cache.json')


def _cargar_catalogo_magilandia():
    """Carga el catálogo local de Magilandia (generado desde su sitemap)."""
    global _MAGILANDIA_CATALOGO, _MAGILANDIA_MTIME, _MAGILANDIA_UPDATED_AT
    ruta = _ruta_catalogo_magilandia()
    try:
        mtime = os.path.getmtime(ruta)
    except OSError:
        return None
    if _MAGILANDIA_CATALOGO is not None and mtime == _MAGILANDIA_MTIME:
        return _MAGILANDIA_CATALOGO
    try:
        with open(ruta, 'r', encoding='utf-8') as f:
            datos = json.load(f)
        if isinstance(datos, list):
            _MAGILANDIA_CATALOGO = datos
            _MAGILANDIA_UPDATED_AT = ''
        elif isinstance(datos, dict) and isinstance(datos.get('products'), list):
            _MAGILANDIA_CATALOGO = datos['products']
            _MAGILANDIA_UPDATED_AT = str(datos.get('updated_at') or '')
        else:
            _MAGILANDIA_CATALOGO = None
            _MAGILANDIA_UPDATED_AT = ''
        _MAGILANDIA_MTIME = mtime
    except Exception:
        _MAGILANDIA_CATALOGO = None
        _MAGILANDIA_UPDATED_AT = ''
    return _MAGILANDIA_CATALOGO


def info_catalogo_magilandia():
    cat = _cargar_catalogo_magilandia() or []
    return {'productos': len(cat), 'updated_at': _MAGILANDIA_UPDATED_AT}


def _sincronizar_catalogo_magilandia():
    """Toma el catálogo semanal publicado por GitHub Actions en la rama 'catalogo'."""
    global _MAGILANDIA_CATALOGO, _MAGILANDIA_MTIME, _MAGILANDIA_SYNC_TS
    import time as _t
    ahora = _t.time()
    if ahora - _MAGILANDIA_SYNC_TS < 6 * 3600:
        return
    _MAGILANDIA_SYNC_TS = ahora
    ruta = _ruta_catalogo_magilandia()
    try:
        # Si el catálogo se generó hace poco en local, no sobrescribirlo.
        if os.path.exists(ruta) and ahora - os.path.getmtime(ruta) < 7200:
            return
        req = urllib.request.Request(_MAGILANDIA_RAW_URL, headers={'Cache-Control': 'no-cache'})
        with urllib.request.urlopen(req, timeout=6) as resp:
            datos = resp.read()
        parsed = json.loads(datos.decode('utf-8'))
        productos = parsed if isinstance(parsed, list) else (parsed.get('products') if isinstance(parsed, dict) else None)
        if not isinstance(productos, list) or len(productos) < 1000:
            return
        actual = open(ruta, 'rb').read() if os.path.exists(ruta) else b''
        if datos.strip() == actual.strip():
            return
        tmp = ruta + '.tmp'
        with open(tmp, 'wb') as f:
            f.write(datos)
        os.replace(tmp, ruta)
        _MAGILANDIA_CATALOGO = None
        _MAGILANDIA_MTIME = 0
        _MAGILANDIA_UPDATED_AT = ''
    except Exception:
        pass


def _lanzar_sync_catalogo_magilandia():
    """Lanza la comprobación en segundo plano sin retrasar las búsquedas."""
    import threading
    threading.Thread(target=_sincronizar_catalogo_magilandia,
                     name='magilandia-catalog-sync', daemon=True).start()



def producto_magilandia_por_url(url):
    """Devuelve la ficha local de un producto de Magilandia por su URL."""
    cat = _cargar_catalogo_magilandia() or []
    objetivo = (url or '').strip().rstrip('/').lower()
    for p in cat:
        if (p.get('url') or '').strip().rstrip('/').lower() == objetivo:
            return p
    return None


def _es_libro_magilandia(url, nombre=''):
    u = (url or '').lower()
    n = (nombre or '').lower()
    return ('libro' in u or ' libro' in f' {n} ' or n.endswith(' libro'))


def _curl_cffi_get(url, timeout=10, impersonate='chrome', headers=None):
    """Petición HTTP con huella TLS de navegador (sin Chromium)."""
    try:
        from curl_cffi import requests as cffi_requests
    except ImportError:
        return None
    try:
        hdrs = {'Accept-Language': 'es-ES,es;q=0.9,en;q=0.8'}
        if headers:
            hdrs.update(headers)
        r = cffi_requests.get(url, impersonate=impersonate, timeout=timeout, headers=hdrs)
        if r.status_code not in (200, 404):
            raise urllib.error.HTTPError(url, r.status_code, 'Bloqueado por la tienda', {}, None)
        html = r.text
        if 'just a moment' in html[:4000].lower() or 'cf-browser-verification' in html[:4000].lower():
            raise RuntimeError('Desafío de Cloudflare')
        return html
    except Exception:
        return None


def _buscar_en_sitio_magilandia(query):
    """Busca en Magilandia (PrestaShop + iqitsearch), sin depender de Chromium."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://www.magilandia.es/module/iqitsearch/searchiqit?s={query_encoded}"
    html = None
    last_err = None
    # 1) Huella TLS de navegador: evita el 403 de Cloudflare al IP del servidor
    #    y no necesita descargar ni lanzar Chromium (~2 min en cada deploy).
    html = _curl_cffi_get(url, timeout=10)
    # 2) Petición directa estándar
    if html is None:
        try:
            req = urllib.request.Request(url, headers=_HEADERS_NAVEGADOR)
            with urllib.request.urlopen(req, timeout=10) as resp:
                html = resp.read().decode('utf-8', errors='ignore')
            if 'just a moment' in html[:4000].lower() or 'cf-browser-verification' in html[:4000].lower():
                html = None
                last_err = 'Desafío de Cloudflare'
        except Exception as e:
            last_err = e
    # 3) Último recurso: navegador real
    if html is None:
        try:
            html = _tm_pw_fetch_html(url, wait_ms=400, timeout=9000, cloudflare=True)
            last_err = None
        except Exception as e2:
            last_err = e2
    if html is None:
        return f"Error Magilandia: {last_err}"
    soup = BeautifulSoup(html, 'html.parser')

    resultados = []
    vistos = set()
    for item in soup.select('article.product-miniature, .js-product-miniature'):
        a = item.select_one('.product-title a, h2.product-title a, h3.product-title a, h2 a, h3 a, h5 a')
        if not a:
            for cand in item.select('a[href]'):
                txt = cand.get_text(' ', strip=True)
                if txt and len(txt) > 2:
                    a = cand
                    break
        if not a:
            continue
        nombre = a.get_text(' ', strip=True)
        href = (a.get('href') or '').strip()
        if not nombre or not href or href in vistos:
            continue
        if href.startswith('/'):
            href = 'https://www.magilandia.es' + href
        vistos.add(href)

        img_tag = item.select_one('img')
        imagen = ''
        if img_tag:
            imagen = (img_tag.get('data-src') or img_tag.get('data-full-size-image-url')
                      or img_tag.get('src') or '')
            if imagen.startswith('//'):
                imagen = 'https:' + imagen

        price_tag = item.select_one('.product-price-and-shipping .price, .product-price, .price')
        precio = price_tag.get_text(' ', strip=True) if price_tag else 'Consultar'

        stock = 'Consultar'
        en_stock = False
        avail = item.select_one('.product-availability, .availability')
        if avail:
            txt = avail.get_text(' ', strip=True)
            if txt:
                stock = txt
                low = txt.lower()
                if any(x in low for x in ['disponible', 'en stock', 'últimas unidades', 'ultimas unidades', 'inmediata']):
                    en_stock = True
                elif any(x in low for x in ['agotado', 'sin stock', 'no disponible']):
                    en_stock = False

        es_libro = _es_libro_magilandia(href, nombre)
        autor = _extraer_autor_libro(nombre) if es_libro else ''

        resultados.append({
            'nombre': nombre,
            'titulo_completo': nombre,
            'precio': precio,
            'url': href,
            'imagen': imagen,
            'stock': stock,
            'en_stock': en_stock,
            'tienda': 'Magilandia',
            'es_libro': es_libro,
            'autores': autor,
        })
    return resultados


def buscar_productos_magilandia(query):
    """Busca en Magilandia por título y, solo para libros, por autor.

    Usa el catálogo local cuando está disponible: evita depender de Chromium
    ni de la IP de Render (bloqueada por Cloudflare) y responde al instante.
    """
    from concurrent.futures import ThreadPoolExecutor

    termino = _normalizar(query)
    catalogo = _cargar_catalogo_magilandia()
    if catalogo:
        if not termino:
            return list(catalogo)
        return [p for p in catalogo
                if _coincide_producto(termino,
                                      p.get('titulo_completo') or p.get('nombre', ''),
                                      p.get('autores', ''),
                                      p.get('es_libro'))]

    resultados_sitio = _buscar_en_sitio_magilandia(query)
    if isinstance(resultados_sitio, str):
        return resultados_sitio

    termino = _normalizar(query)

    def coincide(item):
        titulo = item.get('titulo_completo') or item.get('nombre', '')
        autor = item.get('autores', '')
        return _coincide_producto(termino, titulo, autor, item.get('es_libro'))

    candidatos = [p for p in resultados_sitio if coincide(p)]
    resto = [p for p in resultados_sitio if p not in candidatos]

    # Para resultados sin match por título, comprobar ficha: solo libros por autor.
    def enriquecer(p):
        try:
            req = urllib.request.Request(p['url'], headers={
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
                'Accept-Language': 'es-ES,es;q=0.9,en;q=0.8',
            })
            with urllib.request.urlopen(req, timeout=timeout_tienda('Magilandia')) as resp:
                d = BeautifulSoup(resp.read().decode('utf-8', errors='ignore'), 'html.parser')
            breadcrumb = d.select_one('nav.breadcrumb, ol.breadcrumb')
            cats = ''
            if breadcrumb:
                cats = ' '.join(a.get_text(' ', strip=True) for a in breadcrumb.find_all('a'))
            h1 = d.find('h1')
            h1txt = h1.get_text(' ', strip=True) if h1 else ''
            desc = d.select_one('#description, .product-description')
            desctxt = desc.get_text(' ', strip=True) if desc else ''
            es_libro = (_es_libro_magilandia(p.get('url', ''), h1txt or p.get('nombre', ''))
                        or 'libro' in _normalizar(cats))
            if es_libro:
                p['es_libro'] = True
                autor = _extraer_autor_libro(h1txt or p.get('nombre', ''), desctxt)
                if autor:
                    p['autores'] = autor
                if h1txt:
                    p['titulo_completo'] = h1txt
        except Exception:
            pass
        return p

    if resto and termino:
        with ThreadPoolExecutor(max_workers=4) as ex:
            resto = list(ex.map(enriquecer, resto))
        for p in resto:
            if coincide(p):
                candidatos.append(p)

    finales = candidatos if termino else list(resultados_sitio)
    return finales




def _es_libro_wonderland(url, nombre='', clases=''):
    texto = f"{url} {nombre} {clases}".lower()
    return 'libro' in texto


def _buscar_en_sitio_wonderland(query):
    """Busca en wonderlandmagic.shop (WooCommerce)."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://wonderlandmagic.shop/?post_type=product&s={query_encoded}"
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Accept-Language': 'es-ES,es;q=0.9,en;q=0.8',
    }
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout_tienda('Wonderland Magic')) as resp:
            html = resp.read().decode('utf-8', errors='ignore')
    except Exception as e:
        return f"Error Wonderland Magic: {e}"

    soup = BeautifulSoup(html, 'html.parser')
    resultados = []
    vistos = set()

    for item in soup.select('li.product'):
        clases = ' '.join(item.get('class', []))
        a = item.select_one('a.woocommerce-LoopProduct-link[href]')
        if not a:
            a = item.select_one('a[href]')
        if not a:
            continue
        href = (a.get('href') or '').strip()
        if not href or href in vistos:
            continue
        vistos.add(href)

        nombre_el = item.select_one('h2.woocommerce-loop-product__title, .woocommerce-loop-product__title, h2, h3')
        nombre = nombre_el.get_text(' ', strip=True) if nombre_el else ''
        if not nombre:
            continue

        # Imagen (lazy via data-src)
        img_tag = item.select_one('img')
        imagen = ''
        if img_tag:
            imagen = (img_tag.get('data-src') or img_tag.get('data-lazy-src') or img_tag.get('src') or '')
            if imagen.startswith('data:image'):
                imagen = img_tag.get('data-src') or img_tag.get('data-lazy-src') or ''
            if imagen.startswith('//'):
                imagen = 'https:' + imagen

        # Precio (solo importe)
        precio = 'Consultar'
        price_tag = item.select_one('.price')
        if price_tag:
            ins = price_tag.select_one('ins .woocommerce-Price-amount bdi, ins .amount bdi, ins .amount')
            if ins:
                precio = ins.get_text(' ', strip=True)
            else:
                amounts = price_tag.select_one('.woocommerce-Price-amount bdi, .woocommerce-Price-amount, .amount bdi, .amount')
                precio = amounts.get_text(' ', strip=True) if amounts else price_tag.get_text(' ', strip=True)
                # limpiar texto extra tipo "IVA incluidos..."
                m = re.search(r'\d+[\.,]?\d*\s*€', precio)
                if m:
                    precio = m.group(0).strip()

        # Stock por clases WooCommerce
        estado_stock = 'Desconocido'
        en_stock = False
        clases_l = clases.lower()
        if 'instock' in clases_l:
            estado_stock = 'En stock'
            en_stock = True
        elif 'outofstock' in clases_l:
            estado_stock = 'Sin existencias'
            en_stock = False

        es_libro = _es_libro_wonderland(href, nombre, clases)
        autor = _extraer_autor_libro(nombre) if es_libro else ''

        resultados.append({
            'nombre': nombre,
            'titulo_completo': nombre,
            'precio': precio,
            'url': href,
            'imagen': imagen,
            'stock': estado_stock,
            'en_stock': en_stock,
            'tienda': 'Wonderland Magic',
            'es_libro': es_libro,
            'autores': autor,
        })

    return resultados


def buscar_productos_wonderland(query):
    """Busca en Wonderland Magic por título y, solo para libros, por autor."""
    resultados_sitio = _buscar_en_sitio_wonderland(query)
    if isinstance(resultados_sitio, str):
        return resultados_sitio

    termino = _normalizar(query)

    def coincide(item):
        titulo = item.get('titulo_completo') or item.get('nombre', '')
        autor = item.get('autores', '')
        return _coincide_producto(termino, titulo, autor, item.get('es_libro'))

    return [p for p in resultados_sitio if coincide(p)] if termino else list(resultados_sitio)


def _es_libro_tienda_magiatamariz(url, nombre='', clases=''):
    texto = f"{url} {nombre} {clases}".lower()
    return 'libro' in texto or 'librito' in texto or 'product_cat-libros' in texto


def _precio_wc_store_api(prices):
    """Convierte el objeto prices de WC Store API a texto tipo '15,00 €'."""
    if not isinstance(prices, dict):
        return 'Consultar'
    raw = str(prices.get('price') or prices.get('regular_price') or '').strip()
    if not raw:
        return 'Consultar'
    try:
        minor = int(prices.get('currency_minor_unit', 2) or 2)
        valor = int(re.sub(r'[^0-9-]', '', raw)) / (10 ** minor)
        return f"{valor:.2f}".replace('.', ',') + ' €'
    except Exception:
        # fallback: si ya viene formateado
        m = re.search(r'\d+[\.,]?\d*\s*€', raw)
        return m.group(0).strip() if m else 'Consultar'


def _buscar_wc_store_api_tienda_magiatamariz(query):
    """Fallback de búsqueda vía WC Store API (el buscador HTML de la web a veces falla)."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://tiendamagiatamariz.com/wp-json/wc/store/v1/products?search={query_encoded}&per_page=100"
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Accept-Language': 'es-ES,es;q=0.9,en;q=0.8',
        'Accept': 'application/json',
    }
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout_tienda('Tienda Magia Tamariz')) as resp:
            data = json.loads(resp.read().decode('utf-8', errors='ignore'))
    except Exception:
        return []

    if not isinstance(data, list):
        return []

    resultados = []
    for item in data:
        if not isinstance(item, dict):
            continue
        nombre = (item.get('name') or '').strip()
        href = (item.get('permalink') or '').strip()
        if not nombre or not href:
            continue

        imagen = ''
        images = item.get('images') or []
        if images and isinstance(images[0], dict):
            imagen = (images[0].get('src') or '').strip()
        if imagen.startswith('//'):
            imagen = 'https:' + imagen

        precio = _precio_wc_store_api(item.get('prices') or {})
        is_in_stock = item.get('is_in_stock')
        if is_in_stock is True:
            estado_stock, en_stock = 'En stock', True
        elif is_in_stock is False:
            estado_stock, en_stock = 'Agotado', False
        else:
            estado_stock, en_stock = 'Desconocido', False

        cats = item.get('categories') or []
        cats_txt = ' '.join((c.get('name') or '') + ' ' + (c.get('slug') or '') for c in cats if isinstance(c, dict))
        es_libro = _es_libro_tienda_magiatamariz(href, nombre, cats_txt) or ('libro' in cats_txt.lower())
        autor = _extraer_autor_libro(nombre) if es_libro else ''

        resultados.append({
            'nombre': nombre,
            'titulo_completo': nombre,
            'precio': precio,
            'url': href,
            'imagen': imagen,
            'stock': estado_stock,
            'en_stock': en_stock,
            'tienda': 'Tienda Magia Tamariz',
            'es_libro': es_libro,
            'autores': autor,
        })
    return resultados


def _buscar_en_sitio_tienda_magiatamariz(query):
    """Busca en tiendamagiatamariz.com (WooCommerce)."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://tiendamagiatamariz.com/?s={query_encoded}&post_type=product"
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Accept-Language': 'es-ES,es;q=0.9,en;q=0.8',
    }
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout_tienda('Tienda Magia Tamariz')) as resp:
            html = resp.read().decode('utf-8', errors='ignore')
    except Exception as e:
        # Fallback: la API WC Store suele funcionar aunque falle el HTML
        api_res = _buscar_wc_store_api_tienda_magiatamariz(query)
        if api_res:
            return api_res
        return f"Error Tienda Magia Tamariz: {e}"

    soup = BeautifulSoup(html, 'html.parser')
    resultados = []
    vistos = set()

    for item in soup.select('li.product'):
        clases = ' '.join(item.get('class', []))
        a = item.select_one('a.woocommerce-LoopProduct-link[href]')
        if not a:
            a = item.select_one('a[href]')
        if not a:
            continue
        href = (a.get('href') or '').strip()
        if not href or href in vistos:
            continue
        vistos.add(href)

        nombre_el = item.select_one('h2.woocommerce-loop-product__title, .woocommerce-loop-product__title, h2, h3')
        nombre = nombre_el.get_text(' ', strip=True) if nombre_el else ''
        if not nombre:
            continue

        # Imagen
        img_tag = item.select_one('img')
        imagen = ''
        if img_tag:
            imagen = (img_tag.get('data-src') or img_tag.get('data-lazy-src') or img_tag.get('src') or '')
            if imagen.startswith('data:image'):
                imagen = img_tag.get('data-src') or img_tag.get('data-lazy-src') or ''
            if imagen.startswith('//'):
                imagen = 'https:' + imagen

        # Precio (limpiar "IVA Incluido..." y stock mezclado)
        precio = 'Consultar'
        price_tag = item.select_one('.price')
        if price_tag:
            ins = price_tag.select_one('ins .woocommerce-Price-amount bdi, ins .amount bdi, ins .amount')
            if ins:
                precio = ins.get_text(' ', strip=True)
            else:
                amounts = price_tag.select_one('.woocommerce-Price-amount bdi, .woocommerce-Price-amount, .amount bdi, .amount')
                precio = amounts.get_text(' ', strip=True) if amounts else price_tag.get_text(' ', strip=True)
            m = re.search(r'\d+[\.,]?\d*\s*€', precio)
            if m:
                precio = m.group(0).strip()

        # Stock
        estado_stock = 'Desconocido'
        en_stock = False
        clases_l = clases.lower()
        if 'instock' in clases_l:
            estado_stock = 'En stock'
            en_stock = True
        elif 'outofstock' in clases_l:
            estado_stock = 'Agotado'
            en_stock = False

        es_libro = _es_libro_tienda_magiatamariz(href, nombre, clases)
        autor = _extraer_autor_libro(nombre) if es_libro else ''

        resultados.append({
            'nombre': nombre,
            'titulo_completo': nombre,
            'precio': precio,
            'url': href,
            'imagen': imagen,
            'stock': estado_stock,
            'en_stock': en_stock,
            'tienda': 'Tienda Magia Tamariz',
            'es_libro': es_libro,
            'autores': autor,
        })

    # Fallback/merge con WC Store API: el buscador HTML de esta web devuelve
    # resultados irrelevantes para algunas consultas (p. ej. autores como "Navares").
    api_resultados = _buscar_wc_store_api_tienda_magiatamariz(query)
    if api_resultados:
        existentes = {(p.get('url') or '').strip().rstrip('/').lower() for p in resultados}
        nombres_vistos = {
            (_normalizar(p.get('nombre', '')), str(p.get('precio') or '').strip().lower())
            for p in resultados
        }
        for p in api_resultados:
            key_url = (p.get('url') or '').strip().rstrip('/').lower()
            key_nombre = (_normalizar(p.get('nombre', '')), str(p.get('precio') or '').strip().lower())
            if key_url and key_url in existentes:
                continue
            if key_nombre in nombres_vistos:
                continue
            existentes.add(key_url)
            nombres_vistos.add(key_nombre)
            resultados.append(p)

    return resultados


def _variantes_espaciado_tienda_magiatamariz(query):
    """Genera variantes con/sin espacio para términos compuestos ('arcoiris' -> 'arco iris')."""
    q = (query or '').strip()
    if not q or ' ' in q:
        return []
    compact = re.sub(r'[^a-z0-9]', '', _normalizar(q))
    if len(compact) < 5:
        return []
    compuestos = [
        ('arco', 'iris'), ('arco', 'iris', 'magico'), ('magia', 'calle'),
        ('carta', 's', 'juan'), ('libro', 'descarga'), ('chop', 'cup'),
    ]
    variantes = []
    for partes in compuestos:
        texto = ' '.join(partes)
        if re.sub(r'[^a-z0-9]', '', texto) == compact:
            variantes.append(texto)
    return variantes


def buscar_productos_tienda_magiatamariz(query):
    """Busca en Tienda Magia Tamariz por título y, solo para libros, por autor."""
    resultados_sitio = _buscar_en_sitio_tienda_magiatamariz(query)
    if isinstance(resultados_sitio, str):
        return resultados_sitio

    termino = _normalizar(query)

    def coincide(item):
        titulo = item.get('titulo_completo') or item.get('nombre', '')
        autor = item.get('autores', '')
        return _coincide_producto(termino, titulo, autor, item.get('es_libro'))

    finales = [p for p in resultados_sitio if coincide(p)] if termino else list(resultados_sitio)
    if termino and not finales:
        for variante in _variantes_espaciado_tienda_magiatamariz(query):
            alt = _buscar_en_sitio_tienda_magiatamariz(variante)
            if isinstance(alt, list):
                alt_coincide = [p for p in alt if coincide(p)]
                if alt_coincide:
                    vistos = {(p.get('url') or '').strip().rstrip('/').lower() for p in finales}
                    for p in alt_coincide:
                        u = (p.get('url') or '').strip().rstrip('/').lower()
                        if u not in vistos:
                            vistos.add(u)
                            finales.append(p)
                    break
    return finales


def _es_libro_ventamagia(url, nombre='', clases=''):
    texto = f"{clases} {url}".lower()
    # Solo si la categoría indica libro/libros (no props tipo "libro mágico")
    return bool(re.search(r'product_cat-libros?\b', texto)) or '/libros/' in texto


def _buscar_en_sitio_ventamagia(query):
    """Busca en ventamagia.com (WooCommerce)."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://ventamagia.com/?s={query_encoded}&post_type=product"
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Accept-Language': 'es-ES,es;q=0.9,en;q=0.8',
    }
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout_tienda('Ventamagia')) as resp:
            html = resp.read().decode('utf-8', errors='ignore')
    except Exception as e:
        return f"Error Ventamagia: {e}"

    soup = BeautifulSoup(html, 'html.parser')
    resultados = []
    vistos = set()

    for item in soup.select('div.product, li.product'):
        clases = ' '.join(item.get('class', []))
        a = item.select_one('a.woocommerce-LoopProduct-link[href]')
        if not a:
            a = item.select_one('a[href]')
        if not a:
            continue
        href = (a.get('href') or '').strip()
        if not href or href in vistos:
            continue
        vistos.add(href)

        nombre_el = item.select_one('h2.woocommerce-loop-product__title, h3.woocommerce-loop-product__title, .woocommerce-loop-product__title, h2, h3')
        nombre = nombre_el.get_text(' ', strip=True) if nombre_el else ''
        if not nombre:
            continue

        # Imagen
        img_tag = item.select_one('img')
        imagen = ''
        if img_tag:
            imagen = (img_tag.get('data-src') or img_tag.get('data-lazy-src') or img_tag.get('src') or '')
            if imagen.startswith('data:image'):
                imagen = img_tag.get('data-src') or img_tag.get('data-lazy-src') or ''
            if imagen.startswith('//'):
                imagen = 'https:' + imagen

        # Precio
        precio = 'Consultar'
        price_tag = item.select_one('.price')
        if price_tag:
            ins = price_tag.select_one('ins .woocommerce-Price-amount bdi, ins .amount bdi, ins .amount')
            if ins:
                precio = ins.get_text(' ', strip=True)
            else:
                amounts = price_tag.select_one('.woocommerce-Price-amount bdi, .woocommerce-Price-amount, .amount bdi, .amount')
                precio = amounts.get_text(' ', strip=True) if amounts else price_tag.get_text(' ', strip=True)
            m = re.search(r'\d+[\.,]?\d*\s*€', precio)
            if m:
                precio = m.group(0).strip()

        # Stock
        estado_stock = 'Desconocido'
        en_stock = False
        clases_l = clases.lower()
        if 'instock' in clases_l:
            estado_stock = 'En stock'
            en_stock = True
        elif 'outofstock' in clases_l:
            estado_stock = 'Agotado'
            en_stock = False

        es_libro = _es_libro_ventamagia(href, nombre, clases)
        autor = _extraer_autor_libro(nombre) if es_libro else ''

        resultados.append({
            'nombre': nombre,
            'titulo_completo': nombre,
            'precio': precio,
            'url': href,
            'imagen': imagen,
            'stock': estado_stock,
            'en_stock': en_stock,
            'tienda': 'Ventamagia',
            'es_libro': es_libro,
            'autores': autor,
        })

    return resultados


def buscar_productos_ventamagia(query):
    """Busca en Ventamagia por título y, solo para libros, por autor."""
    resultados_sitio = _buscar_en_sitio_ventamagia(query)
    if isinstance(resultados_sitio, str):
        return resultados_sitio

    termino = _normalizar(query)

    def coincide(item):
        titulo = item.get('titulo_completo') or item.get('nombre', '')
        autor = item.get('autores', '')
        return _coincide_producto(termino, titulo, autor, item.get('es_libro'))

    return [p for p in resultados_sitio if coincide(p)] if termino else list(resultados_sitio)


def _es_libro_magiacadabra(url, nombre='', clases=''):
    texto = f"{url} {nombre} {clases}".lower()
    return bool(re.search(r'\blibros?\b', texto)) or 'product_type=libro' in texto


def _precio_magiacadabra(texto):
    """Normaliza precios tipo '€12,00 EUR' / '12,00€' a '12,00 €'."""
    if not texto:
        return 'Consultar'
    m = re.search(r'(\d+[\.,]\d{2})\s*€|€\s*(\d+[\.,]\d{2})', texto)
    if m:
        num = (m.group(1) or m.group(2)).replace('.', ',')
        return f"{num} €"
    m2 = re.search(r'(\d+[\.,]?\d*)\s*€|€\s*(\d+[\.,]?\d*)', texto)
    if m2:
        num = (m2.group(1) or m2.group(2) or '').replace('.', ',').strip()
        if num:
            return f"{num} €"
    return texto.strip()[:30] or 'Consultar'


def _buscar_en_sitio_magiacadabra(query):
    """Busca en magiacadabra.com (Shopify)."""
    query_encoded = urllib.parse.quote(query)
    # currency=EUR evita que Shopify geolocalice a USD (p. ej. desde Render/EEUU).
    url = f"https://magiacadabra.com/search?q={query_encoded}&type=product&currency=EUR"
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Accept-Language': 'es-ES,es;q=0.9,en;q=0.8',
    }
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout_tienda('MagiaCadabra')) as resp:
            html = resp.read().decode('utf-8', errors='ignore')
    except Exception as e:
        return f"Error MagiaCadabra: {e}"

    soup = BeautifulSoup(html, 'html.parser')
    resultados = []
    vistos = set()

    for item in soup.select('li.grid__item'):
        # enlace
        a = item.select_one('a.full-unstyled-link[href*="/products/"]')
        if not a:
            a = item.select_one('a[href*="/products/"]')
        if not a:
            continue
        href = (a.get('href') or '').strip()
        if not href:
            continue
        # limpiar tracking params
        href = href.split('?')[0]
        if href.startswith('/'):
            href = 'https://magiacadabra.com' + href
        if not href.startswith('http'):
            continue
        if href in vistos:
            continue
        vistos.add(href)

        nombre_el = item.select_one('.card__heading, h3.card__heading, h3, h2')
        nombre = nombre_el.get_text(' ', strip=True) if nombre_el else ''
        # a veces el heading incluye texto "Agotado" en badge anidado; limpiar
        if nombre_el:
            # quitar texto de badges dentro del heading
            for badge in nombre_el.select('.badge'):
                badge_text = badge.get_text(' ', strip=True)
                if badge_text and nombre.endswith(badge_text):
                    nombre = nombre[: -len(badge_text)].strip()
        if not nombre:
            continue

        # imagen
        img_tag = item.select_one('img')
        imagen = ''
        if img_tag:
            imagen = (img_tag.get('src') or img_tag.get('data-src') or '')
            if imagen.startswith('//'):
                imagen = 'https:' + imagen
            # tomar un tamaño razonable (shopify suele dar width=533)
            imagen = imagen.strip()

        # precio
        precio = 'Consultar'
        sale_el = item.select_one('.price__sale .price-item--sale')
        regular_el = item.select_one('.price__regular .price-item--regular, .price-item--regular')
        if sale_el and sale_el.get_text(strip=True):
            # en Shopify, si hay sale real, sale_el difiere; si no, regular_el es el actual
            sale_txt = sale_el.get_text(' ', strip=True)
            regular_txt = regular_el.get_text(' ', strip=True) if regular_el else ''
            # si el contenedor price--on-sale existe, usar sale
            if item.select_one('.price--on-sale'):
                precio = _precio_magiacadabra(sale_txt)
            else:
                precio = _precio_magiacadabra(regular_txt or sale_txt)
        elif regular_el:
            precio = _precio_magiacadabra(regular_el.get_text(' ', strip=True))
        else:
            price_any = item.select_one('.price')
            if price_any:
                precio = _precio_magiacadabra(price_any.get_text(' ', strip=True))

        # stock
        estado_stock = 'Desconocido'
        en_stock = False
        badge_texts = [b.get_text(' ', strip=True).lower() for b in item.select('.badge') if b.get_text(strip=True)]
        if any('agotad' in t or 'sold' in t for t in badge_texts):
            estado_stock = 'Agotado'
            en_stock = False
        elif any('oferta' in t or 'sale' in t for t in badge_texts):
            # oferta no implica stock, dejamos desconocido salvo señal contraria
            estado_stock = 'Desconocido'
        else:
            # Sin badge de agotado: asumimos disponible (Shopify oculta botón add-to-cart si no)
            # pero para no mentir, solo marcamos En stock si vemos botón de compra o no hay señal negativa.
            estado_stock = 'En stock'
            en_stock = True

        es_libro = _es_libro_magiacadabra(href, nombre, '')
        autor = _extraer_autor_libro(nombre) if es_libro else ''

        resultados.append({
            'nombre': nombre,
            'titulo_completo': nombre,
            'precio': precio,
            'url': href,
            'imagen': imagen,
            'stock': estado_stock,
            'en_stock': en_stock,
            'tienda': 'MagiaCadabra',
            'es_libro': es_libro,
            'autores': autor,
        })

    return resultados


def buscar_productos_magiacadabra(query):
    """Busca en MagiaCadabra por título y, solo para libros, por autor."""
    resultados_sitio = _buscar_en_sitio_magiacadabra(query)
    if isinstance(resultados_sitio, str):
        return resultados_sitio

    termino = _normalizar(query)

    def coincide(item):
        titulo = item.get('titulo_completo') or item.get('nombre', '')
        autor = item.get('autores', '')
        return _coincide_producto(termino, titulo, autor, item.get('es_libro'))

    return [p for p in resultados_sitio if coincide(p)] if termino else list(resultados_sitio)


def _es_libro_alakazam(url, nombre='', tipo=''):
    texto = f"{tipo} {nombre} {url}".lower()
    return bool(re.search(r'\blibros?\b|\bbooks?\b', texto))


def _precio_alakazam(texto):
    """Normaliza '€44,95 EUR' / '£58.00 GBP' a '44,95 €'."""
    if not texto:
        return 'Consultar'
    m = re.search(r'[€£]?\s*(\d{1,3}(?:\.\d{3})*(?:,\d{2})?|\d+(?:[.,]\d{2})?)', texto)
    if not m:
        return 'Consultar'
    num = m.group(1)
    if '.' in num and ',' in num:
        num = num.replace('.', '').replace(',', '.') if num.rfind(',') > num.rfind('.') else num.replace(',', '')
    elif ',' in num:
        parts = num.split(',')
        if len(parts) == 2 and len(parts[1]) == 3 and len(parts[0]) <= 2:
            num = ''.join(parts)
        else:
            num = num.replace(',', '.')
    elif '.' in num:
        parts = num.split('.')
        if len(parts) == 2 and len(parts[1]) == 3 and len(parts[0]) <= 2:
            num = ''.join(parts)
    return f"{float(num):.2f}".replace('.', ',') + ' €'


def _buscar_en_sitio_alakazam(query):
    """Busca en alakazam.co.uk/es (Shopify), forzando EUR con country=ES."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://alakazam.co.uk/es/search?q={query_encoded}&type=product&country=ES"
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Accept-Language': 'es-ES,es;q=0.9,en;q=0.8',
    }
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout_tienda('Alakazam')) as resp:
            html = resp.read().decode('utf-8', errors='ignore')
    except Exception as e:
        return f"Error Alakazam: {e}"

    soup = BeautifulSoup(html, 'html.parser')
    resultados = []
    vistos = set()

    for card in soup.select('.card'):
        a = card.select_one('a.full-unstyled-link[href*="/products/"]')
        if not a:
            continue
        href = (a.get('href') or '').strip().split('?')[0]
        if not href or href in vistos:
            continue
        vistos.add(href)
        if href.startswith('/'):
            href = 'https://alakazam.co.uk' + href
        if not href.startswith('http'):
            continue
        # Forzar EUR también en la ficha
        href = href.split('?')[0] + '?country=ES'

        nombre = (a.get_text(' ', strip=True) or '').strip()
        for badge in card.select('.badge'):
            txt = badge.get_text(' ', strip=True)
            if txt and nombre.endswith(txt):
                nombre = nombre[:-len(txt)].strip()
        if not nombre:
            continue

        img_tag = card.select_one('img')
        imagen = ''
        if img_tag:
            imagen = (img_tag.get('src') or img_tag.get('data-src') or '').strip()
            if imagen.startswith('//'):
                imagen = 'https:' + imagen
            if imagen.startswith('data:image'):
                imagen = ''

        precio = 'Consultar'
        sale_el = card.select_one('.price--on-sale .price-item--sale')
        regular_el = card.select_one('.price-item--regular')
        if sale_el and sale_el.get_text(strip=True):
            precio = _precio_alakazam(sale_el.get_text(' ', strip=True))
        elif regular_el:
            precio = _precio_alakazam(regular_el.get_text(' ', strip=True))
        else:
            price_any = card.select_one('.price')
            if price_any:
                precio = _precio_alakazam(price_any.get_text(' ', strip=True))

        badge_txts = [b.get_text(' ', strip=True).lower() for b in card.select('.badge') if b.get_text(strip=True)]
        agotado = (any('agotad' in t or 'sold' in t for t in badge_txts)
                   or bool(card.select_one('.price--sold-out')))
        estado_stock = 'Agotado' if agotado else 'En stock'
        en_stock = not agotado

        # El primer span del contenido de la tarjeta es el tipo de producto
        tipo = ''
        content = card.select('.card__content')
        if content and content[0].select_one('span'):
            tipo = content[0].select_one('span').get_text(' ', strip=True)

        es_libro = _es_libro_alakazam(href, nombre, tipo)
        autor = _extraer_autor_libro(nombre) if (es_libro or ' by ' in nombre.lower()) else ''

        resultados.append({
            'nombre': nombre,
            'titulo_completo': nombre,
            'precio': precio,
            'url': href,
            'imagen': imagen,
            'stock': estado_stock,
            'en_stock': en_stock,
            'tienda': 'Alakazam',
            'es_libro': es_libro,
            'autores': autor,
        })

    return resultados


def buscar_productos_alakazam(query):
    """Busca en Alakazam por título y por autor cuando esté identificado."""
    termino = _normalizar(query)

    def coincide(item):
        titulo = item.get('titulo_completo') or item.get('nombre', '')
        autor = item.get('autores', '')
        return _coincide_producto(termino, titulo, autor, item.get('es_libro'))

    consultas = _consultas_busqueda_tienda(query, 'Alakazam')
    vistos = set()
    finales = []
    ultimo_error = None
    for q in consultas:
        resultados_sitio = _buscar_en_sitio_alakazam(q)
        if isinstance(resultados_sitio, str):
            ultimo_error = resultados_sitio
            continue
        candidatos = [p for p in resultados_sitio if coincide(p)] if termino else list(resultados_sitio)
        for p in candidatos:
            u = (p.get('url') or '').strip().rstrip('/').lower()
            if u in vistos:
                continue
            vistos.add(u)
            finales.append(p)
        if finales:
            break
    if finales:
        return finales
    return ultimo_error if (ultimo_error is not None and not vistos) else finales


def _precio_international_magic(texto):
    """Mantiene el precio original en GBP ('£64.00' -> '64,00 £')."""
    if not texto:
        return 'Consultar'
    m = re.search(r'£\s*(\d[\d\.,]*)', texto)
    if not m:
        m = re.search(r'(\d[\d\.,]*)', texto)
    if not m:
        return 'Consultar'
    num = m.group(1)
    if '.' in num and ',' in num:
        num = num.replace(',', '') if num.rfind('.') > num.rfind(',') else num.replace('.', '').replace(',', '.')
    elif ',' in num:
        parts = num.split(',')
        if len(parts) == 2 and len(parts[1]) == 3 and len(parts[0]) <= 2:
            num = ''.join(parts)
        else:
            num = num.replace(',', '.')
    try:
        return f"{float(num):.2f}".replace('.', ',') + ' £'
    except Exception:
        return 'Consultar'


def _es_libro_international_magic(url, nombre='', tipo=''):
    texto = f"{url} {nombre} {tipo}".lower()
    return bool(re.search(r'\blibros?\b|\bbooks?\b', texto)) or '/books' in texto


def _item_desde_ficha_international_magic(soup, url):
    """Construye un resultado a partir de la ficha de International Magic."""
    titulo = ''
    for h in soup.select('main h1, h1'):
        t = h.get_text(' ', strip=True)
        if t and t.lower() != 'international magic':
            titulo = t
            break
    if not titulo:
        og = soup.find('meta', attrs={'property': 'og:title'})
        titulo = (og.get('content') or '').strip() if og else ''
    if not titulo:
        return None

    img = soup.select_one('.product-gallery img')
    imagen = (img.get('src') or '') if img else ''
    if imagen.startswith('/'):
        imagen = 'https://www.internationalmagic.com' + imagen
    elif imagen.startswith('//'):
        imagen = 'https:' + imagen

    price_el = soup.select_one('.product-info .product-price, .product-price')
    precio = _precio_international_magic(price_el.get_text(' ', strip=True) if price_el else '')

    stock_el = soup.select_one('.only-x-left, .stock, .out-of-stock')
    stock_txt = stock_el.get_text(' ', strip=True) if stock_el else ''
    low = stock_txt.lower()
    if any(x in low for x in ('out of stock', 'sold out', 'discontinued', 'agotado')):
        estado, en_stock = 'Agotado', False
    elif stock_txt or soup.select_one('button.add-to-cart'):
        estado, en_stock = 'En stock', True
    else:
        estado, en_stock = 'Consultar', False

    tipo = (soup.select_one('.product-type').get_text(' ', strip=True)
            if soup.select_one('.product-type') else '')
    es_libro = _es_libro_international_magic(url, titulo, tipo)
    autor = _extraer_autor_libro(titulo) if (es_libro or ' by ' in titulo.lower()) else ''
    return {
        'nombre': titulo,
        'titulo_completo': titulo,
        'precio': precio,
        'url': url,
        'imagen': imagen,
        'stock': estado,
        'en_stock': en_stock,
        'tienda': 'International Magic',
        'es_libro': es_libro,
        'autores': autor,
    }


def _buscar_en_sitio_international_magic(query):
    """Busca en internationalmagic.com (CakePHP con token CSRF y POST)."""
    base = 'https://www.internationalmagic.com'
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Accept-Language': 'en-GB,en;q=0.9,es;q=0.8',
    }
    cfg = config_tienda('International Magic')
    timeout = cfg['timeout']
    intentos = max(2, cfg['retries'] + 2)
    ultimo = None

    for intento in range(1, intentos + 1):
        try:
            jar = http.cookiejar.CookieJar()
            opener = urllib.request.build_opener(
                urllib.request.HTTPCookieProcessor(jar))
            # 1) Obtener cookie de sesión y token CSRF del formulario de búsqueda
            with opener.open(urllib.request.Request(base + '/', headers=headers),
                             timeout=timeout) as resp:
                home = resp.read().decode('utf-8', errors='ignore')
            soup_home = BeautifulSoup(home, 'html.parser')
            form = soup_home.select_one('form#ProductSearchForm')
            if not form:
                return 'Error International Magic: formulario de búsqueda no encontrado'
            data = {}
            for inp in form.select('input[name]'):
                if inp.get('type') != 'search':
                    data[inp['name']] = inp.get('value', '')
            data['data[Product][s]'] = query
            payload = urllib.parse.urlencode(data).encode('utf-8')
            req = urllib.request.Request(
                base + '/products/search', data=payload, headers=headers)
            # 2) Lanzar la búsqueda (POST) y reutilizar la página si cabe todo
            with opener.open(req, timeout=timeout) as resp:
                page = resp.read().decode('utf-8', errors='ignore')
                final_url = resp.geturl()
            soup = BeautifulSoup(page, 'html.parser')
            # El sitio redirige a la ficha cuando hay un único producto exacto
            # (p. ej. 'worlds' -> /p/magic-books/best-of-all-worlds)
            if '/p/' in final_url:
                item = _item_desde_ficha_international_magic(soup, final_url)
                return [item] if item else []
            # 3) Si hay paginación, recuperar todos los resultados de una vez
            if soup.select_one('a[href*="view-all=1"]'):
                url_all = base + '/products/search?page=1&sort_by=best&view-all=1'
                with opener.open(urllib.request.Request(url_all, headers=headers),
                                 timeout=timeout) as resp:
                    page = resp.read().decode('utf-8', errors='ignore')
                soup = BeautifulSoup(page, 'html.parser')
            lista = soup.select('ul.product-listing-vertical > li')
            if not lista and 'Search results for' in soup.get_text(' ', strip=True):
                return []
            if not lista:
                # Puede ocurrir si el servidor devuelve una página vacía tras un 500
                if intento < intentos:
                    time.sleep(cfg['backoff'] * intento)
                    continue
                return []

            resultados = []
            vistos = set()
            for item in lista:
                a = item.select_one('a[href^="/p/"]')
                if not a:
                    continue
                href = (a.get('href') or '').strip().split('?')[0]
                if href in vistos:
                    continue
                vistos.add(href)
                url = base + href if href.startswith('/') else href

                h2 = item.select_one('h2')
                nombre = (h2.get_text(' ', strip=True) if h2 else '') or (a.get('img').get('alt', '') if a.select_one('img') else '')
                nombre = html.unescape(nombre).strip()
                if not nombre:
                    continue

                img = item.select_one('img')
                imagen = (img.get('src') or '') if img else ''
                if imagen.startswith('/'):
                    imagen = base + imagen
                elif imagen.startswith('//'):
                    imagen = 'https:' + imagen

                precio = _precio_international_magic(
                    item.select_one('.product-price').get_text(' ', strip=True)
                    if item.select_one('.product-price') else '')

                txt_stock = item.select_one('.only-x-left, .stock, .out-of-stock')
                txt_stock = txt_stock.get_text(' ', strip=True) if txt_stock else ''
                low = txt_stock.lower()
                btn = item.select_one('button.add-to-cart')
                if any(x in low for x in ('out of stock', 'sold out', 'discontinued', 'agotado')):
                    estado, en_stock = 'Agotado', False
                elif btn or 'left' in low or 'in stock' in low:
                    estado, en_stock = 'En stock', True
                else:
                    estado, en_stock = 'Consultar', False

                tipo = (item.select_one('.product-type').get_text(' ', strip=True)
                        if item.select_one('.product-type') else '')
                es_libro = _es_libro_international_magic(url, nombre, tipo)
                autor = _extraer_autor_libro(nombre) if (es_libro or ' by ' in nombre.lower()) else ''
                resultados.append({
                    'nombre': nombre,
                    'titulo_completo': nombre,
                    'precio': precio,
                    'url': url,
                    'imagen': imagen,
                    'stock': estado,
                    'en_stock': en_stock,
                    'tienda': 'International Magic',
                    'es_libro': es_libro,
                    'autores': autor,
                })
            return resultados
        except Exception as e:
            ultimo = f'{type(e).__name__}: {e}'
            if intento < intentos:
                time.sleep(cfg['backoff'] * intento)
    return f"Error International Magic: {ultimo}"


def buscar_productos_international_magic(query):
    """Busca en International Magic por título y por autor cuando esté identificado."""
    termino = _normalizar(query)

    def coincide(item):
        titulo = item.get('titulo_completo') or item.get('nombre', '')
        autor = item.get('autores', '')
        return _coincide_producto(termino, titulo, autor, item.get('es_libro'))

    consultas = _consultas_busqueda_tienda(query, 'International Magic')
    vistos = set()
    finales = []
    ultimo_error = None
    for q in consultas:
        resultados_sitio = _buscar_en_sitio_international_magic(q)
        if isinstance(resultados_sitio, str):
            ultimo_error = resultados_sitio
            continue
        candidatos = [p for p in resultados_sitio if coincide(p)] if termino else list(resultados_sitio)
        for p in candidatos:
            u = (p.get('url') or '').strip().rstrip('/').lower()
            if u in vistos:
                continue
            vistos.add(u)
            finales.append(p)
        if finales:
            break
    if finales:
        return finales
    return ultimo_error if (ultimo_error is not None and not vistos) else finales


def _es_libro_vanishing_inc(url, nombre='', tipo=''):
    texto = f"{tipo} {nombre} {url}".lower()
    return bool(re.search(r'\b(?:e?books?|libros?)\b', texto)) or '/magic-books/' in texto


def _autor_vanishing_inc(subtitulo, titulo=''):
    """Extrae el autor del subtipo 'Book by Juan Tamariz' / 'DVD by ...'."""
    m = re.search(r'\bby\s+(.+)$', subtitulo or '', re.I)
    if m:
        cand = _limpiar_autor_as(m.group(1))
        if cand and len(cand) >= 3:
            return cand
    return _extraer_autor_libro(titulo) if (' by ' in (titulo or '').lower()) else ''


_VI_TYPESENSE_URL = ('https://gb3mdp0s8r52qy47p-1.a1.typesense.net/'
                     'collections/products/documents/search')
_VI_TYPESENSE_KEY = 'o7IxunSjjalY2Lf6diJSrxFfEJhHTLdn'


def _buscar_vanishing_typesense(query):
    """Busca en el índice público de Vanishing Inc. (Typesense), sin Chromium."""
    import json as _json
    params = urllib.parse.urlencode({
        'q': query, 'limit': 50, 'preset': 'products_preset',
        'include_fields': ('title,creators,creator_names,thumbnail_url,product_url,'
                           'object_id,discount_gbp,price_gbp,categories,product_type,'
                           'product_type_description,in_stock,in_stock_uk'),
    })
    url = _VI_TYPESENSE_URL + '?' + params
    txt = _curl_cffi_get(url, timeout=9, impersonate='chrome', headers={
        'x-typesense-api-key': _VI_TYPESENSE_KEY,
        'referer': 'https://www.vanishingincmagic.co.uk/',
    })
    if txt is None:
        return None
    try:
        datos = _json.loads(txt)
        hits = datos.get('hits') or []
    except Exception:
        return None
    base = 'https://www.vanishingincmagic.co.uk'
    resultados = []
    vistos = set()
    for hit in hits:
        d = hit.get('document') or {}
        href = (d.get('product_url') or '').strip().split('?')[0]
        if not href or href in vistos:
            continue
        vistos.add(href)
        url_prod = base + href if href.startswith('/') else href
        nombre = html.unescape(d.get('title') or '').strip()
        if not nombre:
            continue
        try:
            precio_num = float(d.get('discount_gbp') or 0) or float(d.get('price_gbp') or 0)
            precio = f"{precio_num:.2f}".replace('.', ',') + ' £' if precio_num > 0 else 'Consultar'
        except (TypeError, ValueError):
            precio = 'Consultar'
        en_stock = str(d.get('in_stock_uk', d.get('in_stock', 'true'))).lower() in ('true', '1', 'yes')
        estado = 'En stock' if en_stock else 'Agotado'
        tipo = d.get('product_type_description') or ''
        thumb = (d.get('thumbnail_url') or '').strip()
        imagen = (f'https://vinc.gumlet.io/gallery/thumbnails/{thumb}?w=300'
                  if thumb and not thumb.startswith('http') else thumb)
        es_libro = _es_libro_vanishing_inc(url_prod, nombre, tipo)
        autor = (d.get('creators') or d.get('creator_names') or
                 _autor_vanishing_inc(tipo, nombre))
        if isinstance(autor, list):
            autor = ', '.join(str(a) for a in autor)
        resultados.append({
            'nombre': nombre,
            'titulo_completo': nombre,
            'precio': precio,
            'url': url_prod,
            'imagen': imagen,
            'stock': estado,
            'en_stock': en_stock,
            'tienda': 'Vanishing Inc.',
            'es_libro': es_libro,
            'autores': autor or '',
        })
    return resultados


def _detalle_vanishing_typesense(url):
    """Ficha de Vanishing Inc. desde su índice público (sin Chromium)."""
    import json as _json
    try:
        ruta = urllib.parse.urlparse(url).path.rstrip('/') + '/'
        if not ruta or ruta == '/':
            return {}
        params = urllib.parse.urlencode({
            'q': '*', 'limit': 1, 'preset': 'products_preset',
            'filter_by': 'product_url:=' + ruta,
        })
        txt = _curl_cffi_get(_VI_TYPESENSE_URL + '?' + params, timeout=8, headers={
            'x-typesense-api-key': _VI_TYPESENSE_KEY,
            'referer': 'https://www.vanishingincmagic.co.uk/',
        })
        if not txt:
            return {}
        hits = _json.loads(txt).get('hits') or []
        if not hits:
            return {}
        d = hits[0].get('document') or {}
        try:
            v = float(d.get('discount_gbp') or 0) or float(d.get('price_gbp') or 0)
            precio = f"{v:.2f}".replace('.', ',') + ' £' if v > 0 else ''
        except (TypeError, ValueError):
            precio = ''
        thumb = (d.get('thumbnail_url') or '').strip()
        imagen = (f'https://vinc.gumlet.io/gallery/thumbnails/{thumb}?w=600'
                  if thumb and not thumb.startswith('http') else thumb)
        en_stock = str(d.get('in_stock_uk', d.get('in_stock', 'true'))).lower() in ('true', '1', 'yes')
        return {
            'titulo': d.get('title') or '',
            'descripcion_completa': d.get('text') or '',
            'precio': precio,
            'imagen': imagen,
            'stock': 'En stock' if en_stock else 'Agotado',
            'autores': d.get('creators') or '',
            'categorias': ', '.join(d.get('categories') or []),
        }
    except Exception:
        return {}


def _buscar_en_sitio_vanishing_inc(query):
    """Busca en vanishingincmagic.co.uk (Next.js + Cloudflare, vía Playwright)."""
    base = 'https://www.vanishingincmagic.co.uk'
    query_encoded = urllib.parse.quote(query)
    timeout_ms = int(timeout_tienda('Vanishing Inc.') * 1000)
    # 1) Índice público Typesense: rápido, precios/stock en vivo y sin Chromium
    via_api = _buscar_vanishing_typesense(query)
    if via_api is not None:
        return via_api
    # 2) Respaldo con navegador real
    resultados = []
    vistos = set()
    max_paginas = 2

    for pagina in range(1, max_paginas + 1):
        url = f"{base}/search/?query={query_encoded}&page={pagina}"
        try:
            page_html = _vi_pw_fetch_html(url, wait_ms=1800, timeout=min(timeout_ms, 12000))
        except Exception as e:
            return f"Error Vanishing Inc.: {e}"
        soup = BeautifulSoup(page_html, 'html.parser')
        filas = soup.select('div.flex.py-2.px-4')
        for fila in filas:
            a = fila.select_one('a[href^="/"]')
            if not a:
                continue
            href = (a.get('href') or '').strip().split('?')[0]
            if href in vistos or not re.search(r'/[a-z0-9-]+/[a-z0-9-]+/?$', href):
                continue
            vistos.add(href)
            nombre = html.unescape(a.get_text(' ', strip=True)).strip()
            if not nombre:
                continue
            url_prod = base + href if href.startswith('/') else href

            img = fila.select_one('img')
            imagen = (img.get('src') or '') if img else ''
            if imagen.startswith('//'):
                imagen = 'https:' + imagen

            price_el = fila.select_one('.text-3xl')
            precio = _precio_international_magic(
                price_el.get_text(' ', strip=True) if price_el else '')

            badge = fila.select_one('.absolute.-top-1, [class*=rounded-full]')
            badge_txt = badge.get_text(' ', strip=True) if badge else ''
            agotado = badge_txt.upper() == 'OOS' or 'out of stock' in badge_txt.lower()
            estado = 'Agotado' if agotado else 'En stock'

            subtitulo = (fila.select_one('.text-gray-500').get_text(' ', strip=True)
                         if fila.select_one('.text-gray-500') else '')
            es_libro = _es_libro_vanishing_inc(url_prod, nombre, subtitulo)
            autor = _autor_vanishing_inc(subtitulo, nombre)
            resultados.append({
                'nombre': nombre,
                'titulo_completo': nombre,
                'precio': precio,
                'url': url_prod,
                'imagen': imagen,
                'stock': estado,
                'en_stock': not agotado,
                'tienda': 'Vanishing Inc.',
                'es_libro': es_libro,
                'autores': autor,
            })
        if not filas or not soup.select_one('a[href*="page=%d"]' % (pagina + 1)):
            break

    return resultados


def buscar_productos_vanishing_inc(query):
    """Busca en Vanishing Inc. por título y por autor cuando esté identificado."""
    termino = _normalizar(query)

    def coincide(item):
        titulo = item.get('titulo_completo') or item.get('nombre', '')
        autor = item.get('autores', '')
        return _coincide_producto(termino, titulo, autor, item.get('es_libro'))

    consultas = _consultas_busqueda_tienda(query, 'Vanishing Inc.')
    vistos = set()
    finales = []
    ultimo_error = None
    for q in consultas:
        resultados_sitio = _buscar_en_sitio_vanishing_inc(q)
        if isinstance(resultados_sitio, str):
            ultimo_error = resultados_sitio
            continue
        candidatos = [p for p in resultados_sitio if coincide(p)] if termino else list(resultados_sitio)
        for p in candidatos:
            u = (p.get('url') or '').strip().rstrip('/').lower()
            if u in vistos:
                continue
            vistos.add(u)
            finales.append(p)
        if finales:
            break
    if finales:
        return finales
    return ultimo_error if (ultimo_error is not None and not vistos) else finales


def _es_libro_selecciones_magicas(url, nombre='', clases=''):
    texto = f"{url} {clases}".lower()
    return '/libros' in texto


def _buscar_en_sitio_selecciones_magicas(query):
    """Busca en seleccionesmagicas.com (PrestaShop 1.6)."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://seleccionesmagicas.com/es/buscar?controller=search&search_query={query_encoded}"
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Accept-Language': 'es-ES,es;q=0.9,en;q=0.8',
    }
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout_tienda('Selecciones Mágicas')) as resp:
            html = resp.read().decode('utf-8', errors='ignore')
    except Exception as e:
        return f"Error Selecciones Mágicas: {e}"

    soup = BeautifulSoup(html, 'html.parser')
    resultados = []
    vistos = set()

    for item in soup.select('li.ajax_block_product'):
        a = item.select_one('a.product-name[href], h5 a[href]')
        if not a:
            continue
        href = (a.get('href') or '').strip()
        if not href:
            continue
        # limpiar tracking params
        href = href.split('?')[0]
        if href in vistos:
            continue
        vistos.add(href)

        nombre = a.get_text(' ', strip=True)
        if not nombre:
            continue

        # imagen
        img_tag = item.select_one('a.product_img_link img, img')
        imagen = ''
        if img_tag:
            imagen = (img_tag.get('data-src') or img_tag.get('src') or '')
            if imagen.startswith('//'):
                imagen = 'https:' + imagen

        # precio
        precio = 'Consultar'
        price_el = item.select_one('.content_price .price.product-price, .price.product-price, .product-price, .price')
        if price_el:
            precio = price_el.get_text(' ', strip=True) or 'Consultar'

        # stock (esta tienda no lo expone fiable en listado; se fuerza En stock)
        estado_stock = 'En stock'
        en_stock = True

        es_libro = _es_libro_selecciones_magicas(href, nombre, '')
        autor = _extraer_autor_libro(nombre) if es_libro else ''

        resultados.append({
            'nombre': nombre,
            'titulo_completo': nombre,
            'precio': precio,
            'url': href,
            'imagen': imagen,
            'stock': estado_stock,
            'en_stock': en_stock,
            'tienda': 'Selecciones Mágicas',
            'es_libro': es_libro,
            'autores': autor,
        })

    return resultados


def buscar_productos_selecciones_magicas(query):
    """Busca en Selecciones Mágicas por título y, solo para libros, por autor."""
    resultados_sitio = _buscar_en_sitio_selecciones_magicas(query)
    if isinstance(resultados_sitio, str):
        return resultados_sitio

    termino = _normalizar(query)

    def coincide(item):
        titulo = item.get('titulo_completo') or item.get('nombre', '')
        autor = item.get('autores', '')
        return _coincide_producto(termino, titulo, autor, item.get('es_libro'))

    if not termino:
        return list(resultados_sitio)

    finales = [p for p in resultados_sitio if coincide(p)]
    pendientes = [p for p in resultados_sitio
                  if p not in finales and p.get('es_libro') and p.get('url')][:12]
    if pendientes:
        from concurrent.futures import ThreadPoolExecutor

        def _comprobar_autor(p):
            try:
                detalles = obtener_detalles_producto(p['url'])
                autor = (detalles or {}).get('autores', '')
                if autor:
                    p['autores'] = autor
                return p if _coincide_producto(termino, p.get('nombre', ''),
                                               p.get('autores', ''), p.get('es_libro')) else None
            except Exception:
                return None

        with ThreadPoolExecutor(max_workers=8) as ex:
            for extra in ex.map(_comprobar_autor, pendientes):
                if extra is not None:
                    finales.append(extra)
    return finales


def _es_libro_3detrebol(url, nombre='', clases=''):
    texto = f"{url} {nombre} {clases}".lower()
    return '/libros' in texto or '/libro' in texto


def _buscar_en_sitio_3detrebol(query):
    """Busca en 3detrebol.com (plataforma crear-tienda.es / InPage)."""
    url = "https://www.3detrebol.com/escuelademagia-net/search-engine.htm"
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Accept-Language': 'es-ES,es;q=0.9,en;q=0.8',
    }
    data = urllib.parse.urlencode({
        'slovo': query,
        'hledatjak': '2',
        'search_submit': 'Buscar',
    }).encode('utf-8')
    try:
        req = urllib.request.Request(url, data=data, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout_tienda('3 de Trébol')) as resp:
            html = resp.read().decode('utf-8', errors='ignore')
    except Exception as e:
        return f"Error 3 de Trébol: {e}"

    soup = BeautifulSoup(html, 'html.parser')
    resultados = []
    vistos = set()

    for item in soup.select('div.product'):
        a = item.select_one('a[href*="/eshop/"]')
        if not a:
            continue
        href = (a.get('href') or '').strip()
        if not href:
            continue
        if href.startswith('/'):
            href = 'https://www.3detrebol.com' + href
        if href in vistos:
            continue
        vistos.add(href)

        img_tag = item.select_one('img')
        nombre = ''
        if img_tag:
            nombre = (img_tag.get('alt') or '').strip()
        if not nombre:
            # fallback: texto antes del precio
            txt = item.get_text(' ', strip=True)
            nombre = re.split(r'NUESTRO\s+PRECIO', txt, flags=re.I)[0].strip()
        if not nombre:
            continue

        imagen = ''
        if img_tag:
            imagen = (img_tag.get('src') or img_tag.get('data-src') or '').strip()
            if imagen.startswith('/'):
                imagen = 'https://www.3detrebol.com' + imagen

        precio = 'Consultar'
        txt = item.get_text(' ', strip=True)
        m = re.search(r'(\d+[\.,]\d{2})\s*€', txt)
        if m:
            precio = m.group(1).replace('.', ',') + ' €'

        clases = ' '.join(item.get('class', []))
        clases_l = clases.lower()
        estado_stock = 'Desconocido'
        en_stock = False
        if 'in-stock-y' in clases_l or 'entrega inmediata' in txt.lower():
            estado_stock = 'En stock'
            en_stock = True
        elif 'in-stock-n' in clases_l or 'ver disponibilidad' in txt.lower() or 'agotado' in txt.lower():
            estado_stock = 'Agotado'
            en_stock = False

        es_libro = _es_libro_3detrebol(href, nombre, clases)
        autor = _extraer_autor_libro(nombre) if es_libro else ''

        resultados.append({
            'nombre': nombre,
            'titulo_completo': nombre,
            'precio': precio,
            'url': href,
            'imagen': imagen,
            'stock': estado_stock,
            'en_stock': en_stock,
            'tienda': '3 de Trébol',
            'es_libro': es_libro,
            'autores': autor,
        })

    return resultados


def buscar_productos_3detrebol(query):
    """Busca en 3 de Trébol por título y, solo para libros, por autor."""
    resultados_sitio = _buscar_en_sitio_3detrebol(query)
    if isinstance(resultados_sitio, str):
        return resultados_sitio

    termino = _normalizar(query)

    def coincide(item):
        titulo = item.get('titulo_completo') or item.get('nombre', '')
        autor = item.get('autores', '')
        return _coincide_producto(termino, titulo, autor, item.get('es_libro'))

    if not termino:
        return list(resultados_sitio)

    finales = []
    for p in resultados_sitio:
        if coincide(p):
            finales.append(p)
            continue
        # Si no coincide por título, comprobar autor en la ficha
        if p.get('url'):
            try:
                detalles = obtener_detalles_producto(p['url']) or {}
                autor = detalles.get('autores', '')
                desc = (detalles.get('descripcion_corta', '') or '').lower()
                nombre_det = detalles.get('nombre_completo', '') or p.get('nombre', '')
                es_libro = p.get('es_libro') or ('libro' in desc[:200]) or ('páginas' in desc)
                if autor:
                    p['autores'] = autor
                if es_libro:
                    p['es_libro'] = True
                if _coincide_producto(termino, nombre_det, p.get('autores', ''), p.get('es_libro')):
                    finales.append(p)
            except Exception:
                pass
    return finales


def _es_libro_tiendatrucosmagia(url, nombre='', clases=''):
    texto = f"{url} {clases}".lower()
    return 'product_cat-libros' in texto or '/libros' in texto


def _buscar_en_sitio_tiendatrucosmagia(query):
    """Busca en tiendatrucosmagia.com (WooCommerce)."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://tiendatrucosmagia.com/?s={query_encoded}&post_type=product"
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Accept-Language': 'es-ES,es;q=0.9,en;q=0.8',
    }
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout_tienda('Tienda Trucos Magia')) as resp:
            html = resp.read().decode('utf-8', errors='ignore')
    except Exception as e:
        return f"Error Tienda Trucos Magia: {e}"

    soup = BeautifulSoup(html, 'html.parser')
    resultados = []
    vistos = set()

    for item in soup.select('li.product'):
        clases = ' '.join(item.get('class', []))
        a = item.select_one('a.woocommerce-LoopProduct-link[href]')
        if not a:
            a = item.select_one('a[href]')
        if not a:
            continue
        href = (a.get('href') or '').strip()
        if not href or href in vistos:
            continue
        vistos.add(href)

        nombre_el = item.select_one('h2.woocommerce-loop-product__title, .woocommerce-loop-product__title, h2, h3')
        nombre = nombre_el.get_text(' ', strip=True) if nombre_el else ''
        if not nombre:
            continue

        img_tag = item.select_one('img')
        imagen = ''
        if img_tag:
            imagen = (img_tag.get('data-src') or img_tag.get('data-lazy-src') or img_tag.get('src') or '')
            if imagen.startswith('data:image'):
                imagen = img_tag.get('data-src') or img_tag.get('data-lazy-src') or ''
            if imagen.startswith('//'):
                imagen = 'https:' + imagen

        precio = 'Consultar'
        price_tag = item.select_one('.price')
        if price_tag:
            ins = price_tag.select_one('ins .woocommerce-Price-amount bdi, ins .amount bdi, ins .amount')
            if ins:
                precio = ins.get_text(' ', strip=True)
            else:
                amounts = price_tag.select_one('.woocommerce-Price-amount bdi, .woocommerce-Price-amount, .amount bdi, .amount')
                precio = amounts.get_text(' ', strip=True) if amounts else price_tag.get_text(' ', strip=True)
            m = re.search(r'\d+[\.,]?\d*\s*€', precio)
            if m:
                precio = m.group(0).strip()

        estado_stock = 'Desconocido'
        en_stock = False
        clases_l = clases.lower()
        if 'instock' in clases_l:
            estado_stock = 'En stock'
            en_stock = True
        elif 'outofstock' in clases_l:
            estado_stock = 'Agotado'
            en_stock = False

        es_libro = _es_libro_tiendatrucosmagia(href, nombre, clases)
        autor = _extraer_autor_libro(nombre) if es_libro else ''

        resultados.append({
            'nombre': nombre,
            'titulo_completo': nombre,
            'precio': precio,
            'url': href,
            'imagen': imagen,
            'stock': estado_stock,
            'en_stock': en_stock,
            'tienda': 'Tienda Trucos Magia',
            'es_libro': es_libro,
            'autores': autor,
        })

    return resultados


def buscar_productos_tiendatrucosmagia(query):
    """Busca en Tienda Trucos Magia por título y, solo para libros, por autor."""
    resultados_sitio = _buscar_en_sitio_tiendatrucosmagia(query)
    if isinstance(resultados_sitio, str):
        return resultados_sitio

    termino = _normalizar(query)

    def coincide(item):
        titulo = item.get('titulo_completo') or item.get('nombre', '')
        autor = item.get('autores', '')
        return _coincide_producto(termino, titulo, autor, item.get('es_libro'))

    return [p for p in resultados_sitio if coincide(p)] if termino else list(resultados_sitio)


def _es_libro_magicus(url, nombre='', clases=''):
    texto = f"{url} {clases}".lower()
    return 'product_cat-libros' in texto or '/libros' in texto


def _buscar_en_sitio_magicus(query):
    """Busca en magic.magicus.es (WooCommerce)."""
    query_encoded = urllib.parse.quote(query)
    url = f"https://magic.magicus.es/?s={query_encoded}&post_type=product"
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Accept-Language': 'es-ES,es;q=0.9,en;q=0.8',
    }
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout_tienda('Magicus')) as resp:
            html = resp.read().decode('utf-8', errors='ignore')
    except Exception as e:
        return f"Error Magicus: {e}"

    soup = BeautifulSoup(html, 'html.parser')
    resultados = []
    vistos = set()

    for item in soup.select('li.product'):
        clases = ' '.join(item.get('class', []))
        a = item.select_one('a.woocommerce-LoopProduct-link[href]')
        if not a:
            a = item.select_one('a[href]')
        if not a:
            continue
        href = (a.get('href') or '').strip()
        if not href or href in vistos:
            continue
        vistos.add(href)

        nombre_el = item.select_one('h2.woocommerce-loop-product__title, .woocommerce-loop-product__title, h2, h3')
        nombre = nombre_el.get_text(' ', strip=True) if nombre_el else ''
        if not nombre:
            continue

        img_tag = item.select_one('img')
        imagen = ''
        if img_tag:
            imagen = (img_tag.get('data-src') or img_tag.get('data-lazy-src') or img_tag.get('src') or '')
            if imagen.startswith('data:image'):
                imagen = img_tag.get('data-src') or img_tag.get('data-lazy-src') or ''
            if imagen.startswith('//'):
                imagen = 'https:' + imagen

        precio = 'Consultar'
        price_tag = item.select_one('.price')
        if price_tag:
            ins = price_tag.select_one('ins .woocommerce-Price-amount bdi, ins .amount bdi, ins .amount')
            if ins:
                precio = ins.get_text(' ', strip=True)
            else:
                amounts = price_tag.select_one('.woocommerce-Price-amount bdi, .woocommerce-Price-amount, .amount bdi, .amount')
                precio = amounts.get_text(' ', strip=True) if amounts else price_tag.get_text(' ', strip=True)
            m = re.search(r'\d+[\.,]?\d*\s*€', precio)
            if m:
                precio = m.group(0).strip()

        estado_stock = 'Desconocido'
        en_stock = False
        clases_l = clases.lower()
        if 'instock' in clases_l:
            estado_stock = 'En stock'
            en_stock = True
        elif 'outofstock' in clases_l:
            estado_stock = 'Agotado'
            en_stock = False

        es_libro = _es_libro_magicus(href, nombre, clases)
        autor = _extraer_autor_libro(nombre) if es_libro else ''

        resultados.append({
            'nombre': nombre,
            'titulo_completo': nombre,
            'precio': precio,
            'url': href,
            'imagen': imagen,
            'stock': estado_stock,
            'en_stock': en_stock,
            'tienda': 'Magicus',
            'es_libro': es_libro,
            'autores': autor,
        })

    return resultados


def buscar_productos_magicus(query):
    """Busca en Magicus por título y, solo para libros, por autor."""
    resultados_sitio = _buscar_en_sitio_magicus(query)
    if isinstance(resultados_sitio, str):
        return resultados_sitio

    termino = _normalizar(query)

    def coincide(item):
        titulo = item.get('titulo_completo') or item.get('nombre', '')
        autor = item.get('autores', '')
        return _coincide_producto(termino, titulo, autor, item.get('es_libro'))

    return [p for p in resultados_sitio if coincide(p)] if termino else list(resultados_sitio)


BUSCADORES_TIENDAS = [
    ("La Casa Mágica", buscar_productos_la_casa_magica),
    ("La Magia del Sur", buscar_productos_magia_del_sur),
    ("As de Magia", buscar_productos_as_de_magia),
    ("Magos Artesanos", buscar_productos_magos_artesanos),
    ("Magia Estudio", buscar_productos_magia_estudio),
    ("Gimmick & Co.", buscar_productos_gimmick_and_co),
    ("Libros de Magia", buscar_productos_libros_de_magia),
    ("Caballo del Malo", buscar_productos_caballo_del_malo),
    ("MagicaPlanet", buscar_productos_magicaplanet),
    ("CloseUpMagicShop", buscar_productos_closeupmagicshop),
    ("TiendaMagia", buscar_productos_tiendamagia),
    ("Magilandia", buscar_productos_magilandia),
    ("Wonderland Magic", buscar_productos_wonderland),
    ("Tienda Magia Tamariz", buscar_productos_tienda_magiatamariz),
    ("Ventamagia", buscar_productos_ventamagia),
    ("MagiaCadabra", buscar_productos_magiacadabra),
    ("Selecciones Mágicas", buscar_productos_selecciones_magicas),
    ("3 de Trébol", buscar_productos_3detrebol),
    ("Tienda Trucos Magia", buscar_productos_tiendatrucosmagia),
    ("Magicus", buscar_productos_magicus),
    ("Alakazam", buscar_productos_alakazam),
    ("International Magic", buscar_productos_international_magic),
    ("Vanishing Inc.", buscar_productos_vanishing_inc),
]

_ESTADO_BUSQUEDA = {}
_ESTADO_LOCK = threading.Lock()


def reiniciar_estado_busqueda():
    """Limpia el registro de estado de la última tanda de búsquedas."""
    with _ESTADO_LOCK:
        _ESTADO_BUSQUEDA.clear()


def estado_ultima_busqueda():
    """Devuelve {tienda: {estado, n, segundos, intentos, msg}} de la última tanda."""
    with _ESTADO_LOCK:
        return {k: dict(v) for k, v in _ESTADO_BUSQUEDA.items()}


def buscar_en_tienda(nombre, query):
    """Ejecuta la búsqueda de una tienda con reintentos y registra su estado.

    Devuelve una lista de productos o un mensaje de error legible en español.
    """
    buscadores = dict(BUSCADORES_TIENDAS)
    fn = buscadores.get(nombre)
    if fn is None:
        return f"Error {nombre}: tienda desconocida"

    cfg = config_tienda(nombre)
    intentos = max(1, cfg['retries'] + 1)
    inicio = time.monotonic()
    ultimo = None
    for intento in range(1, intentos + 1):
        try:
            res = fn(query)
            if isinstance(res, list):
                # Fallback genérico: si no hay resultados, probar sinónimos/frases
                # (las tiendas UK ya lo hacen internamente).
                if not res and nombre not in {'Alakazam', 'International Magic', 'Vanishing Inc.',
                                              'TiendaMagia', 'Magilandia'}:
                    for alt in _variantes_sinonimo_termino(_normalizar(query))[:2]:
                        try:
                            res_alt = fn(alt)
                        except Exception:
                            continue
                        if isinstance(res_alt, list) and res_alt:
                            res = res_alt
                            break
                info = {'estado': 'ok', 'n': len(res),
                        'segundos': round(time.monotonic() - inicio, 2),
                        'intentos': intento}
                with _ESTADO_LOCK:
                    _ESTADO_BUSQUEDA[nombre] = info
                return res
            ultimo = str(res)
            logger.warning('%s: respuesta inválida (intento %d/%d): %s',
                           nombre, intento, intentos, ultimo)
        except Exception as e:
            ultimo = f'{type(e).__name__}: {e}'
            logger.warning('%s: error (intento %d/%d): %s',
                           nombre, intento, intentos, ultimo)
        if intento < intentos:
            time.sleep(cfg['backoff'] * intento)

    msg = ultimo or 'sin respuesta'
    with _ESTADO_LOCK:
        _ESTADO_BUSQUEDA[nombre] = {
            'estado': 'error', 'n': 0,
            'segundos': round(time.monotonic() - inicio, 2),
            'intentos': intentos, 'msg': msg,
        }
    return f"Error {nombre}: {msg}"


_DETALLES_CACHE = {}
_DETALLES_TTL = 30 * 60  # 30 min


def obtener_detalles_producto(url, force=False):
    import time as _t
    if not url:
        return {}
    key = url.strip()
    if not force:
        item = _DETALLES_CACHE.get(key)
        if item:
            ts, data = item
            if _t.time() - ts < _DETALLES_TTL:
                return data

    detalles = _obtener_detalles_producto_uncached(url)
    if isinstance(detalles, dict) and detalles and 'error' not in detalles:
        _DETALLES_CACHE[key] = (_t.time(), detalles)
    return detalles


def _obtener_detalles_producto_uncached(url):
    if not url: return {}
    headers = {'User-Agent': 'Mozilla/5.0' if 'magiaestudio.com' in url
               else 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}

    try:
        if 'closeupmagicshop.com' in url:
            html = _closeup_get(_url_segura(url), headers=headers, timeout=20)
            soup = BeautifulSoup(html, 'html.parser')
        elif 'vanishingincmagic.co.uk' in url:
            det_ts = _detalle_vanishing_typesense(url)
            if det_ts.get('titulo'):
                return det_ts
            html = _vi_pw_fetch_html(url, wait_ms=1800,
                                     timeout=int(timeout_tienda('Vanishing Inc.') * 1000))
            soup = BeautifulSoup(html, 'html.parser')
        elif 'magilandia.es' in url:
            local = producto_magilandia_por_url(url)
            if local:
                return {'titulo': local.get('nombre', ''),
                        'precio': local.get('precio', ''),
                        'imagen': local.get('imagen', ''),
                        'stock': local.get('stock', ''),
                        'autores': local.get('autores', '')}
            html = _curl_cffi_get(_url_segura(url), timeout=10) or ''
            soup = BeautifulSoup(html, 'html.parser')
        elif 'tiendamagia.com' in url:
            html = _tm_fetch_html(_url_segura(url))
            soup = BeautifulSoup(html, 'html.parser')
        else:
            fetch_url = _url_segura(url)
            if 'magiacadabra.com' in url:
                sep = '&' if '?' in fetch_url else '?'
                fetch_url = fetch_url + sep + 'currency=EUR'
            req = urllib.request.Request(fetch_url, headers=headers)
            with urllib.request.urlopen(req, timeout=10) as response:
                html = response.read()
            soup = BeautifulSoup(html, 'html.parser')
        detalles = {}

        if ('tiendalamagiadelsur.es' in url or 'magiaestudio.com' in url
                or 'wonderlandmagic.shop' in url or 'tiendamagiatamariz.com' in url
                or 'ventamagia.com' in url or 'magiacadabra.com' in url
                or 'seleccionesmagicas.com' in url or '3detrebol.com' in url
                or 'tiendatrucosmagia.com' in url or 'magic.magicus.es' in url
                or 'alakazam.co.uk' in url or 'internationalmagic.com' in url
                or 'vanishingincmagic.co.uk' in url):
            # Lógica WooCommerce (y tiendas con estructura similar en ficha)
            short_desc = soup.find('div', class_='woocommerce-product-details__short-description')
            if short_desc: detalles['descripcion_corta'] = short_desc.get_text(strip=True)

            cat_elem = soup.find('span', class_='posted_in')
            if cat_elem: detalles['categorias'] = ', '.join([a.get_text(strip=True) for a in cat_elem.find_all('a')])

            sku_elem = soup.find('span', class_='sku')
            if sku_elem: detalles['sku'] = sku_elem.get_text(strip=True)

            desc_tab = soup.find('div', id='tab-description')
            if desc_tab:
                full_text = desc_tab.get_text(strip=True, separator=' ')
                detalles['descripcion_completa'] = full_text[:1000] + '...' if len(full_text) > 1000 else full_text

            # Nombre / precio / disponibilidad (Wonderland Magic)
            if 'wonderlandmagic.shop' in url:
                nombre_h1 = soup.find('h1')
                if nombre_h1:
                    detalles['nombre_completo'] = nombre_h1.get_text(' ', strip=True)
                price_el = soup.select_one('p.price ins .amount bdi, p.price .amount bdi, p.price ins .amount, p.price .amount')
                if price_el:
                    detalles['precio_detalle'] = price_el.get_text(' ', strip=True)
                stock_el = soup.select_one('p.stock, .stock')
                if stock_el:
                    detalles['disponibilidad'] = stock_el.get_text(' ', strip=True)
                bread = soup.select('.woocommerce-breadcrumb a')
                if bread:
                    cats = [a.get_text(' ', strip=True) for a in bread if a.get_text(strip=True)]
                    cats = [c for c in cats if c.lower() not in ('inicio', 'home')]
                    if cats:
                        detalles['categorias'] = ' > '.join(cats)
                titulo_det = detalles.get('nombre_completo', '')
                cats_txt = (detalles.get('categorias', '') or '').lower()
                es_libro = _es_libro_wonderland(url, titulo_det, cats_txt)
                if es_libro:
                    autor = _extraer_autor_libro(titulo_det, detalles.get('descripcion_corta', '') or detalles.get('descripcion_completa', ''))
                    if autor:
                        detalles['autores'] = autor

            # Nombre / precio / disponibilidad (Tienda Magia Tamariz)
            if 'tiendamagiatamariz.com' in url:
                nombre_h1 = soup.select_one('h1.product_title, .product_title')
                if nombre_h1:
                    detalles['nombre_completo'] = nombre_h1.get_text(' ', strip=True)
                price_el = soup.select_one('p.price ins .amount bdi, p.price .amount bdi, p.price ins .amount, p.price .amount')
                if price_el:
                    detalles['precio_detalle'] = price_el.get_text(' ', strip=True)
                stock_el = soup.select_one('p.stock, .stock')
                if stock_el:
                    detalles['disponibilidad'] = stock_el.get_text(' ', strip=True)
                bread = soup.select('.breadcrumbs a, .woocommerce-breadcrumb a')
                if bread:
                    cats = [a.get_text(' ', strip=True) for a in bread if a.get_text(strip=True)]
                    cats = [c for c in cats if c.lower() not in ('inicio', 'home')]
                    if cats:
                        detalles['categorias'] = ' > '.join(cats)
                titulo_det = detalles.get('nombre_completo', '')
                cats_txt = (detalles.get('categorias', '') or '').lower()
                es_libro = _es_libro_tienda_magiatamariz(url, titulo_det, cats_txt)
                if es_libro:
                    autor = _extraer_autor_libro(titulo_det, detalles.get('descripcion_corta', '') or detalles.get('descripcion_completa', ''))
                    if autor:
                        detalles['autores'] = autor

            # Nombre / precio / disponibilidad (Ventamagia)
            if 'ventamagia.com' in url:
                nombre_h1 = soup.select_one('h1.product_title, .product_title, h1')
                if nombre_h1:
                    detalles['nombre_completo'] = nombre_h1.get_text(' ', strip=True)
                price_el = soup.select_one('p.price ins .amount bdi, p.price .amount bdi, p.price ins .amount, p.price .amount')
                if price_el:
                    detalles['precio_detalle'] = price_el.get_text(' ', strip=True)
                stock_el = soup.select_one('p.stock, .stock')
                if stock_el:
                    detalles['disponibilidad'] = stock_el.get_text(' ', strip=True)
                bread = soup.select('.woocommerce-breadcrumb a, .breadcrumbs a')
                if bread:
                    cats = [a.get_text(' ', strip=True) for a in bread if a.get_text(strip=True)]
                    cats = [c for c in cats if c.lower() not in ('inicio', 'home')]
                    if cats:
                        detalles['categorias'] = ' > '.join(cats)
                titulo_det = detalles.get('nombre_completo', '')
                cats_txt = (detalles.get('categorias', '') or '').lower()
                es_libro = _es_libro_ventamagia(url, titulo_det, cats_txt)
                if es_libro:
                    autor = _extraer_autor_libro(titulo_det, detalles.get('descripcion_corta', '') or detalles.get('descripcion_completa', ''))
                    if autor:
                        detalles['autores'] = autor

            # Nombre / precio / disponibilidad (Alakazam - Shopify)
            if 'alakazam.co.uk' in url:
                for s in soup.select('script[type="application/ld+json"]'):
                    try:
                        ld = json.loads(s.string or '')
                    except Exception:
                        continue
                    if isinstance(ld, dict) and ld.get('@type') == 'Product':
                        if ld.get('name'):
                            detalles['nombre_completo'] = ld['name']
                        offers = ld.get('offers') or {}
                        if isinstance(offers, list):
                            offers = offers[0] if offers else {}
                        if isinstance(offers, dict):
                            price = offers.get('price')
                            currency = (offers.get('priceCurrency') or 'EUR').upper()
                            if price is not None:
                                try:
                                    num = f"{float(price):.2f}".replace('.', ',')
                                    detalles['precio_detalle'] = f"{num} €" if currency in ('EUR', '') else f"{num} {currency}"
                                except Exception:
                                    detalles['precio_detalle'] = str(price)
                            avail = str(offers.get('availability', ''))
                            if 'InStock' in avail:
                                detalles['disponibilidad'] = 'En stock'
                            elif 'OutOfStock' in avail:
                                detalles['disponibilidad'] = 'Agotado'
                        desc = ld.get('description')
                        if desc and not detalles.get('descripcion_corta'):
                            detalles['descripcion_corta'] = str(desc)[:500]
                if not detalles.get('nombre_completo'):
                    h1 = soup.select_one('h1')
                    if h1:
                        detalles['nombre_completo'] = h1.get_text(' ', strip=True)
                # Shopify renderiza ambos badges (Oferta/Agotado) y oculta uno por CSS;
                # solo cuenta Agotado si la clase price--sold-out está activa.
                if soup.select_one('.price.price--sold-out'):
                    detalles['disponibilidad'] = 'Agotado'
                submit = soup.select_one('.product__submit__text')
                if submit and 'agotad' in submit.get_text(' ', strip=True).lower():
                    detalles['disponibilidad'] = 'Agotado'
                badges = [b.get_text(' ', strip=True) for b in soup.select('.badge')]
                titulo_det = detalles.get('nombre_completo', '')
                tipo_det = ' '.join(badges)
                es_libro = _es_libro_alakazam(url, titulo_det, tipo_det) or 'book' in titulo_det.lower()
                autor = _extraer_autor_libro(titulo_det, detalles.get('descripcion_corta', '') or '')
                if autor:
                    detalles['autores'] = autor

            # Nombre / precio / disponibilidad (International Magic - CakePHP)
            if 'internationalmagic.com' in url:
                h1s = soup.select('main h1, h1')
                titulo_det = ''
                for h in h1s:
                    t = h.get_text(' ', strip=True)
                    if t and t.lower() != 'international magic':
                        titulo_det = t
                        break
                if not titulo_det:
                    og = soup.find('meta', attrs={'property': 'og:title'})
                    titulo_det = (og.get('content') or '').strip() if og else ''
                if titulo_det:
                    detalles['nombre_completo'] = titulo_det
                price_el = soup.select_one('.product-info .product-price, .product-price')
                if price_el:
                    detalles['precio_detalle'] = _precio_international_magic(
                        price_el.get_text(' ', strip=True))
                stock_el = soup.select_one('.only-x-left, .stock, .out-of-stock')
                stock_txt = stock_el.get_text(' ', strip=True) if stock_el else ''
                low = stock_txt.lower()
                if any(x in low for x in ('out of stock', 'sold out', 'discontinued', 'agotado')):
                    detalles['disponibilidad'] = 'Agotado'
                elif stock_txt or soup.select_one('button.add-to-cart'):
                    detalles['disponibilidad'] = 'En stock'
                desc = soup.select_one('.product-description, #description, .description')
                if desc:
                    detalles['descripcion_corta'] = desc.get_text(' ', strip=True)[:500]
                tipo_det = (soup.select_one('.product-type').get_text(' ', strip=True)
                            if soup.select_one('.product-type') else '')
                es_libro = _es_libro_international_magic(url, titulo_det, tipo_det)
                autor = _extraer_autor_libro(titulo_det, detalles.get('descripcion_corta', '') or '') if (es_libro or ' by ' in titulo_det.lower()) else ''
                if autor:
                    detalles['autores'] = autor

            # Nombre / precio / disponibilidad (Vanishing Inc. - Next.js)
            if 'vanishingincmagic.co.uk' in url:
                for s in soup.select('script[type="application/ld+json"]'):
                    try:
                        ld = json.loads(s.string or '')
                    except Exception:
                        continue
                    if isinstance(ld, dict) and ld.get('@type') != 'Product':
                        continue
                    if isinstance(ld, dict) and ld.get('@type') == 'Product':
                        if ld.get('name'):
                            detalles['nombre_completo'] = ld['name']
                        offers = ld.get('offers') or {}
                        if isinstance(offers, list):
                            offers = offers[0] if offers else {}
                        if isinstance(offers, dict):
                            price = offers.get('price')
                            currency = (offers.get('priceCurrency') or 'GBP').upper()
                            if price is not None:
                                try:
                                    num = f"{float(price):.2f}".replace('.', ',')
                                    detalles['precio_detalle'] = (
                                        f"{num} €" if currency == 'EUR' else f"{num} £")
                                except Exception:
                                    detalles['precio_detalle'] = str(price)
                            avail = str(offers.get('availability', ''))
                            if 'InStock' in avail:
                                detalles['disponibilidad'] = 'En stock'
                            elif 'OutOfStock' in avail or 'SoldOut' in avail:
                                detalles['disponibilidad'] = 'Agotado'
                        brand = ld.get('brand') or {}
                        if isinstance(brand, dict) and brand.get('name'):
                            detalles['autores'] = brand['name']
                        desc = ld.get('description')
                        if desc and not detalles.get('descripcion_corta'):
                            detalles['descripcion_corta'] = str(desc)[:500]
                        break
                if not detalles.get('nombre_completo'):
                    h1 = soup.select_one('h1')
                    if h1:
                        detalles['nombre_completo'] = h1.get_text(' ', strip=True)
                titulo_det = detalles.get('nombre_completo', '')
                subtitulos = [e.get_text(' ', strip=True) for e in soup.select('.text-gray-500')]
                subtitulo_det = next(
                    (t for t in subtitulos if re.search(r'\bby\b', t) and 5 <= len(t) <= 120),
                    '')
                es_libro = (_es_libro_vanishing_inc(url, titulo_det, subtitulo_det)
                            or 'book' in titulo_det.lower())
                autor = _autor_vanishing_inc(subtitulo_det, titulo_det)
                if autor and (es_libro or ' by ' in (titulo_det + ' ' + subtitulo_det).lower()):
                    detalles['autores'] = autor

            # Nombre / precio / disponibilidad (MagiaCadabra - Shopify)
            if 'magiacadabra.com' in url:
                # JSON-LD (fiable en Shopify)
                for s in soup.select('script[type="application/ld+json"]'):
                    try:
                        ld = json.loads(s.string or '')
                    except Exception:
                        continue
                    if isinstance(ld, dict) and ld.get('@type') == 'Product':
                        if ld.get('name'):
                            detalles['nombre_completo'] = ld['name']
                        offers = ld.get('offers') or {}
                        if isinstance(offers, list):
                            offers = offers[0] if offers else {}
                        if isinstance(offers, dict):
                            price = offers.get('price')
                            currency = (offers.get('priceCurrency') or 'EUR').upper()
                            if price is not None:
                                try:
                                    num = f"{float(price):.2f}".replace('.', ',')
                                    detalles['precio_detalle'] = f"{num} €" if currency in ('EUR', '') else f"{num} {currency}"
                                except Exception:
                                    detalles['precio_detalle'] = str(price)
                            avail = str(offers.get('availability', ''))
                            if 'InStock' in avail:
                                detalles['disponibilidad'] = 'En stock'
                            elif 'OutOfStock' in avail:
                                detalles['disponibilidad'] = 'Agotado'
                        desc = ld.get('description')
                        if desc and not detalles.get('descripcion_corta'):
                            detalles['descripcion_corta'] = str(desc)[:500]
                        break
                if not detalles.get('nombre_completo'):
                    h1 = soup.select_one('h1')
                    if h1:
                        detalles['nombre_completo'] = h1.get_text(' ', strip=True)
                titulo_det = detalles.get('nombre_completo', '')
                es_libro = _es_libro_magiacadabra(url, titulo_det, '')
                # también detectar por descripción JSON-LD
                if not es_libro:
                    desc_txt = (detalles.get('descripcion_corta', '') or '').lower()
                    if 'libro' in desc_txt or 'páginas' in desc_txt:
                        es_libro = True
                if es_libro:
                    autor = _extraer_autor_libro(titulo_det, detalles.get('descripcion_corta', '') or '')
                    if autor:
                        detalles['autores'] = autor

            # Nombre / precio / disponibilidad (Selecciones Mágicas - PrestaShop 1.6)
            if 'seleccionesmagicas.com' in url:
                nombre_h1 = soup.select_one('h1[itemprop="name"], h1')
                if nombre_h1:
                    detalles['nombre_completo'] = nombre_h1.get_text(' ', strip=True)
                price_el = soup.select_one('#our_price_display, .our_price_display, .current-price span[itemprop="price"]')
                if price_el:
                    price_txt = price_el.get_text(' ', strip=True)
                    if price_txt:
                        detalles['precio_detalle'] = price_txt
                # stock: se fuerza En stock para Selecciones Mágicas (petición del usuario)
                detalles['disponibilidad'] = 'En stock'
                bread = soup.select('.breadcrumb a, .navigation_page a')
                if bread:
                    cats = [a.get_text(' ', strip=True) for a in bread if a.get_text(strip=True)]
                    cats = [c for c in cats if c.lower() not in ('inicio', 'home', 'nuestros productos de magia online')]
                    if cats:
                        detalles['categorias'] = ' > '.join(cats)
                desc = soup.select_one('#short_description_content, #idTab1, .product-description')
                if desc:
                    detalles['descripcion_corta'] = desc.get_text(' ', strip=True)[:500]
                titulo_det = detalles.get('nombre_completo', '')
                cats_txt = (detalles.get('categorias', '') or '').lower()
                es_libro = _es_libro_selecciones_magicas(url, titulo_det, cats_txt) or '/libros' in cats_txt
                if es_libro:
                    autor = _extraer_autor_libro(titulo_det, detalles.get('descripcion_corta', '') or '')
                    if autor:
                        detalles['autores'] = autor

            # Nombre / precio / disponibilidad (3 de Trébol - crear-tienda.es/InPage)
            if '3detrebol.com' in url:
                nombre_h1 = soup.select_one('h1')
                if nombre_h1:
                    detalles['nombre_completo'] = nombre_h1.get_text(' ', strip=True)
                body_txt = soup.get_text(' ', strip=True)
                m = re.search(r'(?:nuestro\s+precio\s*:?\s*)(\d+[\.,]\d{2})\s*€', body_txt, re.I)
                if m:
                    detalles['precio_detalle'] = m.group(1).replace('.', ',') + ' €'
                else:
                    m2 = re.search(r'(\d+[\.,]\d{2})\s*€', body_txt)
                    if m2:
                        detalles['precio_detalle'] = m2.group(1).replace('.', ',') + ' €'
                body_low = body_txt.lower()
                if 'en stock' in body_low or 'entrega inmediata' in body_low:
                    detalles['disponibilidad'] = 'En stock'
                elif 'ver disponibilidad' in body_low or 'agotado' in body_low or 'sin stock' in body_low:
                    detalles['disponibilidad'] = 'Agotado'
                desc = soup.select_one('.description, .product-description, #description, .popis, [class*="description"]')
                if desc:
                    detalles['descripcion_corta'] = desc.get_text(' ', strip=True)[:500]
                # meta description suele traer autor en esta plataforma
                meta_desc = soup.find('meta', attrs={'property': 'og:description'}) or soup.find('meta', attrs={'name': 'description'})
                meta_desc_txt = (meta_desc.get('content') or '').strip() if meta_desc and meta_desc.get('content') else ''
                titulo_det = detalles.get('nombre_completo', '')
                es_libro = _es_libro_3detrebol(url, titulo_det, '')
                if not es_libro:
                    texto_libro = ((detalles.get('descripcion_corta', '') or '') + ' ' + meta_desc_txt).lower()
                    if 'libro' in texto_libro[:200] or 'páginas' in texto_libro:
                        es_libro = True
                if es_libro:
                    texto_autor = (detalles.get('descripcion_corta', '') or '') + ' ' + meta_desc_txt
                    autor = _extraer_autor_libro(titulo_det, texto_autor)
                    if not autor:
                        autor = _extraer_autor_libro(meta_desc_txt[:200], texto_autor)
                    if autor:
                        detalles['autores'] = autor

            # Nombre / precio / disponibilidad (Tienda Trucos Magia - WooCommerce)
            if 'tiendatrucosmagia.com' in url:
                nombre_h1 = soup.select_one('h1.product_title, .product_title, h1')
                if nombre_h1:
                    detalles['nombre_completo'] = nombre_h1.get_text(' ', strip=True)
                price_el = soup.select_one('.summary p.price ins .amount bdi, .summary p.price .amount bdi, .summary p.price ins .amount, .summary p.price .amount, p.price ins .amount bdi, p.price .amount bdi')
                if price_el:
                    detalles['precio_detalle'] = price_el.get_text(' ', strip=True)
                stock_el = soup.select_one('.summary p.stock, p.stock, .stock')
                if stock_el:
                    detalles['disponibilidad'] = stock_el.get_text(' ', strip=True)
                bread = soup.select('.woocommerce-breadcrumb a')
                if bread:
                    cats = [a.get_text(' ', strip=True) for a in bread if a.get_text(strip=True)]
                    cats = [c for c in cats if c.lower() not in ('inicio', 'home')]
                    if cats:
                        detalles['categorias'] = ' > '.join(cats)
                titulo_det = detalles.get('nombre_completo', '')
                cats_txt = (detalles.get('categorias', '') or '').lower()
                es_libro = _es_libro_tiendatrucosmagia(url, titulo_det, cats_txt) or '/libros' in cats_txt
                if es_libro:
                    autor = _extraer_autor_libro(titulo_det, detalles.get('descripcion_corta', '') or '')
                    if autor:
                        detalles['autores'] = autor

            # Nombre / precio / disponibilidad (Magicus - WooCommerce)
            if 'magic.magicus.es' in url:
                nombre_h1 = soup.select_one('h1.product_title, .product_title, h1')
                if nombre_h1:
                    detalles['nombre_completo'] = nombre_h1.get_text(' ', strip=True)
                price_el = soup.select_one('.summary p.price ins .amount bdi, .summary p.price .amount bdi, .summary p.price ins .amount, .summary p.price .amount, p.price ins .amount bdi, p.price .amount bdi')
                if price_el:
                    detalles['precio_detalle'] = price_el.get_text(' ', strip=True)
                stock_el = soup.select_one('.summary p.stock, p.stock, .stock')
                if stock_el:
                    detalles['disponibilidad'] = stock_el.get_text(' ', strip=True)
                bread = soup.select('.woocommerce-breadcrumb a')
                if bread:
                    cats = [a.get_text(' ', strip=True) for a in bread if a.get_text(strip=True)]
                    cats = [c for c in cats if c.lower() not in ('inicio', 'home')]
                    if cats:
                        detalles['categorias'] = ' > '.join(cats)
                titulo_det = detalles.get('nombre_completo', '')
                cats_txt = (detalles.get('categorias', '') or '').lower()
                es_libro = _es_libro_magicus(url, titulo_det, cats_txt) or 'libro' in cats_txt
                if es_libro:
                    autor = _extraer_autor_libro(titulo_det, detalles.get('descripcion_corta', '') or '')
                    if autor:
                        detalles['autores'] = autor

            # Autor (solo libros, desde el caché de categoría Libros)
            if 'tiendalamagiadelsur.es' in url:
                import os
                cache_file = os.path.join(os.path.dirname(__file__), 'magia_del_sur_products_cache.json')
                if os.path.exists(cache_file):
                    try:
                        with open(cache_file, 'r', encoding='utf-8') as f:
                            for p in json.load(f):
                                if p.get('url') == url and p.get('es_libro') and p.get('autores'):
                                    detalles['autores'] = p['autores']
                                    break
                    except (OSError, json.JSONDecodeError):
                        pass

            # Autor desde la caché (tiendas con búsqueda propia por autor)
            if 'autores' not in detalles:
                import os
                for cache_name in ('magia_del_sur_products_cache.json',
                                    'magia_estudio_products_cache.json',
                                    'gimmick_and_co_products_cache.json',
                                    'closeupmagicshop_products_cache.json'):
                    cache_file = os.path.join(os.path.dirname(__file__), cache_name)
                    if os.path.exists(cache_file):
                        try:
                            with open(cache_file, 'r', encoding='utf-8') as f:
                                for p in json.load(f):
                                    if p.get('url') == url and p.get('es_libro') and p.get('autores'):
                                        detalles['autores'] = p['autores']
                                        break
                        except (OSError, json.JSONDecodeError):
                            pass

        elif 'gimmickandco.com' in url:
            # Autor desde la caché (solo libros)
            if 'autores' not in detalles:
                import os
                cache_file = os.path.join(os.path.dirname(__file__), 'gimmick_and_co_products_cache.json')
                if os.path.exists(cache_file):
                    try:
                        with open(cache_file, 'r', encoding='utf-8') as f:
                            for p in json.load(f):
                                if p.get('url') == url and p.get('es_libro') and p.get('autores'):
                                    detalles['autores'] = p['autores']
                                    break
                    except (OSError, json.JSONDecodeError):
                        pass

        elif 'magicaplanet.com' in url:
            # Título y autor (solo libros, cat 14)
            h1 = soup.find('h1')
            h1txt = h1.get_text(' ', strip=True) if h1 else ''
            if h1txt:
                detalles['nombre_completo'] = h1txt
            meta = soup.find('meta', attrs={'name': 'description'})
            meta_desc = meta.get('content', '') if meta else ''
            if meta_desc:
                detalles['descripcion_corta'] = meta_desc.strip()
            if _es_libro_magicaplanet(url):
                autor = _extraer_autor_magicaplanet(detalles.get('nombre_completo', ''), h1txt, meta_desc)
                if autor:
                    detalles['autores'] = autor

        elif 'closeupmagicshop.com' in url:
            # PrestaShop: autor desde caché (solo libros) o desde ficha
            if 'autores' not in detalles:
                import os
                cache_file = os.path.join(os.path.dirname(__file__), 'closeupmagicshop_products_cache.json')
                if os.path.exists(cache_file):
                    try:
                        with open(cache_file, 'r', encoding='utf-8') as f:
                            for p in json.load(f):
                                if p.get('url') == url and p.get('es_libro') and p.get('autores'):
                                    detalles['autores'] = p['autores']
                                    break
                    except (OSError, json.JSONDecodeError):
                        pass
            if 'autores' not in detalles:
                h1 = soup.find('h1')
                h1txt = h1.get_text(' ', strip=True) if h1 else ''
                desc_el = soup.select_one('.product-description-short, .product-description, #description')
                desc = desc_el.get_text(' ', strip=True) if desc_el else ''
                # solo si parece libro por categoría en caché no aplica; usamos heurística suave
                autor = _extraer_autor_libro(h1txt, desc)
                if autor and ('/libros' in url.lower() or 'libro' in h1txt.lower()):
                    detalles['autores'] = autor

        elif 'tiendamagia.com' in url:
            # PrestaShop (TiendaMagia) - ficha de producto
            nombre_h1 = soup.find('h1')
            if nombre_h1:
                detalles['nombre_completo'] = nombre_h1.get_text(' ', strip=True)

            for sel in ['.product-description-short', '#product-description-short']:
                el = soup.select_one(sel)
                if el:
                    txt = el.get_text(' ', strip=True)
                    if txt:
                        detalles['descripcion_corta'] = txt
                        break

            for sel in ['#description', '.product-description', '.product-information']:
                el = soup.select_one(sel)
                if el:
                    txt = el.get_text(' ', strip=True)
                    if txt:
                        detalles['descripcion_completa'] = txt[:1500] + '...' if len(txt) > 1500 else txt
                        break

            ref = soup.select_one('.product-reference span, [itemprop="sku"]')
            if ref:
                ref_txt = ref.get_text(' ', strip=True).replace('Referencia', '').replace(':', '').strip()
                if ref_txt:
                    detalles['sku'] = ref_txt

            breadcrumb = soup.select_one('nav.breadcrumb, ol.breadcrumb')
            if breadcrumb:
                cats = [a.get_text(' ', strip=True) for a in breadcrumb.find_all('a')]
                cats = [c for c in cats if c and c.lower() not in ('inicio', 'home')]
                if cats:
                    detalles['categorias'] = ' > '.join(cats)

            price_el = soup.select_one('.current-price .price, .product-price, .current-price')
            if price_el:
                detalles['precio_detalle'] = price_el.get_text(' ', strip=True)

            avail = soup.select_one('#product-availability, .product-availability')
            if avail:
                detalles['disponibilidad'] = avail.get_text(' ', strip=True)

            # Autor solo para libros
            titulo_det = detalles.get('nombre_completo', '')
            if _es_libro_tiendamagia(url, titulo_det):
                autor = _extraer_autor_libro(titulo_det, detalles.get('descripcion_corta', '') or detalles.get('descripcion_completa', ''))
                if autor:
                    detalles['autores'] = autor

        elif 'magilandia.es' in url:
            # PrestaShop (Magilandia) - ficha de producto
            nombre_h1 = soup.find('h1')
            if nombre_h1:
                detalles['nombre_completo'] = nombre_h1.get_text(' ', strip=True)

            for sel in ['.product-description-short', '#product-description-short']:
                el = soup.select_one(sel)
                if el:
                    txt = el.get_text(' ', strip=True)
                    if txt:
                        detalles['descripcion_corta'] = txt
                        break

            for sel in ['#description', '.product-description', '.product-information']:
                el = soup.select_one(sel)
                if el:
                    txt = el.get_text(' ', strip=True)
                    if txt:
                        detalles['descripcion_completa'] = txt[:1500] + '...' if len(txt) > 1500 else txt
                        break

            ref = soup.select_one('.product-reference span, [itemprop="sku"]')
            if ref:
                ref_txt = ref.get_text(' ', strip=True).replace('Referencia', '').replace(':', '').strip()
                if ref_txt:
                    detalles['sku'] = ref_txt

            breadcrumb = soup.select_one('nav.breadcrumb, ol.breadcrumb')
            if breadcrumb:
                cats = [a.get_text(' ', strip=True) for a in breadcrumb.find_all('a')]
                cats = [c for c in cats if c and c.lower() not in ('inicio', 'home')]
                if cats:
                    detalles['categorias'] = ' > '.join(cats)

            price_el = soup.select_one('.current-price .price, .product-price, .current-price')
            if price_el:
                detalles['precio_detalle'] = price_el.get_text(' ', strip=True)

            # Disponibilidad: preferir cantidad/stock real
            avail = None
            for sel in ['.product-quantities', '#product-availability', '.product-availability']:
                el = soup.select_one(sel)
                if el:
                    txt = el.get_text(' ', strip=True)
                    if txt:
                        avail = txt
                        break
            if avail:
                detalles['disponibilidad'] = avail

            # Autor solo para libros
            titulo_det = detalles.get('nombre_completo', '')
            es_libro = (_es_libro_magilandia(url, titulo_det)
                        or 'libro' in (detalles.get('categorias', '') or '').lower())
            if es_libro:
                autor = _extraer_autor_libro(titulo_det, detalles.get('descripcion_corta', '') or detalles.get('descripcion_completa', ''))
                if autor:
                    detalles['autores'] = autor

        elif 'tienda.asdemagia.com' in url:
            # Lógica PrestaShop
            # Nombre
            nombre_h1 = soup.find('h1', class_='h1')
            if nombre_h1: detalles['nombre_completo'] = nombre_h1.get_text(strip=True)

            # Descripción corta
            short_desc = soup.find('div', id=re.compile(r'product-description-short')) or soup.find('div', class_='product-description-short')
            if short_desc: detalles['descripcion_corta'] = short_desc.get_text(strip=True)

            # Autor (solo libros)
            titulo_det = detalles.get('nombre_completo', '')
            if _es_libro_as_de_magia(url, titulo_det):
                autor = _extraer_autor_as_de_magia(
                    titulo_det, detalles.get('descripcion_corta', ''))
                if autor:
                    detalles['autores'] = autor

            # Descripción completa
            full_desc = soup.find('div', class_='product-description') or soup.find('div', id='description')
            if full_desc:
                full_text = full_desc.get_text(strip=True, separator=' ')
                detalles['descripcion_completa'] = full_text[:1000] + '...' if len(full_text) > 1000 else full_text

            # Referencia
            ref_elem = soup.find('div', class_='product-reference')
            if ref_elem: detalles['sku'] = ref_elem.get_text(strip=True).replace('Referencia', '').strip()

            # Categorías
            breadcrumb = soup.find('nav', class_='breadcrumb')
            if breadcrumb:
                cats = [a.get_text(strip=True) for a in breadcrumb.find_all('a')]
                if len(cats) > 1: detalles['categorias'] = ' > '.join(cats[1:])

        elif 'magosartesanos.com' in url:
            # Lógica ShopFactory (magosartesanos.com)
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
                    detalles.get('nombre_completo', '') or '', url):
                detalles['autores'] = _extraer_autor_magos_artesanas(
                    detalles.get('nombre_completo', '') or '')

            if 'descripcion_completa' not in detalles:
                # Buscar descripción en contenedores típicos
                desc = soup.find('div', class_=re.compile(r'product.*description|description.*product', re.I))
                if desc: detalles['descripcion_completa'] = desc.get_text(strip=True)[:1000]

        elif 'gimmickandco.com' in url:
            # Lógica PrestaShop (Gimmick & Co.)
            h1 = soup.find('h1', class_='h1')
            if h1: detalles['nombre_completo'] = h1.get_text(strip=True)

            full_desc = soup.find('div', class_='product-description') or soup.find('div', id='description')
            if full_desc:
                full_text = full_desc.get_text(strip=True, separator=' ')
                detalles['descripcion_completa'] = full_text[:1000] + '...' if len(full_text) > 1000 else full_text

            ref_elem = soup.find('div', class_='product-reference')
            if ref_elem:
                ref_text = ref_elem.get_text(strip=True)
                detalles['sku'] = ref_text.replace('Referencia', '').strip() if 'Referencia' in ref_text else ref_text

            breadcrumb = soup.find('nav', class_='breadcrumb')
            if breadcrumb:
                cats = [a.get_text(strip=True) for a in breadcrumb.find_all('a')]
                if len(cats) > 1:
                    detalles['categorias'] = ' > '.join(cats[1:])

        elif 'lacasamagica.es' in url:
            # Lógica PrestaShop (La Casa Mágica)
            # Nombre
            h1 = soup.find('h1', class_='h1')
            if h1:
                detalles['nombre_completo'] = h1.get_text(strip=True)

            # Autor (inferido del título completo o descripción)
            short_desc_elem = soup.find('div', class_='product-short-desc')
            if h1:
                autor = _extraer_autor_casa_magica(
                    h1.get_text(' ', strip=True),
                    short_desc_elem.get_text(' ', strip=True) if short_desc_elem else '')
                if autor:
                    detalles['autores'] = autor

            # Descripción corta
            short_desc = soup.find('div', class_='product-short-desc')
            if short_desc: detalles['descripcion_corta'] = short_desc.get_text(strip=True)

            # Descripción completa
            full_desc = soup.find('div', class_='product-description') or soup.find('div', id='description')
            if full_desc:
                full_text = full_desc.get_text(strip=True, separator=' ')
                detalles['descripcion_completa'] = full_text[:1000] + '...' if len(full_text) > 1000 else full_text

            # Referencia / SKU
            ref_elem = soup.find('div', class_='product-reference')
            if ref_elem:
                ref_text = ref_elem.get_text(strip=True)
                detalles['sku'] = ref_text.replace('Referencia', '').strip() if 'Referencia' in ref_text else ref_text

            # Categorías (del breadcrumb)
            breadcrumb = soup.find('nav', class_='breadcrumb')
            if breadcrumb:
                cats = [a.get_text(strip=True) for a in breadcrumb.find_all('a')]
                if len(cats) > 1:
                    detalles['categorias'] = ' > '.join(cats[1:])

        elif 'librosdemagia.com' in url:
            # Lógica para Libros de Magia
            # Nombre (del breadcrumb)
            breadcrumb = soup.find('nav', class_='breadcrumb')
            if breadcrumb:
                links = breadcrumb.find_all('a')
                if len(links) >= 2:
                    detalles['nombre_completo'] = links[-1].get_text(strip=True)

            autor_elem = soup.select_one('[itemprop="author"]')
            if autor_elem:
                detalles['autores'] = autor_elem.get_text(' ', strip=True)

            # Descripción: está en el primer .product
            main_product = soup.select_one('.product')
            if main_product:
                text = main_product.get_text(separator=' ', strip=True)
                
                # Extraer información estructurada del libro
                # El texto incluye: título, autor, ISBN, precio, año, traducción, etc.
                import re as re_import
                
                # ISBN está presente como número de 13 dígitos
                isbn_match = re_import.search(r'\d{13}', text)
                if isbn_match:
                    detalles['sku'] = isbn_match.group()
                
                # Año de edición
                year_match = re_import.search(r'Año de Edición:\s*(\d{4})', text)
                if year_match:
                    detalles['año_edicion'] = year_match.group(1)
                
                # Traductor
                trad_match = re_import.search(r'Traducción:\s*([^\s]+)', text)
                if trad_match:
                    detalles['traductor'] = trad_match.group(1)
                
                # Tipo de libro/categoría (palabras clave al final)
                # Buscar palabras como: English, Cartomagia, Magia de Cerca, etc.
                keywords = re_import.findall(r'(English|Cartomagia|Magia de Cerca|Monedas|Astrología|Cartomagia|Ventilación)', text)
                if keywords:
                    detalles['categorias'] = ', '.join(keywords)
                
                # Formato (hardcover, tamaño)
                format_match = re_import.search(r'Binding:\s*(\w+),\s*Format:\s*([^,\s]+)', text)
                if format_match:
                    detalles['formato'] = format_match.group(1)
                    detalles['tamaño'] = format_match.group(2)
                
                # Descripción completa (parte final del texto, después de los datos técnicos)
                # Buscar después de "Descripción"
                desc_parts = text.split('Descripción', 1)
                if len(desc_parts) > 1:
                    desc_text = desc_parts[1].strip()
                    detalles['descripcion_completa'] = desc_text[:1000] + '...' if len(desc_text) > 1000 else desc_text


        elif 'caballodelmalo.com' in url:
            # Lógica para Caballo del Malo
            detalles = _detalles_caballo_del_malo(soup, detalles)

        # Fallbacks genéricos para campos que la tienda no rellenó
        if not detalles.get('imagen'):
            for sel, attr in [
                ('meta[property="og:image"]', 'content'),
                ('meta[name="og:image"]', 'content'),
                ('meta[property="twitter:image"]', 'content'),
                ('img.js-qv-product-cover', 'data-full-size-image-url'),
                ('img.js-qv-product-cover', 'src'),
                ('.woocommerce-product-gallery__image img', 'data-large_image'),
                ('.woocommerce-product-gallery__image img', 'data-src'),
                ('.woocommerce-product-gallery__image img', 'src'),
                ('.product-cover img', 'data-full-size-image-url'),
                ('.product-cover img', 'src'),
                ('#content-wrapper img.product-image', 'src'),
                ('article img[src*="product"]', 'src'),
            ]:
                el = soup.select_one(sel)
                if not el:
                    continue
                val = (el.get(attr) or '').strip()
                if not val or val.startswith('data:'):
                    continue
                if val.startswith('//'):
                    val = 'https:' + val
                elif val.startswith('/'):
                    val = urllib.parse.urljoin(url, val)
                if val.startswith('http'):
                    detalles['imagen'] = val
                    break

        if not detalles.get('titulo'):
            ogt = soup.select_one('meta[property="og:title"]')
            h1 = soup.find('h1')
            titulo = (ogt.get('content').strip() if ogt and ogt.get('content') else '') or (h1.get_text(' ', strip=True) if h1 else '')
            if titulo:
                detalles['titulo'] = titulo
        if not detalles.get('nombre_completo') and detalles.get('titulo'):
            detalles['nombre_completo'] = detalles['titulo']

        if not detalles.get('precio'):
            for sel in ['meta[property="product:price:amount"]', '[itemprop="price"]',
                        '.current-price .current-price-value', '.current-price .price',
                        '.product-price .current-price-value',
                        'p.price ins .amount bdi', 'p.price .amount bdi', '.price .amount',
                        '.product-price-and-shipping .price', '.product-price']:
                el = soup.select_one(sel)
                if not el:
                    continue
                val = (el.get('content') or el.get_text(' ', strip=True) or '').strip()
                if val:
                    if re.match(r'^\d+(?:\.\d{1,2})?$', val):
                        val = f"{float(val):.2f}".replace('.', ',') + ' €'
                    detalles['precio'] = val
                    break
            if not detalles.get('precio') and detalles.get('precio_detalle'):
                detalles['precio'] = detalles['precio_detalle']

        if not detalles.get('stock'):
            for sel in ['.product-quantities', '#product-availability', '.product-availability', 'p.stock', '.stock', '.availability']:
                el = soup.select_one(sel)
                if not el:
                    continue
                val = el.get_text(' ', strip=True)
                if val:
                    detalles['stock'] = val
                    break

        return detalles
    except Exception as e: return {'error': str(e)}


# Detalles para tiendas adicionales
def _detalles_caballo_del_malo(soup, detalles):
    """L?gica para Caballo del Malo (Divi + WooCommerce)."""
    # Nombre
    nombre_h1 = soup.find('h1')
    if nombre_h1:
        detalles['nombre_completo'] = nombre_h1.get_text(strip=True)

    # Descripci?n: tabs de Divi (et_pb_wc_tabs), primer tab = Descripci?n
    tabs = soup.find('div', class_=lambda x: x and 'et_pb_wc_tabs' in x)
    if tabs:
        tab_contents = tabs.select('.et_pb_tab_content')
        if tab_contents:
            full_text = tab_contents[0].get_text(' ', strip=True)
            detalles['descripcion_completa'] = full_text[:1500] + '...' if len(full_text) > 1500 else full_text

        # Atributos del producto (tab "Informaci?n adicional")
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

    # Fallback: descripci?n WooCommerce est?ndar
    if 'descripcion_completa' not in detalles:
        desc_tab = soup.find('div', id='tab-description')
        if desc_tab:
            full_text = desc_tab.get_text(' ', strip=True)
            detalles['descripcion_completa'] = full_text[:1500] + '...' if len(full_text) > 1500 else full_text

    # Descripci?n corta del JSON-LD (si existe)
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

    # Categor?as: clases product_cat-* en el listado/detalle del producto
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
