import urllib.request
import json
import os
import re
from bs4 import BeautifulSoup
from scrapers.base import _normalizar, _extraer_autor_libro, _es_libro_magos_artesanas

url = 'https://www.magosartesanos.com/'
headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}

try:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=10) as resp:
        html = resp.read().decode('utf-8')
    soup = BeautifulSoup(html, 'html.parser')
    
    catalogo = []
    seen = set()
    
    for link in soup.find_all('a', href=True):
        href = link.get('href')
        text = link.get_text(strip=True)
        
        # Product links follow pattern: contents/es/p<ID>_<name>.html
        # Only keep links with actual product names (not empty, not "Haga click aquí")
        if (href.startswith('contents/es/p') and '_' in href 
            and text and not text.startswith('Haga') and not text.startswith('click')):
            if href in seen:
                continue
            seen.add(href)
            
            if not href.startswith('http'):
                href = 'https://www.magosartesanos.com/' + href
            
            nombre = text
            
            # Try to find price in the same container
            price = 'Consultar'
            container = link.find_parent(['div', 'td', 'tr', 'article', 'li'])
            if container:
                container_text = container.get_text()
                price_match = re.search(r'(\d+[.,]\d{2})\s*€', container_text)
                if price_match:
                    price = price_match.group(1) + ' €'
            
            es_libro = _es_libro_magos_artesanas(nombre, href)
            autores = _extraer_autor_libro(nombre) if es_libro else ''
            
            catalogo.append({
                'nombre': nombre,
                'precio': price,
                'url': href,
                'imagen': '',
                'stock': 'Consultar',
                'en_stock': True,
                'tienda': 'Magos Artesanos',
                'es_libro': es_libro,
                'autores': autores
            })
    
    print(f'Found {len(catalogo)} products')
    
    # Save cache
    cache_file = os.path.join(os.path.dirname(__file__), 'scrapers', 'magos_artesanos_products_cache.json')
    with open(cache_file, 'w', encoding='utf-8') as f:
        json.dump(catalogo, f, ensure_ascii=False, indent=2)
    print(f'Cache saved to {cache_file}')
    
    # Show all
    for p in catalogo:
        print(f'  {p["nombre"][:60]} - {p["precio"]}')

except Exception as e:
    print(f'Error: {e}')
    import traceback
    traceback.print_exc()