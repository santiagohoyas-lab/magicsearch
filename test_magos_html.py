import urllib.request
import urllib.parse
from bs4 import BeautifulSoup

query = 'espejo'
url = f'https://www.magosartesanos.com/contents/es/search.php?searchphrase={urllib.parse.quote(query)}&start_page=1&searchFormSortBy=R-A&searchFormRootUse=A'

headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}

try:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=10) as resp:
        html = resp.read().decode('utf-8')
        soup = BeautifulSoup(html, 'html.parser')
        
        # Find product containers
        products = soup.select('.product-miniature, .product-item, article.product')
        print(f'Found {len(products)} products with standard selectors')
        
        # Try other selectors
        for selector in ['.product', '.product-card', '.item-product', 'li.product', 'div.product']:
            els = soup.select(selector)
            if els:
                print(f'  {selector}: {len(els)} elements')
                if len(els) > 0:
                    print(f'    First: {str(els[0])[:500]}')
                break
        
        # Look for any links with product info
        links = soup.find_all('a', href=True)
        product_links = [l for l in links if '/product' in l.get('href', '') or 'product' in l.get('href', '').lower()]
        print(f'\nProduct links: {len(product_links)}')
        for l in product_links[:5]:
            print(f'  {l.get("href")}: {l.get_text(strip=True)[:100]}')
            
except Exception as e:
    print(f'Error: {e}')