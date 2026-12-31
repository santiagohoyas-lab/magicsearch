"""
Módulo base compartido para todos los scrapers de tiendas de magia.
Contiene configuración, utilidades comunes y la clase BaseScraper con reintentos.
"""

import os
import re
import json
import time
import logging
import html
import urllib.request
import urllib.parse
from datetime import datetime
from typing import Any, Dict, List, Optional, Callable, TypeVar
from bs4 import BeautifulSoup
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

logger = logging.getLogger('magicsearch')

# ─── Configuración de robustez por tienda ─────────────────────────────────────
# timeout en segundos para las peticiones, retries = reintentos adicionales.
# Se puede sobreescribir sin tocar el código con variables de entorno:
#   MAGICSEARCH_TIMEOUT=25  MAGICSEARCH_RETRIES=2
#   MAGICSEARCH_TIENDA_MAGIA_TIMEOUT=60  (por tienda)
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


def config_tienda(nombre: str) -> Dict[str, Any]:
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


def timeout_tienda(nombre: str, defecto: int = 20) -> int:
    """Timeout en segundos configurado para la tienda indicada."""
    return config_tienda(nombre)['timeout']


# ─── Funciones compartidas de normalización y coincidencia ────────────────────

def _normalizar(texto: str) -> str:
    """Normaliza un texto para búsqueda: minúsculas, sin acentos, sin puntuación extra."""
    if not texto:
        return ''
    t = texto.lower()
    t = t.replace('á', 'a').replace('é', 'e').replace('í', 'i').replace('ó', 'o').replace('ú', 'u').replace('ü', 'u').replace('ñ', 'n')
    t = re.sub(r'[^\w\s]', ' ', t)
    t = re.sub(r'\s+', ' ', t).strip()
    return t


def _compactar(texto: str) -> str:
    """Compacta un texto eliminando espacios y caracteres no alfanuméricos."""
    if not texto:
        return ''
    return re.sub(r'[^a-z0-9]', '', _normalizar(texto))


def _contiene_token(texto_n: str, termino_n: str) -> bool:
    """Coincidencia de término en texto normalizado.
    Para términos cortos (<=3 chars) exige límite de palabra para evitar
    falsos positivos como 'gea' dentro de 'geante'/'gear'."""
    if not termino_n:
        return False
    if len(termino_n) <= 3:
        return re.search(r'(?<![a-z0-9])' + re.escape(termino_n) + r'(?![a-z0-9])', texto_n) is not None
    return termino_n in texto_n


def _coincide_producto(termino: str, titulo: str, autor: str = '', es_libro: bool = False) -> bool:
    """
    Comprueba si un producto coincide con el término de búsqueda.
    Para libros, también busca en el autor.
    """
    if not termino:
        return True
    termino_n = _normalizar(termino)
    titulo_n = _normalizar(titulo)
    autor_n = _normalizar(autor)

    # Coincidencia directa en título
    if _contiene_token(titulo_n, termino_n):
        return True

    # Para libros, buscar también en autor
    if es_libro and autor_n and _contiene_token(autor_n, termino_n):
        return True

    # Coincidencia por palabras (todas las palabras del término deben estar)
    palabras = termino_n.split()
    if palabras and all(_contiene_token(titulo_n, p) for p in palabras):
        return True
    if es_libro and autor_n and palabras and all(_contiene_token(autor_n, p) for p in palabras):
        return True

    return False


def _coincide_termino(termino: str, texto: str) -> bool:
    """Comprueba si un término está contenido en un texto (normalizado)."""
    if not termino or not texto:
        return False
    termino_n = _normalizar(termino)
    texto_n = _normalizar(texto)
    if len(termino_n) <= 3:
        return re.search(r'(?<![a-z0-9])' + re.escape(termino_n) + r'(?![a-z0-9])', texto_n) is not None
    return termino_n in texto_n


def _consultas_busqueda_tienda(tienda: str, query: str) -> List[str]:
    """Genera consultas de búsqueda alternativas para una tienda."""
    base = _normalizar(query)
    consultas = [query]
    
    # Variantes sinónimas básicas (incluye cross-language para tiendas internacionales)
    sinonimos = {
        'libro': ['book', 'libros'],
        'dvd': ['video', 'vídeo'],
        'truco': ['trick', 'trucos'],
        'cartomagia': ['card magic'],
        'monedas': ['coin', 'coins'],
        'mentalismo': ['mentalism'],
        'infantil': ['kids', 'niños'],
        'teoria': ['teoría', 'theory'],
        'historia': ['history'],
        'biografia': ['biografía', 'biography'],
        # Cross-language magic terms
        'espejo': ['miroir', 'mirror'],
        'miroir': ['espejo', 'mirror'],
        'mirror': ['espejo', 'miroir'],
        'varita': ['wand', 'baguette'],
        'wand': ['varita', 'baguette'],
        'baguette': ['varita', 'wand'],
        'carta': ['card', 'carte'],
        'card': ['carta', 'carte'],
        'carte': ['carta', 'card'],
        'moneda': ['coin', 'pièce'],
        'coin': ['moneda', 'pièce'],
        'pieza': ['piece', 'pièce'],
        'mentalismo': ['mentalism', 'mentalisme'],
        'mentalism': ['mentalismo', 'mentalisme'],
        'mentalisme': ['mentalismo', 'mentalism'],
        'levitacion': ['levitation', 'lévitation'],
        'levitation': ['levitacion', 'lévitation'],
        'aparicion': ['apparition', 'apparition'],
        'desaparicion': ['disappearance', 'disparition'],
        'seda': ['silk', 'soie'],
        'silk': ['seda', 'soie'],
        'soie': ['seda', 'silk'],
        'anillo': ['ring', 'anneau'],
        'ring': ['anillo', 'anneau'],
        'anneau': ['anillo', 'ring'],
        'bola': ['ball', 'balle'],
        'ball': ['bola', 'balle'],
        'carte': ['card', 'carta'],
        'baraja': ['deck', 'jeu de cartes'],
        'deck': ['baraja', 'jeu de cartes'],
    }
    
    for k, vs in sinonimos.items():
        if k in base:
            for v in vs:
                consultas.append(query.replace(k, v))
    
    return consultas[:5]  # Límite de consultas


def _variantes_sinonimo_termino(termino: str) -> List[str]:
    """Genera variantes de un término usando sinónimos básicos."""
    if not termino:
        return []
    t = _normalizar(termino)
    variantes = [termino]
    
    sinonimos = {
        'libro': 'book',
        'dvd': 'video',
        'truco': 'trick',
        'cartomagia': 'card magic',
        'monedas': 'coin',
        'mentalismo': 'mentalism',
        'infantil': 'kids',
        'teoria': 'teoría',
        'historia': 'history',
        'biografia': 'biografía',
        # Cross-language magic terms
        'espejo': 'miroir',
        'miroir': 'espejo',
        'mirror': 'espejo',
        'varita': 'wand',
        'wand': 'varita',
        'baguette': 'varita',
        'carta': 'card',
        'card': 'carta',
        'carte': 'carta',
        'moneda': 'coin',
        'coin': 'moneda',
        'pieza': 'piece',
        'mentalism': 'mentalismo',
        'mentalisme': 'mentalismo',
        'levitacion': 'levitation',
        'levitation': 'levitacion',
        'lévitation': 'levitacion',
        'aparicion': 'apparition',
        'desaparicion': 'disappearance',
        'seda': 'silk',
        'silk': 'seda',
        'soie': 'seda',
        'anillo': 'ring',
        'ring': 'anillo',
        'anneau': 'anillo',
        'bola': 'ball',
        'ball': 'bola',
        'baraja': 'deck',
        'deck': 'baraja',
    }
    
    for k, v in sinonimos.items():
        if k in t:
            variantes.append(t.replace(k, v))
        if v in t:
            variantes.append(t.replace(v, k))
    
    # Variantes morfológicas españolas (raíces, diminutivos, plurales)
    morfologicas = {
        'cartomagia': ['magia'],
        'monedas': ['moneda', 'minimoneda'],
        'libro': ['librito', 'libros'],
        'librito': ['libro', 'libros'],
        'truco': ['trucos', 'trick'],
        'carta': ['cartas', 'card', 'carte'],
        'varita': ['varitas', 'wand', 'baguette'],
        'moneda': ['monedas', 'minimoneda', 'coin'],
        'espejo': ['espejos', 'mirror', 'miroir'],
        'mentalismo': ['mentalism', 'mentalisme'],
        'seda': ['silk', 'soie'],
        'anillo': ['anillos', 'ring', 'anneau'],
        'bola': ['bolas', 'ball'],
        'baraja': ['barajas', 'deck'],
    }
    
    for k, vals in morfologicas.items():
        if k in t:
            variantes.extend(vals)
    
    return list(dict.fromkeys(variantes))  # Únicos, conservando orden


# ─── Helpers de autor ─────────────────────────────────────────────────────────

_autores_conocidos_cache = None
_autores_por_palabra_clave = None


def _cargar_autores_conocidos() -> set:
    """Carga la lista de autores conocidos desde múltiples fuentes."""
    global _autores_conocidos_cache
    if _autores_conocidos_cache is not None:
        return _autores_conocidos_cache
    
    autores = set()
    # Autores hardcodeados comunes
    autores_base = {
        'juan tamariz', 'arturo de ascanio', 'gabriel', 'david blaine', 'david copperfield',
        'penn', 'teller', 'derren brown', 'dynamo', 'shin lim', 'eric jones',
        'daniel garcia', 'dani daortiz', 'woody aragon', 'luis olmedo', 'miguel angel gea',
        'juan antonio', 'vicente canuto', 'camilo', 'alberto de figueiredo',
        'roberto giobbi', 'jean hugard', 'frederick braue', 's.w. erdnase',
        'dai vernon', 'martin gardner', 'karl fulves', 'stephen minch',
        'richard kaufman', 'joshua jay', 'michael ammar', 'daryl',
        'michael skinner', 'steve beam', 'wesley james', 'steve reynolds',
        'peter duffie', 'alex elmsley', 'david williamson', 'paul harris',
        'eddie fechter', 'larry jennings', 'mike maxwell', 'j.k. hartman',
        'edward marlo', 'alex elmsley', 'roy walton', 'peter kane',
        'john bannon', 'cameron francis', 'steve fearson', 'garrett thomas',
        'chris kenner', 'david regan', 'jon racherbaumer', 'harry lorayne',
        'roger klause', 'michio aoki', 'shigeo futagawa', 'hiroshi satake',
        'tomoyuki shimizu', 'syouma', 'masuda', 'kazuo ishida',
        'norbert ferré', 'yann frisch', 'césar', 'alexander', 'henning nelms',
        'milton', 'stewart james', 'bob hummer', 'max maven', 'phil goldstein',
        'kenneth krenzel', 'marlo', 'verno', 'dai vernon', 'charlie miller',
        'malini', 'hofzinser', 'robert houdin', 'maskelyne', 'devant',
        'kellar', 'thurston', 'houdini', 'blackstone', 'thomas nelson downs',
        't. nelson downs', 'paul morris', 'charlier', 'erpnase', 's.w. erdnase',
        'hugard', 'braue', 'fulves', 'minch', 'kaufman', 'jay', 'ammar',
        'daryl', 'skinner', 'beam', 'james', 'reynolds', 'duffie', 'elmsley',
        'williamson', 'harris', 'fechter', 'jennings', 'maxwell', 'hartman',
        'marlo', 'elmsley', 'walton', 'kane', 'bannon', 'francis', 'fearson',
        'thomas', 'kenner', 'regan', 'racherbaumer', 'lorayne', 'klause',
        'aoki', 'futagawa', 'satake', 'shimizu', 'syouma', 'masuda', 'ishida',
        'ferré', 'frisch', 'césar', 'alexander', 'nelms', 'milton', 'james',
        'hummer', 'maven', 'goldstein', 'krenzel',
    }
    autores.update(autores_base)
    
    # Intentar cargar de cachés existentes
    import os
    base_dir = os.path.dirname(os.path.dirname(__file__))  # magicsearch/
    cache_files = [
        'magia_del_sur_products_cache.json',
        'la_casa_magica_products_cache.json',
        'magos_artesanos_products_cache.json',
        'libros_de_magia_products_cache.json',
        'as_de_magia_products_cache.json',
        'magia_estudio_products_cache.json',
        'gimmick_and_co_products_cache.json',
        'closeupmagicshop_products_cache.json',
    ]
    
    for cache_file in cache_files:
        path = os.path.join(base_dir, cache_file)
        if os.path.exists(path):
            try:
                with open(path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    for p in data:
                        autor = p.get('autores', '')
                        if autor:
                            autores.add(_normalizar(autor))
            except (OSError, json.JSONDecodeError):
                pass
    
    _autores_conocidos_cache = autores
    return autores


def _coincidir_autor_conocido(texto: str) -> Optional[str]:
    """Busca un autor conocido en el texto dado."""
    autores = _cargar_autores_conocidos()
    texto_n = _normalizar(texto)
    for autor in autores:
        if autor in texto_n:
            # Devolver con capitalización original aproximada
            return autor.title()
    return None


def _extraer_autor_libro(titulo: str, descripcion: str = '') -> str:
    """Extrae el autor de un libro a partir del título y descripción."""
    # Patrones comunes: "de Autor", "por Autor", "Autor - Título", "Título (Autor)"
    texto = f'{titulo} {descripcion}'.strip()
    texto_n = _normalizar(texto)
    
    # Primero intentar con autores conocidos
    autor = _coincidir_autor_conocido(texto)
    if autor:
        return autor
    
    # Patrones de extracción
    patrones = [
        r'\bde\s+([A-ZÁÉÍÓÚÑ][a-záéíóúñ]+(?:\s+[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+){0,3})',
        r'\bpor\s+([A-ZÁÉÍÓÚÑ][a-záéíóúñ]+(?:\s+[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+){0,3})',
        r'^([A-ZÁÉÍÓÚÑ][a-záéíóúñ]+(?:\s+[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+){0,3})\s*[-–—]',
        r'\(([A-ZÁÉÍÓÚÑ][a-záéíóúñ]+(?:\s+[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+){0,3})\)',
        r'\bby\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,3})',
    ]
    
    for pat in patrones:
        m = re.search(pat, texto)
        if m:
            candidato = m.group(1).strip()
            if len(candidato) > 2 and len(candidato) < 50:
                return candidato
    
    return ''


def _extraer_autor_casa_magica(titulo: str, descripcion: str = '') -> str:
    """Extracción específica para La Casa Mágica."""
    return _extraer_autor_libro(titulo, descripcion)


def _extraer_autor_as_de_magia(titulo: str, descripcion: str = '') -> str:
    """Extracción específica para As de Magia."""
    return _extraer_autor_libro(titulo, descripcion)


def _extraer_autor_magos_artesanas(titulo: str) -> str:
    """Extracción específica para Magos Artesanos."""
    # En Magos Artesanos el autor suele venir en el título como "Título - Autor"
    if ' - ' in titulo:
        partes = titulo.split(' - ')
        if len(partes) == 2:
            return partes[1].strip()
    return _extraer_autor_libro(titulo, '')


def _extraer_autor_magicaplanet(titulo: str, h1: str, meta_desc: str) -> str:
    """Extracción específica para MagicaPlanet."""
    return _extraer_autor_libro(titulo, meta_desc)


def _extraer_autor_vanishing_inc(subtitulo: str, titulo: str) -> str:
    """Extracción específica para Vanishing Inc."""
    # Vanishing Inc. usa "by Autor" en subtítulo
    if subtitulo:
        m = re.search(r'\bby\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,3})', subtitulo, re.I)
        if m:
            return m.group(1)
    return _extraer_autor_libro(titulo, subtitulo)


def _indice_titulos_autores_as() -> Dict[str, str]:
    """Índice de títulos a autores para As de Magia (desde caché)."""
    import os
    base_dir = os.path.dirname(os.path.dirname(__file__))
    cache_file = os.path.join(base_dir, 'as_de_magia_products_cache.json')
    indice = {}
    if os.path.exists(cache_file):
        try:
            with open(cache_file, 'r', encoding='utf-8') as f:
                for p in json.load(f):
                    if p.get('nombre') and p.get('autores'):
                        indice[_normalizar(p['nombre'])] = p['autores']
        except (OSError, json.JSONDecodeError):
            pass
    return indice


def _indice_autores_libros_otras_caches() -> Dict[str, str]:
    """Índice combinado de autores desde múltiples cachés."""
    import os
    base_dir = os.path.dirname(os.path.dirname(__file__))
    cache_files = [
        'magia_del_sur_products_cache.json',
        'magia_estudio_products_cache.json',
        'gimmick_and_co_products_cache.json',
        'closeupmagicshop_products_cache.json',
    ]
    indice = {}
    for cache_file in cache_files:
        path = os.path.join(base_dir, cache_file)
        if os.path.exists(path):
            try:
                with open(path, 'r', encoding='utf-8') as f:
                    for p in json.load(f):
                        if p.get('url') and p.get('autores'):
                            indice[p['url']] = p['autores']
            except (OSError, json.JSONDecodeError):
                pass
    return indice


def _enriquecer_autores_catalogo(catalogo: List[Dict], cache_file: str) -> List[Dict]:
    """Enriquece un catálogo con autores desde el índice global."""
    indice = _indice_autores_libros_otras_caches()
    for p in catalogo:
        if not p.get('autores') and p.get('url') in indice:
            p['autores'] = indice[p['url']]
    return catalogo


# ─── Detección de libros por tienda ───────────────────────────────────────────

def _es_libro_generico(url: str, nombre: str = '', categorias: str = '') -> bool:
    """Detección genérica de libros."""
    u = (url or '').lower()
    n = (nombre or '').lower()
    c = (categorias or '').lower()
    return any(k in u for k in ['/libro', '/libros', '/book', '/books']) or \
           'libro' in n or 'book' in n or \
           'libro' in c


def _es_libro_tiendamagia(url: str, nombre: str = '') -> bool:
    u = (url or '').lower()
    n = (nombre or '').lower()
    return '/libro' in u or 'libro' in n


def _es_libro_magilandia(url: str, nombre: str = '') -> bool:
    u = (url or '').lower()
    n = (nombre or '').lower()
    return ('libro' in u or ' libro' in f' {n} ' or n.endswith(' libro'))


def _es_libro_ventamagia(url: str, nombre: str = '', categorias: str = '') -> bool:
    u = (url or '').lower()
    n = (nombre or '').lower()
    c = (categorias or '').lower()
    return '/libro' in u or 'libro' in n or 'libro' in c


def _es_libro_alakazam(url: str, nombre: str = '', tipo: str = '') -> bool:
    n = (nombre or '').lower()
    t = (tipo or '').lower()
    return 'book' in n or 'book' in t


def _es_libro_international_magic(url: str, nombre: str = '', tipo: str = '') -> bool:
    n = (nombre or '').lower()
    t = (tipo or '').lower()
    return 'book' in n or 'book' in t


def _es_libro_vanishing_inc(url: str, nombre: str = '', subtitulo: str = '') -> bool:
    n = (nombre or '').lower()
    s = (subtitulo or '').lower()
    return 'book' in n or 'book' in s


def _es_libro_magiacadabra(url: str, nombre: str = '', desc: str = '') -> bool:
    n = (nombre or '').lower()
    d = (desc or '').lower()
    return 'libro' in n or 'book' in n or 'libro' in d or 'páginas' in d


def _es_libro_selecciones_magicas(url: str, nombre: str = '', categorias: str = '') -> bool:
    u = (url or '').lower()
    c = (categorias or '').lower()
    return '/libros' in u or '/libros' in c


def _es_libro_3detrebol(url: str, nombre: str = '', desc: str = '') -> bool:
    n = (nombre or '').lower()
    d = (desc or '').lower()
    return 'libro' in n or 'libro' in d or 'páginas' in d


def _es_libro_tiendatrucosmagia(url: str, nombre: str = '', categorias: str = '') -> bool:
    u = (url or '').lower()
    c = (categorias or '').lower()
    return '/libros' in u or '/libros' in c


def _es_libro_magicus(url: str, nombre: str = '', categorias: str = '') -> bool:
    u = (url or '').lower()
    c = (categorias or '').lower()
    return 'libro' in c


def _es_libro_magicaplanet(url: str) -> bool:
    # MagicaPlanet usa category_id=14 para libros
    return 'id_category=14' in (url or '')


def _es_libro_magos_artesanas(nombre: str, url: str) -> bool:
    n = (nombre or '').lower()
    u = (url or '').lower()
    return 'libro' in n or '/libros' in u


def _es_libro_caballo_del_malo(url: str, nombre: str = '') -> bool:
    u = (url or '').lower()
    n = (nombre or '').lower()
    return '/libro' in u or 'libro' in n


def _es_libro_wonderland_magic(url: str, nombre: str = '') -> bool:
    u = (url or '').lower()
    n = (nombre or '').lower()
    return '/libro' in u or 'libro' in n


def _es_libro_tienda_magia_tamariz(url: str, nombre: str = '') -> bool:
    u = (url or '').lower()
    n = (nombre or '').lower()
    return '/libro' in u or 'libro' in n


# ─── Parsers de precio por tienda ─────────────────────────────────────────────

def _precio_magiacadabra(texto: str) -> str:
    """Extrae precio limpio para MagiaCadabra (Shopify)."""
    if not texto:
        return ''
    t = texto.strip()
    # Buscar patrón de precio europeo: 12,34 € o 1.234,56 €
    m = re.search(r'(\d{1,3}(?:[.,]\d{3})*(?:[.,]\d{2}))\s*€', t.replace('.', '').replace(',', '.'))
    if m:
        return m.group(1).replace('.', ',') + ' €'
    # Fallback: primer número con decimales
    m = re.search(r'(\d+[.,]\d{2})', t)
    if m:
        return m.group(1).replace('.', ',') + ' €'
    return t


def _precio_alakazam(texto: str) -> str:
    """Extrae precio limpio para Alakazam (Shopify)."""
    if not texto:
        return ''
    t = texto.strip()
    m = re.search(r'(\d+[.,]\d{2})', t.replace(',', ''))
    if m:
        val = m.group(1)
        try:
            return f"{float(val):.2f}".replace('.', ',') + ' €'
        except ValueError:
            pass
    return t


def _precio_international_magic(texto: str) -> str:
    """Extrae precio limpio para International Magic (£)."""
    if not texto:
        return ''
    t = texto.strip()
    # Buscar £XX.XX o £XX,XX
    m = re.search(r'£\s*(\d+[.,]\d{2})', t)
    if m:
        val = m.group(1).replace(',', '.')
        try:
            return f"£{float(val):.2f}"
        except ValueError:
            pass
    return t


# ─── Clase base con reintentos (tenacity) ─────────────────────────────────────

T = TypeVar('T')


class BaseScraper:
    """
    Clase base para scrapers con reintentos y rate-limiting configurable.
    Cada tienda debe heredar de esta clase e implementar `buscar` y `obtener_detalles`.
    """
    
    def __init__(self, nombre_tienda: str):
        self.nombre_tienda = nombre_tienda
        self.config = config_tienda(nombre_tienda)
        self.timeout = self.config['timeout']
        self.retries = self.config['retries']
        self.backoff = self.config.get('backoff', 1.0)
    
    @retry(
        stop=stop_after_attempt(3),  # Se sobrescribe en métodos concretos
        wait=wait_exponential(multiplier=1, min=1, max=10),
        retry=retry_if_exception_type((urllib.error.URLError, TimeoutError, ConnectionError)),
        reraise=True
    )
    def _fetch_with_retry(self, url: str, headers: Optional[Dict] = None) -> str:
        """Realiza una petición HTTP con reintentos automáticos."""
        req = urllib.request.Request(
            url,
            headers=headers or {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return resp.read().decode('utf-8', errors='ignore')
    
    def _fetch_html(self, url: str) -> BeautifulSoup:
        """Obtiene y parsea HTML."""
        html = self._fetch_with_retry(url)
        return BeautifulSoup(html, 'html.parser')
    
    def buscar(self, query: str) -> List[Dict[str, Any]]:
        """Busca productos en la tienda. Debe ser implementado por cada scraper."""
        raise NotImplementedError
    
    def obtener_detalles(self, url: str) -> Dict[str, Any]:
        """Obtiene detalles de un producto. Debe ser implementado por cada scraper."""
        raise NotImplementedError


# ─── Utilidades HTTP compartidas ──────────────────────────────────────────────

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


def _curl_cffi_get(url: str, timeout: int = 10, impersonate: str = 'chrome', headers: Optional[Dict] = None) -> Optional[str]:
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