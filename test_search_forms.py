import urllib.request
from bs4 import BeautifulSoup

urls = [
    'https://www.magosartesanos.com/',
    'https://magicaplanet.com/',
]

headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}

for url in urls:
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=10) as resp:
            html = resp.read().decode('utf-8')
            soup = BeautifulSoup(html, 'html.parser')
            
            # Find search forms
            forms = soup.find_all('form')
            for form in forms:
                action = form.get('action', '')
                method = form.get('method', 'GET')
                inputs = form.find_all('input')
                print(f'--- {url} ---')
                print(f'  Form action: {action}, method: {method}')
                for inp in inputs:
                    name = inp.get('name')
                    itype = inp.get('type')
                    value = inp.get('value')
                    print(f'    Input: name={name}, type={itype}, value={value}')
            
            # Also look for search links
            for a in soup.find_all('a', href=True):
                href = a.get('href', '')
                if 'search' in href.lower() or 'busqueda' in href.lower() or 'buscar' in href.lower():
                    print(f'  Search link: {href}')
    except Exception as e:
        print(f'Error for {url}: {e}')
    print()