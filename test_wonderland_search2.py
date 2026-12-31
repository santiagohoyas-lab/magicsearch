import urllib.request
import urllib.parse
from bs4 import BeautifulSoup

# Try the search form as it would be submitted from the homepage
url = 'https://wonderlandmagic.com/search.asp'
params = {'keyword': 'espejo'}
query_string = urllib.parse.urlencode(params)
full_url = f'{url}?{query_string}'

headers = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
    'Referer': 'https://wonderlandmagic.com/',
}

try:
    req = urllib.request.Request(full_url, headers=headers)
    with urllib.request.urlopen(req, timeout=10) as resp:
        html = resp.read().decode('utf-8')
    print(f'Status: {resp.status}')
    print(f'URL: {resp.geturl()}')
    soup = BeautifulSoup(html, 'html.parser')
    print(f'Title: {soup.title.string if soup.title else "No title"}')
    
    # Check for products
    for selector in ['.product', '.item', 'article', 'table tr', 'tr']:
        items = soup.select(selector)
        if items:
            print(f'  {selector}: {len(items)} items')
            if len(items) > 0:
                print(f'  First: {str(items[0])[:300]}')
            break
    
    # Check if it's a WAF/block page
    if 'blocked' in html.lower() or 'captcha' in html.lower() or 'waf' in html.lower() or 'access denied' in html.lower():
        print('  WARNING: Possible WAF/block page')
    
except Exception as e:
    print(f'Error: {type(e).__name__}: {e}')

# Also try POST
print('\n--- Trying POST ---')
data = urllib.parse.urlencode({'keyword': 'espejo'}).encode()
req = urllib.request.Request(url, data=data, headers=headers, method='POST')
try:
    with urllib.request.urlopen(req, timeout=10) as resp:
        html = resp.read().decode('utf-8')
    print(f'Status: {resp.status}')
    print(f'URL: {resp.geturl()}')
except Exception as e:
    print(f'Error: {type(e).__name__}: {e}')