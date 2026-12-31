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
    
    # Look for AJAX endpoints
    ajax_urls = re.findall(r'["\']([^"\']*ajax[^"\']*)["\']', html, re.IGNORECASE)
    for u in ajax_urls:
        print(f'AJAX: {u}')
    
    # Look for form actions
    forms = re.findall(r'action\s*=\s*["\']([^"\']*)["\']', html, re.IGNORECASE)
    for f in forms:
        print(f'Form action: {f}')
    
    # Look for data-url or data-ajax attributes
    data_urls = re.findall(r'data-(?:url|ajax)\s*=\s*["\']([^"\']*)["\']', html, re.IGNORECASE)
    for d in data_urls:
        print(f'Data URL: {d}')

except Exception as e:
    print(f'Error: {e}')