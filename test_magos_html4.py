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
        
        # Look for AJAX endpoints or API URLs
        urls = re.findall(r'"(https?://[^"<>]*)"', html)
        for u in urls:
            if 'api' in u.lower() or 'ajax' in u.lower() or 'search' in u.lower() or 'product' in u.lower():
                print(f'API/AJAX URL: {u}')
        
        # Look for form actions or data URLs
        forms = re.findall(r'action\s*=\s*["\']([^"\']*)["\']', html, re.IGNORECASE)
        for f in forms:
            print(f'Form action: {f}')
            
        # Look for sf.js or loader.js which might contain API endpoints
        for line in html.split('\n'):
            if 'sf.js' in line or 'loader.js' in line or 'ajax' in line.lower():
                print(f'JS: {line.strip()}')
            
except Exception as e:
    print(f'Error: {e}')