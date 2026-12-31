import urllib.request
import urllib.parse

test_urls = [
    'https://www.magosartesanos.com/busqueda?controller=search&s=espejo',
    'https://magiaestudio.com/busqueda?controller=search&s=espejo',
    'https://magicaplanet.com/busqueda?controller=search&s=espejo',
    'https://wonderlandmagic.es/busqueda?controller=search&s=espejo',
    'https://lacasamagica.es/busqueda?controller=search&s=espejo',
    'https://seleccionesmagicas.com/busqueda?controller=search&s=espejo',
    'https://tiendamagia.com/busqueda?controller=search&s=espejo',
    'https://magiacadabra.com/search?q=espejo',
    'https://closeupmagicshop.com/search?q=espejo',
]

headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}

for url in test_urls:
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=10) as resp:
            print(f'✓ {url} - Status: {resp.status}')
    except Exception as e:
        print(f'✗ {url} - Error: {e}')