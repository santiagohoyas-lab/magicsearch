import urllib.request
from bs4 import BeautifulSoup

# Try different search URLs
urls = [
    'https://wonderlandmagic.com/search.asp?keyword=espejo',
    'https://wonderlandmagic.com/busqueda?search=espejo',
    'https://wonderlandmagic.com/search?q=espejo',
    'https://wonderlandmagic.com/buscar?keyword=espejo',
]

headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}

for url in urls:
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=10) as resp:
            html = resp.read().decode('utf-8')
        print(f'✓ {url} - Status: {resp.status}')
        soup = BeautifulSoup(html, 'html.parser')
        # Check for products
        for selector in ['.product', '.item', 'article', 'table tr']:
            items = soup.select(selector)
            if items:
                print(f'  {selector}: {len(items)} items')
                break
    except Exception as e:
        print(f'✗ {url} - Error: {type(e).__name__}: {e}')

# Also check homepage for search form
print('\n--- Checking homepage for search form ---')
url = 'https://wonderlandmagic.com/'
try:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=10) as resp:
        html = resp.read().decode('utf-8')
    soup = BeautifulSoup(html, 'html.parser')
    forms = soup.find_all('form')
    for form in forms:
        action = form.get('action', '')
        method = form.get('method', 'GET')
        inputs = form.find_all('input')
        print(f'Form: action={action}, method={method}')
        for inp in inputs:
            print(f'  Input: name={inp.get("name")}, type={inp.get("type")}')
except Exception as e:
    print(f'Error: {e}')