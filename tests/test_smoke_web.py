import os
import sys

# Evitar descargas/threads de arranque durante el test.
os.environ.setdefault('MAGICSEARCH_SKIP_STARTUP', '1')

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import scraper  # noqa: E402
scraper.iniciar_instalacion_chromium = lambda: None
scraper._lanzar_sync_catalogo_magilandia = lambda: None

from fastapi.testclient import TestClient  # noqa: E402
import main  # noqa: E402


def fake_buscar_en_tienda(nombre, query):
    return [{
        'nombre': f'Producto {query} ({nombre})',
        'titulo_completo': f'Producto {query} ({nombre})',
        'precio': '10,00 €',
        'url': f'https://example.com/{nombre.lower().replace(" ", "-")}',
        'imagen': '',
        'stock': 'En stock',
        'en_stock': True,
        'tienda': nombre,
        'es_libro': False,
        'autores': '',
    }]


def test_home_ok():
    c = TestClient(main.app)
    r = c.get('/')
    assert r.status_code == 200
    assert 'MagicSearch' in r.text
    assert 'Todas las tiendas de España' in r.text
    assert 'name="q"' in r.text
    # Por defecto no debe auto-lanzar búsqueda
    assert 'htmx.trigger' not in r.text


def test_health_ok():
    c = TestClient(main.app)
    r = c.get('/health')
    assert r.status_code == 200
    data = r.json()
    assert data['ok'] is True


def test_shared_url_prefills_and_autoruns():
    c = TestClient(main.app)
    r = c.get('/?q=tamariz&tiendas=TiendaMagia&solo_stock=1')
    assert r.status_code == 200
    assert 'tamariz' in r.text.lower()
    assert 'htmx.trigger' in r.text


def test_buscar_returns_results_and_push_url():
    original = main.buscar_en_tienda
    main.buscar_en_tienda = fake_buscar_en_tienda
    try:
        c = TestClient(main.app)
        r = c.post('/buscar', data={
            'q': 'ascanio',
            'tiendas': ['TiendaMagia'],
            'tipo': 'Todos',
            'orden': 'Nombre (A-Z)',
            'vista': 'Agrupada por producto',
            'gbp_modo': 'auto',
            'gbp_a_eur_manual': '1.15',
            'max_por_tienda': '0',
            'precio_min': '0',
            'precio_max': '0',
            'forzar': '1',
        })
        assert r.status_code == 200
        assert 'Producto ascanio (TiendaMagia)' in r.text
        assert 'HX-Push-Url' in r.headers
        assert 'q=ascanio' in r.headers['HX-Push-Url']
        assert 'tiendas=TiendaMagia' in r.headers['HX-Push-Url']
    finally:
        main.buscar_en_tienda = original


def test_progreso_json():
    c = TestClient(main.app)
    r = c.get('/progreso')
    assert r.status_code == 200
    data = r.json()
    assert 'total' in data and 'completadas' in data and 'detalle' in data


if __name__ == '__main__':
    tests = [
        test_home_ok,
        test_health_ok,
        test_shared_url_prefills_and_autoruns,
        test_buscar_returns_results_and_push_url,
        test_progreso_json,
    ]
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
