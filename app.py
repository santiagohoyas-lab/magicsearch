import io
import json
import os
import re
import time
import urllib.request
import streamlit as st
from scraper import (buscar_productos, obtener_detalles_producto,
                     buscar_productos_caballo_del_malo, buscar_en_tienda,
                     reiniciar_estado_busqueda, estado_ultima_busqueda,
                     config_tienda, BUSCADORES_TIENDAS)

CACHE_TTL = 30 * 60  # 30 minutos
CACHE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cache_busquedas.json')
_CACHE_DISK = None
_CACHE_DISK_DIRTY = False


def _cache_key(tienda, query):
    return f"{tienda}::{(query or '').strip().lower()}"


def _cargar_cache_disco():
    global _CACHE_DISK
    if _CACHE_DISK is not None:
        return _CACHE_DISK
    try:
        with open(CACHE_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
        _CACHE_DISK = data if isinstance(data, dict) else {}
    except Exception:
        _CACHE_DISK = {}
    ahora = time.time()
    expiradas = [k for k, v in _CACHE_DISK.items()
                 if not isinstance(v, dict) or (ahora - float(v.get('ts', 0)) > CACHE_TTL)]
    for k in expiradas:
        _CACHE_DISK.pop(k, None)
    return _CACHE_DISK


def _guardar_cache_disco(force=False):
    global _CACHE_DISK, _CACHE_DISK_DIRTY
    if not force and not _CACHE_DISK_DIRTY:
        return
    cache = _cargar_cache_disco()
    ahora = time.time()
    items = [(k, v) for k, v in cache.items()
             if isinstance(v, dict) and (ahora - float(v.get('ts', 0)) <= CACHE_TTL)]
    items.sort(key=lambda kv: float(kv[1].get('ts', 0)), reverse=True)
    _CACHE_DISK = dict(items[:500])
    tmp = CACHE_FILE + '.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(_CACHE_DISK, f, ensure_ascii=False)
        os.replace(tmp, CACHE_FILE)
        _CACHE_DISK_DIRTY = False
    except Exception:
        try:
            os.remove(tmp)
        except Exception:
            pass


def _get_cache(tienda, query):
    key = _cache_key(tienda, query)
    cache = st.session_state.get('cache_busquedas', {})
    item = cache.get(key)
    if not item:
        disco = _cargar_cache_disco().get(key)
        if isinstance(disco, dict):
            item = (float(disco.get('ts', 0)), disco.get('data'))
        else:
            return None
    ts, data = item
    if time.time() - ts > CACHE_TTL:
        return None
    # hidratar memoria desde disco
    if key not in cache:
        cache = st.session_state.setdefault('cache_busquedas', {})
        cache[key] = (ts, data)
    return data


def _set_cache(tienda, query, data):
    global _CACHE_DISK_DIRTY
    key = _cache_key(tienda, query)
    ts = time.time()
    cache = st.session_state.setdefault('cache_busquedas', {})
    cache[key] = (ts, data)
    disco = _cargar_cache_disco()
    disco[key] = {'ts': ts, 'data': data}
    _CACHE_DISK_DIRTY = True
    _guardar_cache_disco()

# Tiendas agrupadas por país. Para añadir tiendas de otro país, basta con
# incluir una nueva clave (p. ej. "Francia": [...]) y su buscador en scraper.py.
PAISES_TIENDAS = {
    "España": [
        "La Magia del Sur", "As de Magia", "Magos Artesanos", "Magia Estudio",
        "Gimmick & Co.", "La Casa Mágica", "Libros de Magia", "Caballo del Malo",
        "MagicaPlanet", "CloseUpMagicShop", "TiendaMagia", "Magilandia",
        "Wonderland Magic", "Tienda Magia Tamariz", "Ventamagia", "MagiaCadabra",
        "Selecciones Mágicas", "3 de Trébol", "Tienda Trucos Magia", "Magicus",
    ],
    "Inglaterra": ["Alakazam", "International Magic", "Vanishing Inc."],
}
PAISES = list(PAISES_TIENDAS.keys())
TIENDAS = [t for lista in PAISES_TIENDAS.values() for t in lista]
TIENDA_PAIS = {tienda: pais for pais, tiendas in PAISES_TIENDAS.items() for tienda in tiendas}
PAIS_BANDERA = {'España': '🇪🇸', 'Inglaterra': '🇬🇧'}
PAIS_FLAG_IMG = {'España': 'https://flagcdn.com/w40/es.png', 'Inglaterra': 'https://flagcdn.com/w40/gb.png'}


def _pais_tienda(tienda):
    return TIENDA_PAIS.get(tienda, '')


def _etiqueta_pais(tienda, html=False):
    pais = _pais_tienda(tienda)
    if not pais:
        return ''
    flag_url = PAIS_FLAG_IMG.get(pais)
    if html and flag_url:
        return f"<img src='{flag_url}' width='18' style='vertical-align:middle;border-radius:2px;margin-right:4px;'>"
    bandera = PAIS_BANDERA.get(pais, '🌍')
    return f"{bandera}"


def _precio_eur_aprox(precio):
    """Devuelve texto aproximado en EUR para precios en GBP (solo informativo)."""
    txt = str(precio or '').strip().lower()
    if not ('£' in txt or 'gbp' in txt):
        return ''
    n = _precio_num(precio)
    if n is None:
        return ''
    # _precio_num ya aplica conversión GBP->EUR
    return f"≈ {n:.2f}".replace('.', ',') + ' €'

TIPOS_PRODUCTO = ["Todos", "Libro", "Vídeo/DVD", "Descarga digital", "Accesorio/Truco"]


def _tipo_producto(producto):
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



GBP_A_EUR_DEFECTO = 1.15
GBP_AUTO_TTL = 6 * 60 * 60


def _obtener_gbp_auto():
    """Obtiene tipo GBP->EUR automático (cacheado). Devuelve (rate, fuente) o (None, msg)."""
    cache = st.session_state.get('gbp_auto_cache')
    now = time.time()
    if isinstance(cache, dict):
        ts = float(cache.get('ts', 0) or 0)
        rate = cache.get('rate')
        if rate and (now - ts) < GBP_AUTO_TTL:
            return float(rate), cache.get('fuente', 'auto')
    # intentar red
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
                st.session_state['gbp_auto_cache'] = {'ts': now, 'rate': rate, 'fuente': url.split('/')[2]}
                return rate, url.split('/')[2]
        except Exception:
            continue
    # fallback a cache expirada si existe
    if isinstance(cache, dict) and cache.get('rate'):
        return float(cache['rate']), 'caché anterior'
    return None, 'sin conexión'


def _gbp_a_eur():
    """Tipo de cambio GBP->EUR efectivo (auto o manual)."""
    modo = str(st.session_state.get('gbp_modo', 'auto') or 'auto')
    if modo == 'manual':
        try:
            v = float(st.session_state.get('gbp_a_eur_manual',
                      os.environ.get('MAGICSEARCH_GBP_EUR', GBP_A_EUR_DEFECTO)))
            return v if v > 0 else GBP_A_EUR_DEFECTO
        except Exception:
            return GBP_A_EUR_DEFECTO
    rate, _ = _obtener_gbp_auto()
    if rate and rate > 0:
        return rate
    # respaldo manual
    try:
        v = float(st.session_state.get('gbp_a_eur_manual',
                  os.environ.get('MAGICSEARCH_GBP_EUR', GBP_A_EUR_DEFECTO)))
        return v if v > 0 else GBP_A_EUR_DEFECTO
    except Exception:
        return GBP_A_EUR_DEFECTO


def _precio_num(precio):
    if not precio:
        return None
    txt = str(precio).strip().lower()
    if any(x in txt for x in ['consultar', 'agotado', 'sin precio']):
        return None
    import re as _re
    m = _re.search(r'(\d[\d\.,]*)', txt)
    if not m:
        return None
    num = m.group(1)
    # european format 1.234,56 or 49,99
    if ',' in num and '.' in num:
        if num.rfind(',') > num.rfind('.'):
            num = num.replace('.', '').replace(',', '.')
        else:
            num = num.replace(',', '')
    elif ',' in num:
        parts = num.split(',')
        # 1,299 -> thousands (en) ; 49,99 -> decimal (es)
        if len(parts) == 2 and len(parts[1]) == 3 and len(parts[0]) <= 2:
            num = ''.join(parts)
        else:
            num = num.replace(',', '.')
    elif '.' in num:
        parts = num.split('.')
        # 1.299 -> thousands (es) when exactly 3 decimals group
        if len(parts) == 2 and len(parts[1]) == 3 and len(parts[0]) <= 2:
            num = ''.join(parts)
    try:
        valor = float(num)
        # Tiendas en GBP: conversión aproximada solo para ordenar/filtrar
        # (el precio mostrado se mantiene fiel a la tienda, en libras).
        if '£' in txt or 'gbp' in txt:
            valor *= _gbp_a_eur()
        return valor
    except Exception:
        return None


def _es_en_stock(prod):
    """Determina stock de forma defensiva (texto + flag)."""
    if prod.get('en_stock') is False:
        return False
    stock_txt = str(prod.get('stock') or '').strip().lower()
    if any(x in stock_txt for x in ['agotado', 'sin stock', 'out of stock', 'no disponible', 'preventa', 'pre-order', 'preorder']):
        return False
    if prod.get('en_stock') is True:
        return True
    # desconocido/consultar: no lo excluyas como no-stock salvo que el texto lo indique
    return True


def _fav_key(prod):
    return (str(prod.get('tienda','')) + '||' + str(prod.get('url') or prod.get('nombre',''))).strip().lower()


def _es_favorito(prod):
    favs = st.session_state.get('favoritos', [])
    return _fav_key(prod) in set(favs)


def _toggle_favorito(prod):
    favs = list(st.session_state.get('favoritos', []))
    k = _fav_key(prod)
    s = set(favs)
    if k in s:
        favs = [x for x in favs if x != k]
    else:
        favs.append(k)
    st.session_state.favoritos = favs
    # persistir
    prefs = _cargar_preferencias()
    prefs['favoritos'] = favs[:500]
    try:
        with open(PREFERENCIAS_FILE, 'w', encoding='utf-8') as f:
            json.dump(prefs, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def _filtrar_productos(productos, tiendas, solo_stock=False, precio_min=0.0, precio_max=0.0, tipo='Todos', ocultar_sin_precio=False, solo_favoritos=False):
    """Aplica filtros de tienda, stock, rango de precio y tipo."""
    tiendas_set = set(tiendas or [])
    try:
        pmin = float(precio_min or 0.0)
    except Exception:
        pmin = 0.0
    try:
        pmax = float(precio_max or 0.0)
    except Exception:
        pmax = 0.0
    filtrados = []
    for prod in productos:
        if prod.get('tienda') not in tiendas_set:
            continue
        if solo_stock and not _es_en_stock(prod):
            continue
        if tipo and tipo != 'Todos' and _tipo_producto(prod) != tipo:
            continue
        if ocultar_sin_precio and _precio_num(prod.get('precio')) is None:
            continue
        if solo_favoritos and not _es_favorito(prod):
            continue
        if pmin > 0 or pmax > 0:
            n = _precio_num(prod.get('precio'))
            if n is None:
                continue
            if pmin > 0 and n < pmin:
                continue
            if pmax > 0 and n > pmax:
                continue
        filtrados.append(prod)
    return filtrados


def _clave_precio_dedupe(precio):
    n = _precio_num(precio)
    if n is None:
        return (precio or '').strip().lower()
    return f"{n:.2f}"


def _deduplicar_ofertas(productos):
    """Elimina ofertas idénticas en vista de tarjetas.

    Considera duplicada la misma oferta repetida (misma tienda, título normalizado
    y mismo precio/URL). No oculta precios distintos ni ofertas de tiendas distintas.
    """
    from scraper import _normalizar

    vistos = set()
    resultado = []
    for p in productos:
        url = (p.get('url') or '').strip().lower()
        clave = (
            (p.get('tienda') or '').strip().lower(),
            _normalizar(p.get('nombre', '')),
            _clave_precio_dedupe(p.get('precio')),
        )
        id_duplicado = url or ('sin-url::' + '|'.join(clave))
        if id_duplicado in vistos or clave in vistos:
            continue
        vistos.add(id_duplicado)
        vistos.add(clave)
        resultado.append(p)
    return resultado


def _ordenar_productos(productos, orden):
    items = list(productos)
    if orden == 'Precio (menor a mayor)':
        items.sort(key=lambda p: (
            (1, 10**9, (p.get('nombre') or '').lower())
            if _precio_num(p.get('precio')) is None
            else (0, _precio_num(p.get('precio')), (p.get('nombre') or '').lower())
        ))
    elif orden == 'Precio (mayor a menor)':
        items.sort(key=lambda p: (
            (1, 0, (p.get('nombre') or '').lower())
            if _precio_num(p.get('precio')) is None
            else (0, -_precio_num(p.get('precio')), (p.get('nombre') or '').lower())
        ))
    elif orden == 'Tienda':
        items.sort(key=lambda p: ((p.get('tienda') or '').lower(), (p.get('nombre') or '').lower()))
    else:
        items.sort(key=lambda p: (p.get('nombre') or '').lower())
    return items


_PALABRAS_COMUNES = frozenset({
    'de', 'del', 'la', 'las', 'el', 'los', 'en', 'y', 'e', 'a', 'al', 'por', 'para',
    'con', 'sin', 'o', 'u', 'un', 'una', 'unos', 'unas', 'su', 'sus', 'que', 'vol',
    'i', 'ii', 'iii', 'the', 'of', 'by', 'and', 'to', 'for', 'with', 'from',
    'magic', 'magia', 'trick', 'tricks', 'truco', 'trucos', 'effect', 'effects',
})

# Palabras de formato/envase que algunas tiendas añaden y otras no
_PALABRAS_ENVASE = frozenset({
    'dvd', 'dvds', 'emc', 'video', 'download', 'descarga', 'pdf',
    'ebook', 'digital', 'libro', 'libros', 'edicion',
    'edition', 'limitada', 'coleccion', 'essential', 'collection', 'instrucciones',
})

# Frases canónicas ES/EN para agrupar el mismo producto entre idiomas.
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

# Canonicalización suave ES/EN para agrupar el mismo producto entre tiendas.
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
# Atributos de variante que distinguen productos (color, tamaño, cantidad, idioma/pack)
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
        return True
    # Subtítulos: solo si la parte común es suficientemente específica (>= 3 tokens)
    menor, mayor = (u, v) if len(u) <= len(v) else (v, u)
    if (len(menor) >= 3 and parejas >= len(menor)
            and len(menor) / len(mayor) >= 0.45):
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
    corto, largo = (tit_a, tit_b) if len(tit_a) <= len(tit_b) else (tit_b, tit_a)
    if not largo.startswith(corto + ' '):
        return False
    palabras = corto.split()
    if len(palabras) >= 4 and len(corto) >= 20:
        return True
    # Títulos cortos (ej. "La Única Reina"): solo si el núcleo corto es subconjunto
    u, v = set(tokens_a), set(tokens_b)
    menor, mayor = (u, v) if len(u) <= len(v) else (v, u)
    if len(palabras) >= 3 and len(corto) >= 12 and menor and menor <= mayor:
        return True
    return False


def _prefijo_comun(a, b):
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    return a[:i].rstrip()


def _agrupar_productos(productos, contexto=None):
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
            _precio_num(p.get('precio')) is None,
            _precio_num(p.get('precio')) if _precio_num(p.get('precio')) is not None else 10**9,
            (p.get('tienda') or '').lower(),
        ))
        for cl in clusters
    ]


def _render_resumen_busqueda():
    info = st.session_state.get('ultima_busqueda_info')
    if info and info.get('resumen'):
        estado_global = estado_ultima_busqueda()
        resumen = info['resumen']
        fallidas = [r for r in resumen if r.get('estado') == 'error']
        cacheadas = [r for r in resumen if r.get('estado') == 'cache']
        ok = [r for r in resumen if r.get('estado') == 'ok']
        if fallidas:
            nombres = ', '.join(r['tienda'] for r in fallidas)
            st.warning(f"⚠️ No se pudo consultar {len(fallidas)} tienda(s): {nombres}. "
                       "Abre **Estado de tiendas** para ver el motivo.")
        with st.expander("Estado de tiendas / detalle", expanded=False):
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Tiendas", len(resumen))
            c2.metric("OK", len(ok))
            c3.metric("Caché", len(cacheadas))
            c4.metric("Con error", len(fallidas))
            for idx_r, r in enumerate(resumen):
                estado = r.get('estado')
                nombre = r.get('tienda', '')
                n = r.get('n', 0)
                extra = estado_global.get(nombre, {})
                detalle = ''
                segundos = r.get('segundos', extra.get('segundos'))
                intentos = r.get('intentos', extra.get('intentos', 1))
                if segundos is not None:
                    detalle = f" ({segundos} s"
                    if intentos and intentos > 1:
                        detalle += f", {intentos} intentos"
                    detalle += ")"
                cfg = config_tienda(nombre)
                timeout_txt = f" · timeout {cfg['timeout']} s"
                full = st.session_state.get('resultados_por_tienda_full', {}).get(nombre)
                limite_actual = _limite_tienda(nombre)
                mostrados_n = len(full[:limite_actual] if (isinstance(full, list) and limite_actual > 0) else (full or [])) if isinstance(full, list) else r.get('mostrados', n)
                if estado == 'cache':
                    linea = f"⚡ {nombre}: {n} resultado(s) (caché)"
                elif estado == 'ok':
                    linea = f"✅ {nombre}: {n} resultado(s){detalle}"
                else:
                    msg = r.get('msg', 'error').replace(f"Error {nombre}: ", "")
                    linea = f"⚠️ {nombre}: {msg}{detalle}{timeout_txt}"
                if isinstance(full, list) and limite_actual > 0 and len(full) > mostrados_n:
                    cols = st.columns([4, 1, 1])
                    cols[0].write(linea + f" — mostrando {mostrados_n}")
                    if cols[1].button("+20", key=f"mas20_{idx_r}_{nombre}"):
                        st.session_state.setdefault('limite_por_tienda', {})[nombre] = mostrados_n + 20
                        _reconstruir_resultados_desde_tiendas()
                        st.rerun()
                    if cols[2].button("Todo", key=f"mastodo_{idx_r}_{nombre}"):
                        st.session_state.setdefault('limite_por_tienda', {})[nombre] = 0
                        _reconstruir_resultados_desde_tiendas()
                        st.rerun()
                else:
                    if isinstance(full, list) and len(full) != mostrados_n:
                        linea += f" — mostrando {mostrados_n}"
                    st.write(linea)


_IMAGENES_CABALLO_CACHE = {}


def _descargar_imagen_caballo(url):
    """Descarga la imagen de Caballo del Malo con cabeceras de navegador y caché."""
    if url in _IMAGENES_CABALLO_CACHE:
        return _IMAGENES_CABALLO_CACHE[url]
    try:
        req = urllib.request.Request(url, headers={
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Referer': 'https://caballodelmalo.com/tienda/',
        })
        with urllib.request.urlopen(req, timeout=15) as r:
            datos = r.read()
        if datos and len(datos) > 100:
            _IMAGENES_CABALLO_CACHE[url] = datos
            return datos
    except Exception:
        pass
    return None


def _filas_exportacion(productos):
    """Convierte productos a filas planas para exportar."""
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
            'País': _pais_tienda(p.get('tienda', '')),
            'Precio': p.get('precio', ''),
            'Precio aprox. EUR': _precio_eur_aprox(p.get('precio', '')),
            'Stock': stock,
            'Disponible': disponible,
            'Autor': p.get('autores', ''),
            'Enlace': p.get('url', ''),
        })
    return filas


def _exportar_csv(productos):
    """Genera un CSV (UTF-8 con BOM para Excel) de los resultados."""
    import csv

    salida = io.StringIO()
    filas = _filas_exportacion(productos)
    campos = ['Producto', 'Tienda', 'País', 'Precio', 'Precio aprox. EUR', 'Stock', 'Disponible', 'Autor', 'Enlace']
    writer = csv.DictWriter(salida, fieldnames=campos, extrasaction='ignore')
    writer.writeheader()
    writer.writerows(filas)
    # BOM para que Excel abra bien acentos en Windows
    return ('\ufeff' + salida.getvalue()).encode('utf-8')


def _exportar_excel(productos):
    """Genera un archivo Excel (.xlsx) de los resultados."""
    import pandas as pd

    filas = _filas_exportacion(productos)
    df = pd.DataFrame(filas, columns=['Producto', 'Tienda', 'País', 'Precio', 'Precio aprox. EUR', 'Stock', 'Disponible', 'Autor', 'Enlace'])
    salida = io.BytesIO()
    with pd.ExcelWriter(salida, engine='openpyxl') as writer:
        df.to_excel(writer, index=False, sheet_name='Resultados')
        hoja = writer.sheets['Resultados']
        anchos = {'A': 45, 'B': 20, 'C': 12, 'D': 12, 'E': 16, 'F': 18, 'G': 12, 'H': 30, 'I': 60}
        for col, ancho in anchos.items():
            hoja.column_dimensions[col].width = ancho
    return salida.getvalue()


def _exportar_json(productos):
    """Genera JSON de los resultados."""
    filas = _filas_exportacion(productos)
    return json.dumps(filas, ensure_ascii=False, indent=2).encode('utf-8')


def _nombre_exportacion():
    """Nombre base para los archivos exportados."""
    info = st.session_state.get('ultima_busqueda_info') or {}
    termino = (info.get('query') or st.session_state.get('search_input') or 'resultados').strip()
    termino = "".join(c for c in termino if c.isalnum() or c in (' ', '-', '_')).strip() or 'resultados'
    termino = "_".join(termino.split())[:40]
    fecha = time.strftime('%Y%m%d_%H%M')
    return f"magicsearch_{termino}_{fecha}"


def _render_exportar(productos):
    """Muestra botones de descarga CSV/Excel/JSON para los resultados visibles."""
    if not productos:
        return
    nombre = _nombre_exportacion()
    c1, c2, c3, _ = st.columns([1, 1, 1, 3])
    with c1:
        st.download_button(
            "⬇️ Exportar CSV",
            data=_exportar_csv(productos),
            file_name=f"{nombre}.csv",
            mime="text/csv",
            width='stretch',
        )
    with c2:
        st.download_button(
            "⬇️ Exportar Excel",
            data=_exportar_excel(productos),
            file_name=f"{nombre}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            width='stretch',
        )
    with c3:
        st.download_button(
            "⬇️ Exportar JSON",
            data=_exportar_json(productos),
            file_name=f"{nombre}.json",
            mime="application/json",
            width='stretch',
        )


def _imagen_para_mostrar(producto):
    """Devuelve los bytes de la imagen para Caballo del Malo, o la URL para el resto."""
    url = producto.get('imagen', '')
    if 'caballodelmalo.com' in url:
        datos = _descargar_imagen_caballo(url)
        return io.BytesIO(datos) if datos else None
    return url or None


PREFERENCIAS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 'preferencias.json')
ORDENES = ["Nombre (A-Z)", "Precio (menor a mayor)", "Precio (mayor a menor)", "Tienda"]
VISTAS = ["Agrupada por producto", "Tarjetas"]


def _cargar_preferencias():
    """Lee los filtros guardados entre sesiones (si el archivo existe)."""
    try:
        with open(PREFERENCIAS_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _sincronizar_paises():
    """Sincroniza los checkboxes de país con la selección efectiva de tiendas."""
    seleccion = set(st.session_state.get('filtro_tiendas', []))
    for pais, tiendas_pais in PAISES_TIENDAS.items():
        st.session_state[f'filtro_pais_{pais}'] = (
            bool(tiendas_pais) and all(t in seleccion for t in tiendas_pais)
        )


def _on_cambio_pais(pais):
    """Activa/desactiva todas las tiendas de un país en la selección."""
    activo = bool(st.session_state.get(f'filtro_pais_{pais}', False))
    tiendas_pais = PAISES_TIENDAS.get(pais, [])
    actuales = list(st.session_state.get('filtro_tiendas', []))
    if activo:
        for t in tiendas_pais:
            if t not in actuales:
                actuales.append(t)
    else:
        actuales = [t for t in actuales if t not in tiendas_pais]
    st.session_state.filtro_tiendas = actuales


def _guardar_historial_busqueda(query):
    q = (query or '').strip()
    if not q:
        return
    prefs = _cargar_preferencias()
    historial = prefs.get('historial_busquedas', [])
    if not isinstance(historial, list):
        historial = []
    q_norm = q.lower()
    historial = [h for h in historial if str(h).strip().lower() != q_norm]
    historial.insert(0, q)
    prefs['historial_busquedas'] = historial[:10]
    try:
        with open(PREFERENCIAS_FILE, 'w', encoding='utf-8') as f:
            json.dump(prefs, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def _inicializar_filtros():
    """Aplica las preferencias guardadas solo si aún no hay estado en sesión."""
    prefs = _cargar_preferencias()
    if 'filtro_tiendas' not in st.session_state:
        guardadas = prefs.get('filtro_tiendas')
        if isinstance(guardadas, list):
            seleccion = [t for t in guardadas if t in TIENDAS]
            # Añade tiendas nuevas incorporadas después de guardar preferencias
            # solo en los países que ya tenía seleccionados (si deseleccionó
            # todas, se respeta; y no se activan países nuevos sin querer)
            if guardadas:
                paises_guardados = {
                    p for p, lista in PAISES_TIENDAS.items()
                    if any(t in guardadas for t in lista)
                }
                for pais in paises_guardados:
                    for t in PAISES_TIENDAS[pais]:
                        if t not in seleccion:
                            seleccion.append(t)
            st.session_state.filtro_tiendas = seleccion
        else:
            # Por defecto: todas las tiendas de España
            st.session_state.filtro_tiendas = list(PAISES_TIENDAS.get('España', []))
    _sincronizar_paises()
    if 'filtro_solo_stock' not in st.session_state:
        st.session_state.filtro_solo_stock = bool(prefs.get('filtro_solo_stock', False))
    if 'filtro_orden' not in st.session_state:
        st.session_state.filtro_orden = (
            prefs['filtro_orden'] if prefs.get('filtro_orden') in ORDENES else ORDENES[0]
        )
    if 'filtro_vista' not in st.session_state:
        st.session_state.filtro_vista = (
            prefs['filtro_vista'] if prefs.get('filtro_vista') in VISTAS else VISTAS[0]
        )
    if 'filtro_precio_min' not in st.session_state:
        try:
            st.session_state.filtro_precio_min = float(prefs.get('filtro_precio_min', 0.0) or 0.0)
        except Exception:
            st.session_state.filtro_precio_min = 0.0
    if 'filtro_precio_max' not in st.session_state:
        try:
            st.session_state.filtro_precio_max = float(prefs.get('filtro_precio_max', 0.0) or 0.0)
        except Exception:
            st.session_state.filtro_precio_max = 0.0
    if 'search_input' not in st.session_state:
        st.session_state.search_input = str(prefs.get('ultima_query', ''))
    if 'gbp_a_eur_manual' not in st.session_state:
        try:
            st.session_state.gbp_a_eur_manual = float(prefs.get('gbp_a_eur_manual', prefs.get('gbp_a_eur', GBP_A_EUR_DEFECTO)) or GBP_A_EUR_DEFECTO)
        except Exception:
            st.session_state.gbp_a_eur_manual = GBP_A_EUR_DEFECTO
    # compat: mantener gbp_a_eur como valor manual
    if 'gbp_a_eur' not in st.session_state:
        st.session_state.gbp_a_eur = st.session_state.gbp_a_eur_manual
    if 'gbp_modo' not in st.session_state:
        st.session_state.gbp_modo = prefs.get('gbp_modo', 'auto') if prefs.get('gbp_modo') in ('auto', 'manual') else 'auto'
    if 'historial_busquedas' not in st.session_state:
        h = prefs.get('historial_busquedas', [])
        st.session_state.historial_busquedas = h if isinstance(h, list) else []
    if 'max_por_tienda' not in st.session_state:
        try:
            st.session_state.max_por_tienda = int(prefs.get('max_por_tienda', 0) or 0)
        except Exception:
            st.session_state.max_por_tienda = 0
    if 'filtro_tipo' not in st.session_state:
        st.session_state.filtro_tipo = prefs.get('filtro_tipo', 'Todos') if prefs.get('filtro_tipo') in TIPOS_PRODUCTO else 'Todos'
    if 'ocultar_sin_precio' not in st.session_state:
        st.session_state.ocultar_sin_precio = bool(prefs.get('ocultar_sin_precio', False))
    if 'solo_favoritos' not in st.session_state:
        st.session_state.solo_favoritos = bool(prefs.get('solo_favoritos', False))
    if 'favoritos' not in st.session_state:
        favs = prefs.get('favoritos', [])
        st.session_state.favoritos = favs if isinstance(favs, list) else []


def _guardar_preferencias(tiendas_sel, solo_stock, orden, vista, query='', precio_min=0.0, precio_max=0.0, gbp_a_eur=None, max_por_tienda=0, tipo='Todos', gbp_modo='auto', ocultar_sin_precio=False, solo_favoritos=False):
    """Persiste filtros, orden y vista tras cada cambio."""
    prev = _cargar_preferencias()
    historial = prev.get('historial_busquedas', [])
    if not isinstance(historial, list):
        historial = []
    favoritos = prev.get('favoritos', [])
    if not isinstance(favoritos, list):
        favoritos = []
    actual = {
        'filtro_tiendas': list(tiendas_sel),
        'filtro_solo_stock': bool(solo_stock),
        'ocultar_sin_precio': bool(ocultar_sin_precio),
        'solo_favoritos': bool(solo_favoritos),
        'filtro_orden': orden,
        'filtro_vista': vista,
        'filtro_precio_min': float(precio_min or 0.0),
        'filtro_precio_max': float(precio_max or 0.0),
        'ultima_query': query or '',
        'gbp_a_eur': float(GBP_A_EUR_DEFECTO if gbp_a_eur is None else gbp_a_eur),
        'gbp_a_eur_manual': float(GBP_A_EUR_DEFECTO if gbp_a_eur is None else gbp_a_eur),
        'gbp_modo': gbp_modo if gbp_modo in ('auto', 'manual') else 'auto',
        'max_por_tienda': int(max_por_tienda or 0),
        'filtro_tipo': tipo if tipo in TIPOS_PRODUCTO else 'Todos',
        'historial_busquedas': historial[:10],
        'favoritos': favoritos[:500],
    }
    # comparar solo claves relevantes
    keys = [k for k in actual.keys() if k != 'historial_busquedas']
    if all(prev.get(k) == actual.get(k) for k in keys) and prev.get('historial_busquedas', []) == actual.get('historial_busquedas', []):
        return
    try:
        with open(PREFERENCIAS_FILE, 'w', encoding='utf-8') as f:
            json.dump(actual, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def _seleccionar_todas_tiendas():
    st.session_state.filtro_tiendas = list(TIENDAS)


def _deseleccionar_todas_tiendas():
    st.session_state.filtro_tiendas = []


def _limpiar_filtros():
    st.session_state.filtro_tiendas = list(PAISES_TIENDAS.get('España', []))
    st.session_state.filtro_solo_stock = False
    st.session_state.ocultar_sin_precio = False
    st.session_state.solo_favoritos = False
    st.session_state.filtro_orden = ORDENES[0]
    st.session_state.filtro_vista = VISTAS[0]
    st.session_state.filtro_precio_min = 0.0
    st.session_state.filtro_precio_max = 0.0
    st.session_state.gbp_a_eur = GBP_A_EUR_DEFECTO
    st.session_state.gbp_a_eur_manual = GBP_A_EUR_DEFECTO
    st.session_state.gbp_modo = 'auto'
    st.session_state.max_por_tienda = 0
    st.session_state.filtro_tipo = 'Todos'
    st.session_state.search_input = ''


def _iniciar_busqueda():
    """Al iniciar una nueva búsqueda se limpia la selección de producto."""
    st.session_state.pop('producto_seleccionado', None)


def _cargar_catalogo_caballo():
    """Carga todo el catálogo de Caballo del Malo (tienda sin buscador)."""
    with st.spinner("Cargando catálogo de Caballo del Malo..."):
        resultados = buscar_productos_caballo_del_malo("")
    st.session_state.pop('producto_seleccionado', None)
    if isinstance(resultados, str):
        st.session_state.error_busqueda = resultados
        st.session_state.todos_resultados = []
    else:
        st.session_state.error_busqueda = None
        st.session_state.todos_resultados = resultados
    st.session_state.catalogo_caballo_cargado = True


# Configuración de la página
st.set_page_config(
    page_title="Buscador Santitiendas - Magia y trucos de ilusionismo",
    page_icon="🎩",
    layout="wide"
)

# Estilos CSS personalizados
st.markdown("""
<style>
    .product-card {
        border: 1px solid #e0e0e0;
        border-radius: 10px;
        padding: 15px;
        margin-bottom: 15px;
        background-color: #fafafa;
        transition: box-shadow 0.2s;
        height: 100%;
    }
    .product-card:hover {
        box-shadow: 0 4px 12px rgba(0,0,0,0.1);
    }
    .product-title {
        font-size: 1.1rem;
        font-weight: 600;
        color: #2c3e50;
        margin-bottom: 8px;
        min-height: 3rem;
    }
    .product-price {
        font-size: 1.3rem;
        font-weight: bold;
        color: #27ae60;
        margin-bottom: 8px;
    }
    .product-image {
        max-width: 100%;
        height: auto;
        border-radius: 5px;
        margin-bottom: 10px;
    }
    .stButton>button {
        width: 100%;
    }
    /* Estilo para el botón de volver */
    .back-button {
        margin-bottom: 1rem;
    }
</style>
""", unsafe_allow_html=True)

# Título principal
st.title("🎩 Santitiendas - Buscador de Magia")
st.markdown("Busca productos de magia en varias tiendas y compara precios fácilmente")

# Restaurar filtros/orden/vista guardados entre recargas
_inicializar_filtros()

# Sidebar para búsqueda y filtros
with st.sidebar:
    st.header("🔍 Búsqueda")
    with st.form("form_busqueda"):
        query = st.text_input("¿Qué buscas?", key="search_input")
        forzar_recarga = st.checkbox("Forzar recarga (ignorar caché)", value=False)
        buscar_btn = st.form_submit_button("Buscar", type="primary", on_click=_iniciar_busqueda)
    historial = [h for h in st.session_state.get('historial_busquedas', []) if str(h).strip()]
    if historial:
        st.caption("Recientes")
        for i, h in enumerate(historial[:8]):
            if st.button(f"🕘 {h}", key=f"hist_{i}", width='stretch'):
                st.session_state.search_input = h
                st.session_state._run_search = True
                st.rerun()
    st.divider()
    st.header("🎛️ Filtros")
    _sincronizar_paises()
    st.caption("Por país")
    for pais in PAISES:
        flag_url = PAIS_FLAG_IMG.get(pais)
        c_flag, c_chk = st.columns([1, 8])
        with c_flag:
            if flag_url:
                st.image(flag_url, width=28)
            else:
                st.write(PAIS_BANDERA.get(pais, '🌍'))
        with c_chk:
            st.checkbox(
                f"Tiendas de {pais}",
                key=f"filtro_pais_{pais}",
                on_change=_on_cambio_pais,
                args=(pais,),
            )
    st.caption("Por tienda")
    tiendas_sel = st.multiselect(
        "Tienda",
        TIENDAS,
        key="filtro_tiendas",
        placeholder="Selecciona tiendas concretas",
    )
    col_todas, col_ninguna = st.columns(2)
    with col_todas:
        st.button("Seleccionar todas", on_click=_seleccionar_todas_tiendas, width='stretch',
                  help="Todas las tiendas de todos los países")
    with col_ninguna:
        st.button("Deseleccionar todas", on_click=_deseleccionar_todas_tiendas, width='stretch')
    solo_stock = st.checkbox("Solo en stock", key="filtro_solo_stock")
    ocultar_sin_precio = st.checkbox("Ocultar productos sin precio (Consultar)", key="ocultar_sin_precio")
    solo_favoritos = st.checkbox("Solo favoritos ⭐", key="solo_favoritos")
    tipo = st.selectbox("Tipo de producto", TIPOS_PRODUCTO, key="filtro_tipo")
    col_pmin, col_pmax = st.columns(2)
    with col_pmin:
        precio_min = st.number_input("Precio mín. (€)", min_value=0.0, step=1.0, format="%.2f", key="filtro_precio_min")
    with col_pmax:
        precio_max = st.number_input("Precio máx. (€)", min_value=0.0, step=1.0, format="%.2f", key="filtro_precio_max",
                                     help="0 = sin límite")
    orden = st.selectbox(
        "Ordenar por",
        ["Nombre (A-Z)", "Precio (menor a mayor)", "Precio (mayor a menor)", "Tienda"],
        key="filtro_orden"
    )
    st.caption("Cambio GBP→EUR (para ordenar/filtrar)")
    gbp_modo = st.radio(
        "Modo de cambio GBP→EUR",
        ["auto", "manual"],
        format_func=lambda x: "Automático (con respaldo manual)" if x == 'auto' else "Manual",
        key="gbp_modo",
        horizontal=True,
        label_visibility="collapsed",
    )
    gbp_a_eur_manual = st.number_input(
        "Cambio manual GBP→EUR",
        min_value=0.5, max_value=3.0, step=0.01, format="%.4f",
        key="gbp_a_eur_manual",
        help="Se usa como valor manual o como respaldo si falla el automático. Los precios en £ se muestran tal cual; la conversión solo se usa para ordenar/filtrar y para '≈ EUR'."
    )
    if gbp_modo == 'auto':
        rate_auto, fuente = _obtener_gbp_auto()
        if rate_auto:
            st.caption(f"Cambio automático: 1 GBP = {rate_auto:.4f} EUR ({fuente})")
            gbp_a_eur = float(rate_auto)
        else:
            st.caption(f"Cambio automático no disponible ({fuente}). Usando respaldo manual: {gbp_a_eur_manual:.4f}")
            gbp_a_eur = float(gbp_a_eur_manual)
    else:
        gbp_a_eur = float(gbp_a_eur_manual)
    # mantener compat
    st.session_state.gbp_a_eur = gbp_a_eur
    max_por_tienda = st.number_input(
        "Máx. resultados por tienda (0 = sin límite)",
        min_value=0, max_value=500, step=10,
        key="max_por_tienda",
        help="Limita cuántos productos se muestran por tienda en cada búsqueda."
    )
    vista = st.radio(
        "Vista",
        ["Agrupada por producto", "Tarjetas"],
        key="filtro_vista",
        help="Agrupa el mismo producto de distintas tiendas para comparar precios"
    )
    st.button("Restablecer filtros", on_click=_limpiar_filtros, width='stretch')

# Guardar preferencias al cambiar cualquier filtro/orden/vista o al restablecer
_guardar_preferencias(tiendas_sel, solo_stock, orden, vista, query, precio_min, precio_max, gbp_a_eur_manual, max_por_tienda, tipo, gbp_modo, ocultar_sin_precio, solo_favoritos)

# --- FUNCIÓN: Mostrar ficha técnica ---
def mostrar_ficha(producto):
    """Muestra la ficha técnica completa del producto"""
    st.markdown("---")

    # Botón volver prominente al principio
    col_back, _ = st.columns([1, 5])
    with col_back:
        if st.button("← Volver a resultados", type="primary", width='stretch', key="volver_top"):
            del st.session_state.producto_seleccionado
            st.rerun()

    st.markdown(f"## 📋 Ficha técnica: {producto['nombre']}")

    # Cargar detalles
    with st.spinner("Cargando detalles..."):
        detalles = obtener_detalles_producto(producto['url'])

    if 'error' in detalles:
        st.error(f"Error al cargar detalles: {detalles['error']}")
        return

    col1, col2 = st.columns([1, 2])

    with col1:
        imagen = _imagen_para_mostrar(producto)
        if imagen:
            st.image(imagen, width='stretch')

        st.markdown(f"**💰 Precio:** {producto['precio']}")

        # Stock con color
        stock = producto.get('stock', 'Desconocido')
        en_stock = producto.get('en_stock', True)
        tienda = producto.get('tienda', 'Desconocida')
        if en_stock:
            st.markdown(f"**📦 Stock:** <span style='color:#27ae60; font-weight:bold;'>{stock}</span>", unsafe_allow_html=True)
        else:
            st.markdown(f"**📦 Stock:** <span style='color:#e74c3c; font-weight:bold;'>{stock}</span>", unsafe_allow_html=True)
        st.markdown(f"**🏪 Tienda:** {tienda}")

        if producto.get('autores'):
            st.markdown(f"**✍️ Autor:** {producto['autores']}")

        if detalles.get('sku'):
            st.markdown(f"**🔖 SKU:** {detalles['sku']}")

        if detalles.get('categorias'):
            st.markdown(f"**🏷️ Categorías:** {detalles['categorias']}")

        if producto['url']:
            st.link_button("🔗 Ver en tienda", producto['url'], width='stretch')

    with col2:
        if detalles.get('descripcion_corta'):
            st.markdown("### 📝 Descripción corta")
            st.write(detalles['descripcion_corta'])

        if detalles.get('descripcion_completa'):
            st.markdown("### 📖 Descripción completa")
            st.write(detalles['descripcion_completa'])

        if detalles.get('atributos'):
            st.markdown("### ⚙️ Atributos")
            for key, value in detalles['atributos'].items():
                st.markdown(f"- **{key}:** {value}")

    # Botón volver también al final
    st.markdown("---")
    if st.button("← Volver a resultados", type="primary", width='stretch', key="volver_bottom"):
        del st.session_state.producto_seleccionado
        st.rerun()


# --- LÓGICA PRINCIPAL ---
# 1. Primero: manejar clicks en botones "Ficha" ANTES de decidir qué vista mostrar
# Los botones guardan su estado en session_state con su key (ficha_0, ficha_1, etc.)
# Detectamos cuál se pulsó y guardamos el producto correspondiente

# Resultados sin filtrar (de la última búsqueda) y resultados mostrados tras filtrar
if 'todos_resultados' not in st.session_state:
    st.session_state.todos_resultados = []
if 'ultimos_resultados' not in st.session_state:
    st.session_state.ultimos_resultados = []
if 'error_busqueda' not in st.session_state:
    st.session_state.error_busqueda = None

# Buscar qué botón ficha se pulsó (su valor en session_state es True)
for key, value in st.session_state.items():
    if key.startswith('ficha_') and value is True:
        idx = int(key.split('_')[1])
        if idx < len(st.session_state.ultimos_resultados):
            st.session_state.producto_seleccionado = st.session_state.ultimos_resultados[idx]
            # Resetear el botón para que no se repita
            st.session_state[key] = False
            st.rerun()

def _limite_tienda(nombre):
    limites = st.session_state.get('limite_por_tienda', {})
    if nombre in limites:
        try:
            return int(limites[nombre] or 0)
        except Exception:
            return 0
    try:
        return int(st.session_state.get('max_por_tienda', 0) or 0)
    except Exception:
        return 0


def _reconstruir_resultados_desde_tiendas():
    full = st.session_state.get('resultados_por_tienda_full', {})
    orden_tiendas = st.session_state.get('orden_tiendas_busqueda', list(full.keys()))
    res = []
    for nombre in orden_tiendas:
        items = full.get(nombre, [])
        if not isinstance(items, list):
            continue
        lim = _limite_tienda(nombre)
        res.extend(items[:lim] if lim > 0 else items)
    st.session_state.todos_resultados = res


# 2. Nueva búsqueda (también vuelve a la lista desde la ficha)
lanzar_busqueda = buscar_btn or st.session_state.pop('_run_search', False)
if lanzar_busqueda:
    if query:
        _guardar_historial_busqueda(query)
        _prefs_h = _cargar_preferencias()
        st.session_state.historial_busquedas = _prefs_h.get('historial_busquedas', [])
        activos = [(n, fn) for n, fn in BUSCADORES_TIENDAS if n in set(tiendas_sel)]
        resultados = []
        errores = []
        if not activos:
            st.session_state.error_busqueda = "Selecciona al menos una tienda"
            st.session_state.todos_resultados = []
            st.session_state.resultados_por_tienda_full = {}
            st.session_state.limite_por_tienda = {}
            st.session_state.orden_tiendas_busqueda = []
        else:
            from concurrent.futures import ThreadPoolExecutor, as_completed
            pendientes = []
            total = len(activos)
            resumen = []
            por_tienda_full = {}
            limite_por_tienda = {}
            reiniciar_estado_busqueda()
            with st.status(f"Buscando '{query}' en {total} tienda(s)...", expanded=True) as status:
                # Primero usar caché (si aplica)
                for nombre, fn in activos:
                    if not forzar_recarga:
                        cached = _get_cache(nombre, query)
                        if isinstance(cached, list):
                            por_tienda_full[nombre] = cached
                            limite_por_tienda[nombre] = _limite_tienda(nombre)
                            mostrados = cached[:int(limite_por_tienda[nombre])] if int(limite_por_tienda[nombre] or 0) > 0 else cached
                            resultados.extend(mostrados)
                            extra = f" (mostrando {len(mostrados)})" if len(mostrados) != len(cached) else ""
                            status.write(f"⚡ {nombre}: {len(cached)} resultado(s) (caché){extra}")
                            resumen.append({"tienda": nombre, "n": len(cached), "estado": "cache", "mostrados": len(mostrados)})
                            continue
                    pendientes.append((nombre, fn))

                done = total - len(pendientes)
                if pendientes:
                    status.update(label=f"Buscando '{query}'... ({done}/{total})")
                    max_workers = min(8, max(1, len(pendientes)))
                    with ThreadPoolExecutor(max_workers=max_workers) as ex:
                        futuros = {ex.submit(buscar_en_tienda, n, query): n
                                   for n, _ in pendientes}
                        for fut in as_completed(futuros):
                            nombre = futuros[fut]
                            done += 1
                            try:
                                res = fut.result()
                            except Exception as e:
                                res = f"Error: {e}"
                            info_tienda = estado_ultima_busqueda().get(nombre, {})
                            if isinstance(res, list):
                                _set_cache(nombre, query, res)
                                por_tienda_full[nombre] = res
                                limite_por_tienda[nombre] = _limite_tienda(nombre)
                                mostrados = res[:int(limite_por_tienda[nombre])] if int(limite_por_tienda[nombre] or 0) > 0 else res
                                resultados.extend(mostrados)
                                extra = f" (mostrando {len(mostrados)})" if len(mostrados) != len(res) else ""
                                status.write(f"✅ {nombre}: {len(res)} resultado(s){extra}")
                                resumen.append({"tienda": nombre, "n": len(res), "estado": "ok",
                                                "mostrados": len(mostrados),
                                                "segundos": info_tienda.get('segundos'), "intentos": info_tienda.get('intentos')})
                            else:
                                errores.append((nombre, str(res)))
                                status.write(f"⚠️ {nombre}: {res}")
                                resumen.append({"tienda": nombre, "n": 0, "estado": "error",
                                                "msg": info_tienda.get('msg', str(res)),
                                                "segundos": info_tienda.get('segundos'), "intentos": info_tienda.get('intentos')})
                            status.update(label=f"Buscando '{query}'... ({done}/{total})")

                if resultados:
                    msg = f"Completado: {len(resultados)} resultado(s) en {total} tienda(s)"
                else:
                    msg = f"Sin resultados ({total} tienda(s))"
                status.update(label=msg, state="complete", expanded=bool(errores and not resultados))
            if not resultados and errores and len(errores) == len(pendientes) and (total - len(pendientes)) == 0:
                st.session_state.error_busqueda = "No se pudo obtener respuesta de las tiendas seleccionadas."
            else:
                st.session_state.error_busqueda = None
            st.session_state.todos_resultados = resultados
            st.session_state.resultados_por_tienda_full = por_tienda_full
            st.session_state.limite_por_tienda = limite_por_tienda
            st.session_state.orden_tiendas_busqueda = [n for n, _ in activos]
            st.session_state.ultima_busqueda_info = {"query": query, "resumen": resumen}
        st.rerun()
    elif tiendas_sel == ["Caballo del Malo"]:
        # Excepci\u00f3n: si solo se filtra por Caballo del Malo sin t\u00e9rmino de b\u00fasqueda,
        # mostramos todo su cat\u00e1logo (la tienda no tiene buscador).
        _cargar_catalogo_caballo()
        st.rerun()
    else:
        st.session_state.error_busqueda = "Por favor, escribe algo para buscar"
        st.session_state.todos_resultados = []
        st.rerun()

# Excepción automática: al seleccionar exclusivamente Caballo del Malo con el
# buscador vacío, cargamos todo su catálogo sin necesidad de pulsar "Buscar".
es_solo_caballo_sin_query = (not query and tiendas_sel == ["Caballo del Malo"])
if es_solo_caballo_sin_query and not st.session_state.get('catalogo_caballo_cargado'):
    if 'producto_seleccionado' not in st.session_state:
        _cargar_catalogo_caballo()
        st.session_state.catalogo_caballo_cargado = True
        st.rerun()
elif not es_solo_caballo_sin_query:
    st.session_state.catalogo_caballo_cargado = False

# 3. Aplicar filtros sobre todos los resultados (se actualizan al instante)
resultados_filtrados = _filtrar_productos(
    st.session_state.todos_resultados, tiendas_sel, solo_stock, precio_min, precio_max, tipo, ocultar_sin_precio, solo_favoritos
)
resultados_filtrados = _ordenar_productos(resultados_filtrados, orden)
resultados_filtrados = _deduplicar_ofertas(resultados_filtrados)
if vista == "Agrupada por producto":
    grupos = _agrupar_productos(resultados_filtrados, st.session_state.todos_resultados)
    st.session_state.ultimos_resultados = [p for g in grupos for p in g]
else:
    grupos = None
    st.session_state.ultimos_resultados = resultados_filtrados

# 4. Decidir qué vista mostrar
if 'producto_seleccionado' in st.session_state:
    mostrar_ficha(st.session_state.producto_seleccionado)

else:
    def render_grid(productos, total):
        _render_resumen_busqueda()
        if len(productos) != total:
            st.success(f"Mostrando **{len(productos)}** de **{total}** productos (filtros aplicados)")
        else:
            st.success(f"Se encontraron **{len(productos)}** productos")
        _render_exportar(productos)
        cols = st.columns(3)
        for idx, producto in enumerate(productos):
            with cols[idx % 3]:
                with st.container():
                    st.markdown('<div class="product-card">', unsafe_allow_html=True)
                    imagen = _imagen_para_mostrar(producto)
                    if imagen:
                        st.image(imagen, width='stretch')
                    st.markdown(f'<div class="product-title">{producto["nombre"]}</div>',
                               unsafe_allow_html=True)
                    if producto.get('autores'):
                        st.caption(f"✍️ {producto['autores']}")
                    stock = producto.get('stock', 'Desconocido')
                    en_stock = producto.get('en_stock', True)
                    tienda = producto.get('tienda', 'Desconocida')

                    col_meta1, col_meta2 = st.columns(2)
                    with col_meta1:
                        if en_stock:
                            st.markdown(f'<span style="background:#27ae60; color:white; padding:2px 8px; border-radius:4px; font-size:0.75rem; font-weight:bold;">✅ {stock}</span>', unsafe_allow_html=True)
                        else:
                            st.markdown(f'<span style="background:#e74c3c; color:white; padding:2px 8px; border-radius:4px; font-size:0.75rem; font-weight:bold;">❌ {stock}</span>', unsafe_allow_html=True)
                    with col_meta2:
                        etiqueta_pais = _etiqueta_pais(tienda, html=True)
                        etiqueta = f"{etiqueta_pais}{tienda}" if etiqueta_pais else tienda
                        st.markdown(f'<span style="background:#3498db; color:white; padding:2px 8px; border-radius:4px; font-size:0.75rem; font-weight:bold;">🏪 {etiqueta}</span>', unsafe_allow_html=True)

                    precio_txt = producto["precio"]
                    aprox = _precio_eur_aprox(producto.get('precio', ''))
                    if aprox:
                        st.markdown(f'<div class="product-price">{precio_txt} <span style="font-size:0.8rem;color:#777;font-weight:normal;">({aprox})</span></div>',
                               unsafe_allow_html=True)
                    else:
                        st.markdown(f'<div class="product-price">{precio_txt}</div>',
                               unsafe_allow_html=True)
                    col_btn1, col_btn2, col_btn3 = st.columns([2,2,1])
                    with col_btn1:
                        if producto['url']:
                            st.link_button("🔗 Ver", producto['url'], width='stretch')
                    with col_btn2:
                        st.button("📋 Ficha", key=f"ficha_{idx}", width='stretch')
                    with col_btn3:
                        es_fav = _es_favorito(producto)
                        if st.button("⭐" if es_fav else "☆", key=f"fav_{idx}", width='stretch'):
                            _toggle_favorito(producto)
                            st.rerun()
                    st.markdown('</div>', unsafe_allow_html=True)

    def render_grupos(lista_grupos, total):
        _render_resumen_busqueda()
        n_ofertas = sum(len(g) for g in lista_grupos)
        if n_ofertas != total:
            st.success(f"Mostrando **{n_ofertas}** ofertas de **{len(lista_grupos)}** producto(s) de **{total}** resultados (filtros aplicados)")
        else:
            st.success(f"Se encontraron **{n_ofertas}** ofertas de **{len(lista_grupos)}** producto(s) distintos")
        _render_exportar([p for g in lista_grupos for p in g])
        idx = 0
        for grupo in lista_grupos:
            grupo = sorted(grupo, key=lambda p: (
                (lambda n: (1, 10**9) if n is None else (0, n))(_precio_num(p.get('precio')))
            ))
            principal = grupo[0]
            precios_validos = [_precio_num(p.get('precio')) for p in grupo if _precio_num(p.get('precio')) is not None]
            mejor = min(precios_validos) if precios_validos else None
            with st.container(border=True):
                c_img, c_tit = st.columns([1, 5])
                with c_img:
                    imagen = next((_imagen_para_mostrar(p) for p in grupo if p.get('imagen')), None)
                    if imagen:
                        st.image(imagen, width=100)
                with c_tit:
                    st.markdown(f"**{principal.get('nombre', '')}**")
                    if principal.get('autores'):
                        st.caption(f"✍️ {principal['autores']}")
                    if len(grupo) > 1:
                        precios_g = [(p.get('precio'), _precio_num(p.get('precio'))) for p in grupo if _precio_num(p.get('precio')) is not None]
                        mejor_txt = min(precios_g, key=lambda x: x[1])[0] if precios_g else 'Consultar'
                        extra_ahorro = ''
                        if len(precios_g) >= 2:
                            vals = [v for _, v in precios_g]
                            ahorro = max(vals) - min(vals)
                            if ahorro > 0.01:
                                extra_ahorro = f" · Ahorro posible: {ahorro:.2f}".replace('.', ',') + ' € (aprox.)'
                        st.caption(f"🏪 {len(grupo)} ofertas · 💰 Mejor precio: {mejor_txt}{extra_ahorro}")
                for oferta in grupo:
                    c_tienda, c_precio, c_stock, c_link, c_ficha, c_fav = st.columns([2, 1.3, 1.4, 1.1, 1.0, 0.5])
                    tienda = oferta.get('tienda', 'Desconocida')
                    stock = oferta.get('stock', 'Desconocido')
                    en_stock = oferta.get('en_stock', True)
                    with c_tienda:
                        etiqueta_pais = _etiqueta_pais(tienda, html=True)
                        etiqueta = f"{etiqueta_pais}{tienda}" if etiqueta_pais else tienda
                        st.markdown(f'<span style="background:#3498db; color:white; padding:2px 8px; border-radius:4px; font-size:0.75rem; font-weight:bold;">🏪 {etiqueta}</span>', unsafe_allow_html=True)
                    with c_precio:
                        es_mejor = mejor is not None and _precio_num(oferta.get('precio')) == mejor
                        color = '#27ae60' if es_mejor else '#555555'
                        aprox = _precio_eur_aprox(oferta.get('precio', ''))
                        txt_aprox = f' <span style="color:#777;font-weight:normal;font-size:0.8em;">({aprox})</span>' if aprox else ''
                        st.markdown(f'<span style="color:{color}; font-weight:bold;">💰 {oferta.get("precio", "")}</span>{txt_aprox}' + (' ⭐' if es_mejor else ''), unsafe_allow_html=True)
                    with c_stock:
                        if en_stock:
                            st.markdown(f'<span style="background:#27ae60; color:white; padding:2px 8px; border-radius:4px; font-size:0.75rem; font-weight:bold;">✅ {stock}</span>', unsafe_allow_html=True)
                        else:
                            st.markdown(f'<span style="background:#e74c3c; color:white; padding:2px 8px; border-radius:4px; font-size:0.75rem; font-weight:bold;">❌ {stock}</span>', unsafe_allow_html=True)
                    with c_link:
                        if oferta.get('url'):
                            st.link_button("🔗 Ver", oferta['url'], width='stretch')
                    with c_ficha:
                        st.button("📋", key=f"ficha_{idx}", width='stretch')
                    with c_fav:
                        es_fav = _es_favorito(oferta)
                        if st.button("★" if es_fav else "☆", key=f"fav_{idx}", width='stretch'):
                            _toggle_favorito(oferta)
                            st.rerun()
                    idx += 1

    if st.session_state.error_busqueda:
        st.error(f"Error al buscar: {st.session_state.error_busqueda}")

    elif st.session_state.todos_resultados:
        if resultados_filtrados:
            if grupos is not None:
                render_grupos(grupos, len(st.session_state.todos_resultados))
            else:
                render_grid(resultados_filtrados, len(st.session_state.todos_resultados))
        else:
            st.warning("Ningún producto coincide con los filtros seleccionados")

    else:
        st.info("👈 Escribe un término de búsqueda en la barra lateral y pulsa **Buscar**")