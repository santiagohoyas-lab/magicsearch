import urllib.request
import urllib.parse
from bs4 import BeautifulSoup

# Try the quick search endpoint
url = 'https://wonderlandmagic.com/search_quick.asp'
params = {'keyword': 'espejo'}
query_string = urllib.parse.urlencode(params)
full_url = f'{url}?{query_string}'

headers = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
    'Referer': 'https://wonderlandmagic.com/',
    'X-Requested-With': 'XMLHttpRequest',
}

try:
    req = urllib.request.Request(full_url, headers=headers)
    with urllib.request.urlopen(req, timeout=10) as resp:
        html = resp.read().decode('utf-8')
    print(f'Status: {resp.status}')
    print(f'URL: {resp.geturl()}')
    print(f'Length: {len(html)}')
    print(f'Content: {html[:1000]}')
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
    print(f'Content: {html[:1000]}')
except Exception as e:
    print(f'Error: {type(e).__name__}: {e}')