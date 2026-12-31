import urllib.request
import urllib.parse
import re

query = 'espejo'
url = f'https://www.magosartesanos.com/contents/es/search.php?searchphrase={urllib.parse.quote(query)}&start_page=1&searchFormSortBy=R-A&searchFormRootUse=A'

headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}

try:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=10) as resp:
        html = resp.read().decode('utf-8')
    
    # Look for searchURL variable
    search_urls = re.findall(r'searchURL\s*=\s*["\']([^"\']*)["\']', html)
    for u in search_urls:
        print(f'searchURL: {u}')
    
    # Look for any URL patterns in JS
    js_urls = re.findall(r'["\']([^"\']*\.php[^"\']*)["\']', html)
    for u in js_urls:
        if 'search' in u.lower() or 'ajax' in u.lower() or 'product' in u.lower():
            print(f'JS URL: {u}')

except Exception as e:
    print(f'Error: {e}')