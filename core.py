import io
import json
import os
import re
import time
import urllib.request
from difflib import SequenceMatcher
from scraper import _normalizar

GBP_A_EUR_DEFECTO = 1.15
GBP_AUTO_TTL = 6 * 60 * 60
TIPOS_PRODUCTO = ["Todos", "Libro", "Vídeo/DVD", "Descarga digital", "Accesorio/Truco"]
ORDENES = ["Precio (menor a mayor)", "Precio (mayor a menor)", "Mejor precio por tienda", "Nombre (A-Z)", "Tienda"]
VISTAS = ["Agrupada por producto"]

# cache simple en memoria para tipo de cambio
_gbp_cache = {"ts": 0.0, "rate": None, "fuente": None}


def obtener_gbp_auto():
    """Obtiene tipo GBP->EUR automático (cacheado). Devuelve (rate, fuente) o (None, msg)."""
    now = time.time()
    if _gbp_cache.get('rate') and (now - float(_gbp_cache.get('ts', 0) or 0)) < GBP_AUTO_TTL:
        return float(_gbp_cache['rate']), _gbp_cache.get('fuente', 'auto')
    for url, parser in [
        ('https://api.frankfurter.app/latest?from=GBP&to=EUR',
         lambda d: (d.get('rates') or {}).get('EUR')),
        ('https://open.er-api.com/v6/latest/GBP',
         lambda d: (d.get('rates') or {}).get('EUR')),
    ]:
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'MagicSearch/1.0'})
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = json.loads(resp.read().decode('utf-8', errors='ignore'))
            rate = parser(data)
            if rate and float(rate) > 0:
                rate = float(rate)
                _gbp_cache.update({'ts': now, 'rate': rate, 'fuente': url.split('/')[2]})
                return rate, url.split('/')[2]
        except Exception:
            continue
    if _gbp_cache.get('rate'):
        return float(_gbp_cache['rate']), 'caché anterior'
    return None, 'sin conexión'


def gbp_a_eur(modo='auto', manual=None):
    try:
        manual_v = float(GBP_A_EUR_DEFECTO if manual is None else manual)
    except Exception:
        manual_v = GBP_A_EUR_DEFECTO
    if manual_v <= 0:
        manual_v = GBP_A_EUR_DEFECTO
    if modo == 'manual':
        return manual_v, 'manual'
    rate, fuente = obtener_gbp_auto()
    if rate and rate > 0:
        return float(rate), fuente
    return manual_v, 'respaldo manual'


def formatear_precio_display(precio):
    """Normaliza el precio para mostrar decimales con coma."""
    p = (precio or '').strip()
    if not p or p.lower() == 'consultar':
        return p or 'Consultar'
    # Convierte separador decimal punto -> coma (12.34 -> 12,34, $44.00 USD -> $44,00 USD).
    p = re.sub(r'(\d+)\.(\d{2})(?!\d)', r'\1,\2', p)
    return p


def precio_num(precio, gbp_rate=None):
    if not precio:
        return None
    txt = str(precio).strip().lower()
    if any(x in txt for x in ['consultar', 'no disponible', 'agotado', 'nd']):
        return None
    m = re.search(r'(\d[\d\.,]*)', txt)
    if not m:
        return None
    num = m.group(1)
    if ',' in num and '.' in num:
        if num.rfind(',') > num.rfind('.'):
            num = num.replace('.', '').replace(',', '.')
        else:
            num = num.replace(',', '')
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
    try:
        valor = float(num)
        if '£' in txt or 'gbp' in txt:
            rate = GBP_A_EUR_DEFECTO if gbp_rate is None else float(gbp_rate)
            valor *= rate
        return valor
    except Exception:
        return None


def precio_eur_aprox(precio, gbp_rate=None):
    txt = str(precio or '').strip().lower()
    if not ('£' in txt or 'gbp' in txt):
        return ''
    n = precio_num(precio, gbp_rate)
    if n is None:
        return ''
    return f"≈ {n:.2f}".replace('.', ',') + ' €'


def es_en_stock(prod):
    if prod.get('en_stock') is False:
        return False
    stock_txt = str(prod.get('stock') or '').strip().lower()
    if any(x in stock_txt for x in ['agotado', 'sin stock', 'out of stock', 'no disponible', 'preventa', 'pre-order', 'preorder']):
        return False
    if prod.get('en_stock') is True:
        return True
    return True


def tipo_producto(producto):
    nombre = (producto.get('titulo_completo') or producto.get('nombre') or '').lower()
    url = (producto.get('url') or '').lower()
    texto = f"{nombre} {url}"
    es_libro = bool(producto.get('es_libro'))
    es_digital = bool(re.search(r'\b(pdf|ebook|e-book|descarga|download|video download|instant download)\b', texto))
    es_video = bool(re.search(r'\b(dvd|video|streaming|blu-?ray)\b', texto))
    if es_libro:
        return 'Libro'
    if es_digital and not es_video:
        return 'Descarga digital'
    if es_video or ('descarga' in texto and 'video' in texto):
        return 'Vídeo/DVD'
    return 'Accesorio/Truco'


def fav_key(prod):
    return (str(prod.get('tienda','')) + '||' + str(prod.get('url') or prod.get('nombre',''))).strip().lower()


def filtrar_productos(productos, tiendas, solo_stock=False, precio_min=0.0, precio_max=0.0, tipo='Todos', ocultar_sin_precio=False, solo_favoritos=False, favoritos=None, gbp_rate=None):
    tiendas_set = set(tiendas or [])
    try:
        pmin = float(precio_min or 0.0)
    except Exception:
        pmin = 0.0
    try:
        pmax = float(precio_max or 0.0)
    except Exception:
        pmax = 0.0
    favs = set(favoritos or [])
    filtrados = []
    for prod in productos:
        if prod.get('tienda') not in tiendas_set:
            continue
        if solo_stock and not es_en_stock(prod):
            continue
        if tipo and tipo != 'Todos' and tipo_producto(prod) != tipo:
            continue
        if ocultar_sin_precio and precio_num(prod.get('precio'), gbp_rate) is None:
            continue
        if solo_favoritos and fav_key(prod) not in favs:
            continue
        if pmin > 0 or pmax > 0:
            n = precio_num(prod.get('precio'), gbp_rate)
            if n is None:
                continue
            if pmin > 0 and n < pmin:
                continue
            if pmax > 0 and n > pmax:
                continue
        p = dict(prod)
        p['precio'] = formatear_precio_display(p.get('precio', ''))
        filtrados.append(p)
    return filtrados


def clave_precio_dedupe(precio, gbp_rate=None):
    n = precio_num(precio, gbp_rate)
    if n is None:
        return (precio or '').strip().lower()
    return f"{n:.2f}"


def deduplicar_ofertas(productos, gbp_rate=None):
    vistos = set()
    unicos = []
    for p in productos:
        tienda = (p.get('tienda') or '').strip().lower()
        nombre = _normalizar(p.get('nombre') or '')
        nombre = re.sub(r'[^a-z0-9]+', ' ', nombre).strip()
        key = (tienda, nombre, clave_precio_dedupe(p.get('precio'), gbp_rate))
        if key in vistos:
            continue
        vistos.add(key)
        unicos.append(p)
    return unicos


def ordenar_productos(productos, orden, gbp_rate=None):
    items = list(productos)
    if orden == "Precio (menor a mayor)":
        items.sort(key=lambda p: (precio_num(p.get('precio'), gbp_rate) is None,
                                  precio_num(p.get('precio'), gbp_rate) if precio_num(p.get('precio'), gbp_rate) is not None else 10**9,
                                  (p.get('nombre') or '').lower()))
    elif orden == "Precio (mayor a menor)":
        items.sort(key=lambda p: (precio_num(p.get('precio'), gbp_rate) is None,
                                  -(precio_num(p.get('precio'), gbp_rate) if precio_num(p.get('precio'), gbp_rate) is not None else -10**9),
                                  (p.get('nombre') or '').lower()))
    elif orden == "Mejor precio por tienda":
        # Real dedupe: primero deduplicar por (tienda, nombre normalizado) quedándose
        # con la variante más barata de cada producto en cada tienda.
        # Luego, para cada tienda, elegir su producto más barato y ordenar tiendas por ese precio.
        from scraper import _normalizar
        import re as _re2
        
        # Paso 1: dedupe por tienda + nombre normalizado (mantener precio más bajo)
        vistos = {}
        deduped = []
        for p in items:
            tienda = (p.get('tienda') or '').strip()
            if not tienda:
                continue
            nombre = _normalizar(p.get('nombre') or '')
            nombre = _re2.sub(r'[^a-z0-9]+', ' ', nombre).strip()
            precio = precio_num(p.get('precio'), gbp_rate)
            if precio is None:
                # Productos sin precio: mantenerlos pero no participan en el ranking
                deduped.append(p)
                continue
            key = (tienda.lower(), nombre)
            if key not in vistos or precio < vistos[key][0]:
                vistos[key] = (precio, p)
        
        # Añadir los productos deduplicados con precio
        for precio, p in vistos.values():
            deduped.append(p)
        
        # Paso 2: para cada tienda, encontrar su producto más barato
        mejor_por_tienda = {}
        for p in deduped:
            tienda = (p.get('tienda') or '').strip()
            if not tienda:
                continue
            precio = precio_num(p.get('precio'), gbp_rate)
            if precio is None:
                continue
            if tienda not in mejor_por_tienda or precio < mejor_por_tienda[tienda][0]:
                mejor_por_tienda[tienda] = (precio, p)
        
        # Ordenar las mejores ofertas por precio ascendente
        mejores = [v[1] for v in sorted(mejor_por_tienda.values(), key=lambda x: x[0])]
        
        # Añadir el resto (productos sin precio o tiendas ya representadas) al final
        tiendas_representadas = set(mejor_por_tienda.keys())
        resto = [p for p in deduped 
                 if (p.get('tienda') or '').strip() not in tiendas_representadas 
                 or precio_num(p.get('precio'), gbp_rate) is None]
        resto.sort(key=lambda p: ((p.get('tienda') or '').lower(), (p.get('nombre') or '').lower()))
        return mejores + resto
    elif orden == "Tienda":
        items.sort(key=lambda p: ((p.get('tienda') or '').lower(), (p.get('nombre') or '').lower()))
    else:
        items.sort(key=lambda p: (p.get('nombre') or '').lower())
    return items


def filas_exportacion(productos, gbp_rate=None):
    filas = []
    for p in productos:
        stock = p.get('stock', 'Desconocido')
        en_stock = p.get('en_stock')
        if en_stock is True:
            disponible = 'Sí'
        elif en_stock is False:
            disponible = 'No'
        else:
            disponible = ''
        filas.append({
            'Producto': p.get('nombre', ''),
            'Tienda': p.get('tienda', ''),
            'País': p.get('pais', ''),
            'Precio': p.get('precio', ''),
            'Precio aprox. EUR': precio_eur_aprox(p.get('precio', ''), gbp_rate),
            'Stock': stock,
            'Disponible': disponible,
            'Autor': p.get('autores', ''),
            'Enlace': p.get('url', ''),
        })
    return filas


def exportar_csv(productos, gbp_rate=None):
    import csv
    salida = io.StringIO()
    filas = filas_exportacion(productos, gbp_rate)
    campos = ['Producto', 'Tienda', 'País', 'Precio', 'Precio aprox. EUR', 'Stock', 'Disponible', 'Autor', 'Enlace']
    writer = csv.DictWriter(salida, fieldnames=campos, extrasaction='ignore')
    writer.writeheader()
    writer.writerows(filas)
    return ('\ufeff' + salida.getvalue()).encode('utf-8')


def exportar_json(productos, gbp_rate=None):
    filas = filas_exportacion(productos, gbp_rate)
    return json.dumps(filas, ensure_ascii=False, indent=2).encode('utf-8')


def exportar_excel(productos, gbp_rate=None):
    import pandas as pd
    filas = filas_exportacion(productos, gbp_rate)
    df = pd.DataFrame(filas, columns=['Producto', 'Tienda', 'País', 'Precio', 'Precio aprox. EUR', 'Stock', 'Disponible', 'Autor', 'Enlace'])
    salida = io.BytesIO()
    with pd.ExcelWriter(salida, engine='openpyxl') as writer:
        df.to_excel(writer, index=False, sheet_name='Resultados')
        hoja = writer.sheets['Resultados']
        anchos = {'A': 45, 'B': 20, 'C': 12, 'D': 12, 'E': 16, 'F': 18, 'G': 12, 'H': 30, 'I': 60}
        for col, ancho in anchos.items():
            hoja.column_dimensions[col].width = ancho
    return salida.getvalue()


# --- Agrupación ---

_PALABRAS_COMUNES = frozenset({
    'de', 'del', 'la', 'las', 'el', 'los', 'en', 'y', 'e', 'a', 'al', 'por', 'para',
    'con', 'sin', 'o', 'u', 'un', 'una', 'unos', 'unas', 'su', 'sus', 'que', 'vol',
    'i', 'ii', 'iii', 'the', 'of', 'by', 'and', 'to', 'for', 'with', 'from',
    'magic', 'magia', 'trick', 'tricks', 'truco', 'trucos', 'effect', 'effects',
})

_PALABRAS_ENVASE = frozenset({
    'dvd', 'dvds', 'emc', 'video', 'download', 'descarga', 'pdf',
    'ebook', 'digital', 'libro', 'libros', 'edicion',
    'edition', 'limitada', 'coleccion', 'essential', 'collection', 'instrucciones',
})

_CANONICO_FRASES = [
    ('out of this world', 'fuera de este mundo'),
    ('ootw', 'fuera de este mundo'),
    ('ambitious card', 'carta ambiciosa'),
    ('three card monte', 'monte tres cartas'),
    ('ace assembly', 'asamblea ases'),
    ('card to number', 'carta numero'),
    ('cards to number', 'carta numero'),
    ('magicians wife', 'mujer mago'),
]

_CANONICO_TOKEN = {
    'deck': 'baraja', 'decks': 'baraja', 'barajas': 'baraja',
    'coin': 'moneda', 'coins': 'moneda', 'monedas': 'moneda',
    'book': 'libro', 'books': 'libro', 'libros': 'libro',
    'rope': 'cuerda', 'ropes': 'cuerda', 'cuerdas': 'cuerda',
    'ring': 'anillo', 'rings': 'anillo', 'anillos': 'anillo',
    'ball': 'pelota', 'balls': 'pelota', 'pelotas': 'pelota', 'bola': 'pelota', 'bolas': 'pelota',
    'silk': 'panuelo', 'silks': 'panuelo', 'panuelos': 'panuelo', 'panuelo': 'panuelo',
    'cup': 'copa', 'cups': 'copa', 'copas': 'copa',
    'download': 'descarga', 'downloads': 'descarga', 'descargas': 'descarga',
    'rubber': 'goma', 'rubberband': 'goma', 'gomas': 'goma', 'elastico': 'goma', 'elasticos': 'goma', 'elasticas': 'goma',
    'bill': 'billete', 'bills': 'billete', 'banknote': 'billete', 'billetes': 'billete', 'note': 'billete',
    'wand': 'varita', 'wands': 'varita', 'varitas': 'varita',
    'glove': 'guante', 'gloves': 'guante', 'guantes': 'guante',
    'bag': 'bolsa', 'bags': 'bolsa', 'bolsas': 'bolsa',
    'case': 'caja', 'cases': 'caja', 'box': 'caja', 'boxes': 'caja', 'cajas': 'caja',
    'routine': 'rutina', 'routines': 'rutina', 'rutinas': 'rutina',
    'prediction': 'prediccion', 'predictions': 'prediccion', 'predicciones': 'prediccion',
    'vanish': 'desaparicion', 'vanishing': 'desaparicion', 'disappear': 'desaparicion',
    'appearance': 'aparicion', 'appear': 'aparicion', 'production': 'aparicion',
    'levitation': 'levitacion', 'levitate': 'levitacion', 'floating': 'levitacion', 'float': 'levitacion',
    'change': 'cambio', 'changes': 'cambio', 'cambios': 'cambio', 'transformation': 'cambio',
}

_PALABRAS_VARIANTE = frozenset({
    'rojo', 'roja', 'rojos', 'rojas', 'azul', 'azules', 'verde', 'verdes',
    'negro', 'negra', 'blanco', 'blanca', 'dorado', 'dorada', 'plateado',
    'plateada', 'amarillo', 'amarilla', 'rosa', 'morado', 'lila', 'naranja',
    'gris', 'dollar', 'dolar', 'dolares', 'euro', 'euros', 'junior', 'standard',
    'mini', 'micro', 'jumbo', 'grande', 'pequeno', 'mediano',
    'seda', 'madera', 'plastico', 'metal', 'acrilico', 'aluminio', 'laton', 'cobre', 'cuero', 'tela', 'unidad',
    'unidades', 'par', 'pares', 'docena', 'dozen', 'cm', 'mm', 'pulgadas',
    'poker', 'salon', 'index', 'indice', 'fan', 'metal', 'plastico', 'madera',
    'cuero', 'seda', 'papel', 'gel',
    'pack', 'kit', 'combo', 'bundle', 'lote', 'set',
    'ingles', 'english', 'castellano', 'espanol', 'spanish', 'frances', 'french',
})

def _variantes_distintas(u, v):
    """True si ambos cores declaran variantes incompatibles (p. ej. Rojo vs 1/2 Dollar)."""
    var_u = {w for w in u if w in _PALABRAS_VARIANTE or w.isdigit()}
    var_v = {w for w in v if w in _PALABRAS_VARIANTE or w.isdigit()}
    return bool(var_u and var_v and not (var_u & var_v))

def _secuencias_autor(productos):
    """Extrae secuencias de tokens de autor y apellidos a ignorar en los títulos."""
    import re as _re
    from scraper import _normalizar

    def _tokens(texto):
        return [w for w in (_re.sub(r'[^a-z0-9]', '', t)
                            for t in _normalizar(texto or '').split()) if w]

    secuencias = set()
    apellidos = set()
    for prod in productos:
        for parte in _re.split(r'\s*(?:,|;|\s+y\s+|\s*&\s*)\s*', prod.get('autores') or ''):
            toks = _tokens(parte)
            if len(toks) >= 2:
                secuencias.add(tuple(toks))
                apellidos.add(toks[-1])

    # Aprende coautores que aparecen junto a un autor conocido en los títulos
    base = sorted(secuencias, key=len, reverse=True)
    aprendidas = []
    for prod in productos:
        toks = _tokens(prod.get('titulo_completo') or prod.get('nombre', ''))
        for seq in base:
            for i in range(len(toks) - len(seq) + 1):
                if tuple(toks[i:i + len(seq)]) != seq:
                    continue
                # "Ricardo Sánchez y Miguel Ángel Gea"
                for k in (2, 3):
                    if i - k - 1 >= 0 and toks[i - k - 1] in ('y', '&'):
                        cand = [w for w in toks[i - k:i] if w not in _PALABRAS_COMUNES]
                        if len(cand) >= 2:
                            aprendidas.append(tuple(cand))
                # "Miguel Ángel Gea y Ricardo Sánchez"
                j = i + len(seq)
                if j < len(toks) and toks[j] in ('y', '&'):
                    crudos = []
                    for w in toks[j + 1:j + 6]:
                        if w in _PALABRAS_ENVASE or w in ('libro', 'dvd', 'curso', 'video', 'vol'):
                            break
                        crudos.append(w)
                    cand = [w for w in crudos if w not in _PALABRAS_COMUNES]
                    if len(cand) >= 2:
                        aprendidas.append(tuple(crudos))
                        aprendidas.append(tuple(cand))
    for seq in aprendidas:
        secuencias.add(seq)
        apellidos.add(seq[-1])
    return sorted(secuencias, key=len, reverse=True), apellidos

def _quitar_secuencia(tokens, seq):
    """Elimina todas las apariciones contiguas de una secuencia de tokens."""
    resultado = list(tokens)
    n = len(seq)
    i = 0
    while i <= len(resultado) - n:
        if tuple(resultado[i:i + n]) == seq:
            del resultado[i:i + n]
        else:
            i += 1
    return resultado

def _core_producto(producto, secuencias_autor, apellidos):
    """Devuelve (tokens significativos, formato) del título, sin autores ni adornos."""
    import re as _re
    from scraper import _normalizar

    titulo = producto.get('titulo_completo') or producto.get('nombre', '') or ''
    texto = _normalizar(titulo)
    titulo_norm = _re.sub(r'[^a-z0-9]+', ' ', texto).strip()
    # Canonicaliza frases conocidas antes de tokenizar
    for frase, canon in _CANONICO_FRASES:
        if frase in texto:
            texto = texto.replace(frase, canon)
    # "ESSENCE (4 DVD)" -> "essence dvd"
    texto = _re.sub(r'\b\d{1,2}\s+(dvd|dvds)\b', r'\1', texto)

    formato = None
    es_digital = bool(_re.search(r'\b(pdf|e-?book|ebook|librodescarga)\b', texto) or
                      _re.search(r'\b(descarga|download)\b', texto))
    if _re.search(r'\b(dvd|dvds|video|streaming)\b', texto) or _re.search(r'\b(descarga|download)\s+video\b', texto) or _re.search(r'\bvideo\s+(descarga|download)\b', texto):
        formato = 'video'
    elif _re.match(r'^\s*curso\b', texto) or _re.search(r'\bcurso\s+online\b', texto):
        formato = 'curso'
    elif _re.search(r'\b(pdf|e-?book|ebook)\b', texto):
        formato = 'digital'
    elif producto.get('es_libro') and es_digital:
        formato = 'digital'
    elif _re.search(r'\s*[-–—,(]?\s*(libro)\s*[)\.]?\s*$', texto):
        formato = 'libro'
    elif producto.get('es_libro'):
        formato = 'libro'
    elif es_digital:
        # Descargas sin indicador claro: en magia suelen ser video/tutorial.
        formato = 'video'

    # Quita prefijos/sufijos de formato y edición que varían según la tienda
    texto = _re.sub(r'^\s*curso\s*[:\-–]\s*', '', texto)
    texto = _re.sub(
        r'\s*[-–—,(]?\s*(libro|librodescarga|descarga|pdf|e-?book|curso\s+online|'
        r'castellano|espanol)\s*[)\.]?\s*$', '', texto)
    texto = _re.sub(r'\bvol\.?\s*(i|ii|iii|1|2|3)\b', '', texto)
    tokens = _re.sub(r'[^a-z0-9]+', ' ', texto).strip().split()
    # Normaliza números escritos para comparar "20 años" vs "veinte años"
    _num_palabras = {
        'uno': '1', 'una': '1', 'dos': '2', 'tres': '3', 'cuatro': '4',
        'cinco': '5', 'seis': '6', 'siete': '7', 'ocho': '8', 'nueve': '9',
        'diez': '10', 'once': '11', 'doce': '12', 'veinte': '20',
    }
    tokens = [_num_palabras.get(t, t) for t in tokens]

    for seq in secuencias_autor:
        tokens = _quitar_secuencia(tokens, seq)
    tokens = [w for w in tokens
              if w not in apellidos and w not in _PALABRAS_COMUNES
              and w not in _PALABRAS_ENVASE and (len(w) >= 2 or w.isdigit())]
    # Canonicaliza ES/EN para que el mismo producto se agrupe entre tiendas.
    tokens = [_CANONICO_TOKEN.get(w, w) for w in tokens]
    return tokens, formato, titulo_norm

_PALABRAS_VARIANTE = frozenset({
    'rojo', 'roja', 'rojos', 'rojas', 'azul', 'azules', 'verde', 'verdes',
    'negro', 'negra', 'blanco', 'blanca', 'dorado', 'dorada', 'plateado',
    'plateada', 'amarillo', 'amarilla', 'rosa', 'morado', 'lila', 'naranja',
    'gris', 'dollar', 'dolar', 'dolares', 'euro', 'euros', 'junior', 'standard',
    'mini', 'micro', 'jumbo', 'grande', 'pequeno', 'mediano', 'unidad',
    'unidades', 'par', 'pares', 'docena', 'dozen', 'cm', 'mm', 'pulgadas',
    'poker', 'salon', 'index', 'indice', 'fan', 'metal', 'plastico', 'madera',
    'cuero', 'seda', 'papel', 'gel',
    'pack', 'kit', 'combo', 'bundle', 'lote', 'set',
    'ingles', 'english', 'castellano', 'espanol', 'spanish', 'frances', 'french',
})

def _variantes_distintas(u, v):
    """True si ambos cores declaran variantes incompatibles (p. ej. Rojo vs 1/2 Dollar)."""
    var_u = {w for w in u if w in _PALABRAS_VARIANTE or w.isdigit()}
    var_v = {w for w in v if w in _PALABRAS_VARIANTE or w.isdigit()}
    return bool(var_u and var_v and not (var_u & var_v))

def _tokens_similares(a, b):
    """Tolerancia a pequeñas variantes ortográficas (p. ej. sandwich3es / sandwich3s)."""
    from difflib import SequenceMatcher

    if a == b:
        return True
    if len(a) < 6 or len(b) < 6 or a.isdigit() or b.isdigit():
        return False
    return SequenceMatcher(None, a, b).ratio() >= 0.85

def _parejas_similares(u, v):
    """Empareja tokens de dos cores permitiendo variantes ortográficas leves."""
    from difflib import SequenceMatcher

    parejas = 0
    usados = set()
    for a in sorted(u, key=len, reverse=True):
        mejor = None
        mejor_ratio = 0
        for j, b in enumerate(v):
            if j in usados:
                continue
            ratio = (1.0 if a == b else
                     SequenceMatcher(None, a, b).ratio()
                     if (len(a) >= 6 and len(b) >= 6 and not a.isdigit() and not b.isdigit())
                     else 0.0)
            if ratio >= 0.85 and ratio > mejor_ratio:
                mejor, mejor_ratio = j, ratio
        if mejor is not None:
            usados.add(mejor)
            parejas += 1
    return parejas

def _cores_compatibles(tokens_a, formato_a, tokens_b, formato_b):
    """Decide si dos cores representan el mismo producto (criterio conservador)."""
    if formato_a and formato_b and formato_a != formato_b:
        return False
    u, v = set(tokens_a), set(tokens_b)
    if _variantes_distintas(u, v):
        return False
    if len(u) == 1 and len(v) == 1:
        return _tokens_similares(next(iter(u)), next(iter(v)))
    parejas = _parejas_similares(u, v)
    if parejas == 0:
        return False
    jaccard = parejas / (len(u) + len(v) - parejas)
    if jaccard >= 0.65:
        # Subconjunto puro: evitar fusionar "pañuelo" con "pañuelo de seda".
        menor, mayor = (u, v) if len(u) <= len(v) else (v, u)
        if parejas == len(menor) and len(menor) < len(mayor):
            ratio = len(menor) / max(1, len(mayor))
            if not (len(menor) >= 4 or ratio >= 0.85):
                return False
        return True
    # Subtítulos: solo si la parte común es suficientemente específica.
    menor, mayor = (u, v) if len(u) <= len(v) else (v, u)
    if len(menor) >= 3 and parejas >= len(menor):
        ratio = len(menor) / len(mayor)
        # Evita fusionar variantes distintas (p. ej. "pañuelo" vs "pañuelo de seda")
        if len(menor) >= 4 or ratio >= 0.85:
            return True
    return False

def _titulos_compatibles(tokens_a, formato_a, tit_a, tokens_b, formato_b, tit_b):
    """Acepta coincidencia de núcleo o que un título sea prefijo del otro."""
    if _variantes_distintas(set(tokens_a), set(tokens_b)):
        return False
    if _cores_compatibles(tokens_a, formato_a, tokens_b, formato_b):
        return True
    if formato_a and formato_b and formato_a != formato_b:
        return False
    if not tit_a or not tit_b:
        return False
    # Fallback: diferencias solo de espacios/puntuación (ej. "josequesoyyo" vs "jose quesoyyo")
    ca = tit_a.replace(' ', '')
    cb = tit_b.replace(' ', '')
    if len(ca) >= 12 and ca == cb:
        return True
    corto, largo = (tit_a, tit_b) if len(tit_a) <= len(tit_b) else (tit_b, tit_a)
    if not largo.startswith(corto + ' '):
        return False
    palabras = corto.split()
    if len(palabras) >= 4 and len(corto) >= 20:
        u, v = set(tokens_a), set(tokens_b)
        menor, mayor = (u, v) if len(u) <= len(v) else (v, u)
        ratio = len(menor) / max(1, len(mayor))
        if len(menor) >= 4 or ratio >= 0.85:
            return True
        # Prefijo literal claro (título truncado en listado, ej. "Percepción en forma de...")
        if len(palabras) >= 4 and len(corto) >= 18:
            return True
    # Títulos cortos (ej. "La Única Reina"): solo si el núcleo corto es subconjunto
    u, v = set(tokens_a), set(tokens_b)
    menor, mayor = (u, v) if len(u) <= len(v) else (v, u)
    if len(palabras) >= 3 and len(corto) >= 12 and menor and menor <= mayor:
        ratio = len(menor) / max(1, len(mayor))
        if len(menor) >= 4 or ratio >= 0.85:
            return True
    return False

def _prefijo_comun(a, b):
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    return a[:i].rstrip()

def agrupar_productos(productos, contexto=None, gbp_rate=None):
    """Agrupa ofertas del mismo producto; dentro de cada grupo, ordena por precio."""
    secuencias, apellidos = _secuencias_autor(contexto or productos)
    clusters = []  # cada uno: shared, prefijo, formato, items, cores
    for prod in productos:
        tokens, formato, titulo_norm = _core_producto(prod, secuencias, apellidos)
        tienda = prod.get('tienda', '')
        coincidencias_clusters = []
        for cl in clusters:
            if formato and cl['formato'] and formato != cl['formato']:
                continue
            # Variantes distintas de la misma tienda no se agrupan entre sí
            mismas = [cl['cores'][id(p)] for p in cl['items'] if p.get('tienda', '') == tienda]
            if mismas and not any(set(tokens) == c for c in mismas):
                continue
            compatible = _titulos_compatibles(tokens, formato, titulo_norm,
                                              sorted(cl['shared']), cl['formato'], cl['prefijo'])
            if not compatible:
                # Fallback: el shared pudo empobrecerse por un título incompleto;
                # aceptar si encaja con algún miembro real del grupo.
                from scraper import _normalizar as _norm
                import re as _re2
                for p_exist in cl['items']:
                    c_exist = cl['cores'][id(p_exist)]
                    t_exist = _re2.sub(r'[^a-z0-9]+', ' ',
                                       _norm(p_exist.get('titulo_completo') or p_exist.get('nombre', ''))).strip()
                    if _titulos_compatibles(tokens, formato, titulo_norm,
                                            sorted(c_exist), cl['formato'], t_exist):
                        compatible = True
                        break
            if compatible:
                coincidencias = len(set(tokens) & cl['shared'])
                score = coincidencias / max(1, len(set(tokens) | cl['shared']))
                coincidencias_clusters.append((score, cl))

        if not coincidencias_clusters:
            clusters.append({
                'shared': set(tokens), 'prefijo': titulo_norm, 'formato': formato,
                'items': [prod], 'cores': {id(prod): set(tokens)},
            })
            continue

        # Si coincide con varios clusters, fusionarlos (producto puente), evitando
        # mezclar variantes distintas de la misma tienda.
        coincidencias_clusters.sort(key=lambda x: x[0], reverse=True)
        mejor = coincidencias_clusters[0][1]
        for _, otro in coincidencias_clusters[1:]:
            if otro is mejor:
                continue
            conflicto = False
            for p_exist in otro['items']:
                t_exist = p_exist.get('tienda', '')
                c_exist = otro['cores'][id(p_exist)]
                mismas = [mejor['cores'][id(p)] for p in mejor['items'] if p.get('tienda', '') == t_exist]
                if mismas and not any(c_exist == c for c in mismas):
                    conflicto = True
                    break
            if conflicto:
                continue
            # Fusionar otro dentro de mejor
            for p_exist in otro['items']:
                mejor['items'].append(p_exist)
                mejor['cores'][id(p_exist)] = otro['cores'][id(p_exist)]
            mejor['shared'] &= otro['shared']
            mejor['prefijo'] = _prefijo_comun(mejor['prefijo'], otro['prefijo'])
            if not mejor['formato'] and otro['formato']:
                mejor['formato'] = otro['formato']
            clusters.remove(otro)

        mejor['items'].append(prod)
        mejor['cores'][id(prod)] = set(tokens)
        mejor['shared'] &= set(tokens)
        mejor['prefijo'] = _prefijo_comun(mejor['prefijo'], titulo_norm)
        if not mejor['formato'] and formato:
            mejor['formato'] = formato
    return [
        sorted(cl['items'], key=lambda p: (
            precio_num(p.get('precio'), gbp_rate) is None,
            precio_num(p.get('precio'), gbp_rate) if precio_num(p.get('precio'), gbp_rate) is not None else 10**9,
            (p.get('tienda') or '').lower(),
        ))
        for cl in clusters
    ]
