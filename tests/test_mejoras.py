import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core import formatear_precio_display, VISTAS
from scraper import _coincide_producto, _normalizar, _precio_magiacadabra


def test_formatear_precio_display():
    assert formatear_precio_display('12.34 EUR') == '12,34 EUR'
    assert formatear_precio_display('$44.00 USD') == '$44,00 USD'
    assert formatear_precio_display('39,90 €') == '39,90 €'
    assert formatear_precio_display('1.299,00 €') == '1.299,00 €'
    assert formatear_precio_display('Consultar') == 'Consultar'
    assert formatear_precio_display('') == 'Consultar'


def test_coincidencia_singular_plural():
    termino = _normalizar('acto no trucos')
    assert _coincide_producto(termino, 'Actos, no trucos, de Luis Olmedo', '', False)
    termino2 = _normalizar('actos no trucos')
    assert _coincide_producto(termino2, 'Actos, no trucos, de Luis Olmedo', '', False)
    # no romper nombres propios/casos normales
    assert _coincide_producto(_normalizar('luis olmedo'), 'Actos, no trucos, de Luis Olmedo', '', False)


def test_precio_magiacadabra():
    assert _precio_magiacadabra('€39,90 EUR') == '39,90 €'
    # USD geolocalizado: al menos no rompe (la fuente se fuerza a EUR)
    assert _precio_magiacadabra('$44.00 USD') == '$44.00 USD' or '44' in _precio_magiacadabra('$44.00 USD')


def test_vista_unica():
    assert VISTAS == ['Agrupada por producto']


if __name__ == '__main__':
    tests = [test_formatear_precio_display, test_coincidencia_singular_plural, test_precio_magiacadabra, test_vista_unica]
    failed = 0
    for t in tests:
        try:
            t()
            print(f'OK  {t.__name__}')
        except Exception as e:
            failed += 1
            print(f'FAIL {t.__name__}: {e}')
    if failed:
        sys.exit(1)
    print(f'{len(tests)} tests OK')
