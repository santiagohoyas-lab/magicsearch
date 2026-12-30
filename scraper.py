"""
MagicSearch Scraper - Compatibility layer.

This module re-exports the public API from the modular scrapers package
to maintain backwards compatibility with existing imports.
"""

# Import from the scrapers package (absolute import works both ways)
from scrapers import (
    # Config
    CONFIG_POR_DEFECTO,
    CONFIG_TIENDAS,
    config_tienda,
    timeout_tienda,
    # Normalización y coincidencia
    _normalizar,
    _compactar,
    _coincide_producto,
    _coincide_termino,
    _consultas_busqueda_tienda,
    _variantes_sinonimo_termino,
    # Autores
    _cargar_autores_conocidos,
    _coincidir_autor_conocido,
    _extraer_autor_libro,
    _extraer_autor_casa_magica,
    _extraer_autor_as_de_magia,
    _extraer_autor_magos_artesanas,
    _extraer_autor_magicaplanet,
    _extraer_autor_vanishing_inc,
    _indice_titulos_autores_as,
    _indice_autores_libros_otras_caches,
    _enriquecer_autores_catalogo,
    # Detección libros
    _es_libro_generico,
    _es_libro_tiendamagia,
    _es_libro_magilandia,
    _es_libro_ventamagia,
    _es_libro_alakazam,
    _es_libro_international_magic,
    _es_libro_vanishing_inc,
    _es_libro_magiacadabra,
    _es_libro_selecciones_magicas,
    _es_libro_3detrebol,
    _es_libro_tiendatrucosmagia,
    _es_libro_magicus,
    _es_libro_magicaplanet,
    _es_libro_magos_artesanas,
    _es_libro_caballo_del_malo,
    _es_libro_wonderland_magic,
    _es_libro_tienda_magia_tamariz,
    # Precios
    _precio_magiacadabra,
    _precio_alakazam,
    _precio_international_magic,
    # Base
    BaseScraper,
    # HTTP
    _curl_cffi_get,
    _HEADERS_NAVEGADOR,
    # Registro y funciones principales
    BUSCADORES_TIENDAS,
    buscar_en_tienda,
    buscar_productos,
    obtener_detalles_producto,
    estado_ultima_busqueda,
    reiniciar_estado_busqueda,
    _lanzar_sync_catalogo_magilandia,
    iniciar_instalacion_chromium,
)

__all__ = [
    # Config
    'CONFIG_POR_DEFECTO',
    'CONFIG_TIENDAS',
    'config_tienda',
    'timeout_tienda',
    # Normalización y coincidencia
    '_normalizar',
    '_compactar',
    '_coincide_producto',
    '_coincide_termino',
    '_consultas_busqueda_tienda',
    '_variantes_sinonimo_termino',
    # Autores
    '_cargar_autores_conocidos',
    '_coincidir_autor_conocido',
    '_extraer_autor_libro',
    '_extraer_autor_casa_magica',
    '_extraer_autor_as_de_magia',
    '_extraer_autor_magos_artesanas',
    '_extraer_autor_magicaplanet',
    '_extraer_autor_vanishing_inc',
    '_indice_titulos_autores_as',
    '_indice_autores_libros_otras_caches',
    '_enriquecer_autores_catalogo',
    # Detección libros
    '_es_libro_generico',
    '_es_libro_tiendamagia',
    '_es_libro_magilandia',
    '_es_libro_ventamagia',
    '_es_libro_alakazam',
    '_es_libro_international_magic',
    '_es_libro_vanishing_inc',
    '_es_libro_magiacadabra',
    '_es_libro_selecciones_magicas',
    '_es_libro_3detrebol',
    '_es_libro_tiendatrucosmagia',
    '_es_libro_magicus',
    '_es_libro_magicaplanet',
    '_es_libro_magos_artesanas',
    '_es_libro_caballo_del_malo',
    '_es_libro_wonderland_magic',
    '_es_libro_tienda_magia_tamariz',
    # Precios
    '_precio_magiacadabra',
    '_precio_alakazam',
    '_precio_international_magic',
    # Base
    'BaseScraper',
    # HTTP
    '_curl_cffi_get',
    '_HEADERS_NAVEGADOR',
    # Registro y funciones principales
    'BUSCADORES_TIENDAS',
    'buscar_en_tienda',
    'buscar_productos',
    'obtener_detalles_producto',
    'estado_ultima_busqueda',
    'reiniciar_estado_busqueda',
    '_lanzar_sync_catalogo_magilandia',
    'iniciar_instalacion_chromium',
]