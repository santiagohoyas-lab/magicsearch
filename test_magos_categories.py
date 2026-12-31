import urllib.request
import urllib.parse
from bs4 import BeautifulSoup

# Test category pages
categories = ['libros', 'libros-de-magia', 'teoria-y-historia', 'cartomagia', 'monedas', 'mentalismo']

headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}

for cat in categories:
    url = f'https://www.magosartesanos.com/{cat}?page=1'
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=10) as resp:
            html = resp.read().decode('utf-8')
        soup = BeautifulSoup(html, 'html.parser')
        
        # Try different selectors
        for selector in ['.product-miniature', '.product-item', 'article.product', '.product', '[itemtype*="Product"]']:
            items = soup.select(selector)
            if items:
                print(f'{cat}: {selector} -> {len(items)} items')
                break
        else:
            print(f'{cat}: NO ITEMS FOUND')
            
    except Exception as e:
        print(f'{cat}: ERROR - {e}')