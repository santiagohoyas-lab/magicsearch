import urllib.request
import urllib.parse
from bs4 import BeautifulSoup

# Try the quick search endpoint with different paths
urls = [
    'https://wonderlandmagic.com/search_quick.asp',
    'https://wonderlandmagic.com/contents/search_quick.asp',
    'https://wonderlandmagic.com/inc/search_quick.asp',
]

headers = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
    'Referer': 'https://wonderlandmagic.com/',
    'X-Requested-With': 'XMLHttpRequest',
}

for url in urls:
    params = {'keyword': 'espejo'}
    query_string = urllib.parse.urlencode(params)
    full_url = f'{url}?{query_string}'
    
    try:
        req = urllib.request.Request(full_url, headers=headers)
        with urllib.request.urlopen(req, timeout=10) as resp:
            html = resp.read().decode('utf-8')
        print(f'✓ {url} - Status: {resp.status}')
        print(f'  Content: {html[:500]}')
    except Exception as e:
        print(f'✗ {url} - Error: {type(e).__name__}: {e}')

# Also check the actual homepage for product listings to understand structure
print('\n--- Checking category pages ---')
cat_urls = [
    'https://wonderlandmagic.com/categoria.asp?cat=',
    'https://wonderlandmagic.com/catalogo.asp',
    'https://wonderlandmagic.com/productos.asp',
]
for url in cat_urls:
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=10) as resp:
            html = resp.read().decode('utf-8')
        print(f'✓ {url} - Status: {resp.status}')
        soup = BeautifulSoup(html, 'html.parser')
        print(f'  Title: {soup.title.string if soup.title else "No title"}')
    except Exception as e:
        print(f'✗ {url} - Error: {type(e).__name__}: {e}')