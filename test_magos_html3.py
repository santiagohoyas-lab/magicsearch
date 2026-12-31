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
        
        # Search for product data patterns
        patterns = [
            'ProductLoop',
            'product.*?name',
            '"name":',
            '"title":',
            'product.*?price',
            'sf_product',
        ]
        
        for pattern in patterns:
            matches = re.findall(pattern, html, re.IGNORECASE)
            if matches:
                print(f'Pattern {pattern}: {len(matches)} matches')
        
        # Look for JSON data
        json_matches = re.findall(r'\{[^{}]*"name"[^{}]*\}', html)
        for m in json_matches[:10]:
            print(f'JSON: {m[:200]}')
            
        # Check for JavaScript arrays with products
        js_arrays = re.findall(r'var\s+\w+\s*=\s*\[.*?\]', html, re.DOTALL)
        for arr in js_arrays[:5]:
            print(f'JS Array: {arr[:300]}')
            
except Exception as e:
    print(f'Error: {e}')