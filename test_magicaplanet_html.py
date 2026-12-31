import urllib.request
import urllib.parse
from bs4 import BeautifulSoup

url = 'https://magicaplanet.com/800magicatalog.php'
data = urllib.parse.urlencode({'rec': 'espejo', 'go': 'Voir d\'autres résultats', 'recdet': '1', 'ouet': 'et'}).encode()

headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
           'Content-Type': 'application/x-www-form-urlencoded',
           'Referer': 'https://magicaplanet.com/'}

try:
    req = urllib.request.Request(url, data=data, headers=headers, method='POST')
    with urllib.request.urlopen(req, timeout=10) as resp:
        html = resp.read().decode('utf-8')
        soup = BeautifulSoup(html, 'html.parser')
        
        # Find product containers
        for selector in ['article.product-miniature', '.js-product-miniature', '.product-miniature', '.product-item', 'article.product', '.product']:
            els = soup.select(selector)
            if els:
                print(f'{selector}: {len(els)} elements')
                if len(els) > 0:
                    print(f'  First: {str(els[0])[:500]}')
                break
        
        # Also check for product links
        links = soup.find_all('a', href=True)
        product_links = [l for l in links if 'product' in l.get('href', '').lower() or 'produit' in l.get('href', '').lower()]
        print(f'\nProduct links: {len(product_links)}')
        for l in product_links[:5]:
            href = l.get('href')
            text = l.get_text(strip=True)
            print(f'  {href}: {text[:100]}')
except Exception as e:
    print(f'Error: {e}')