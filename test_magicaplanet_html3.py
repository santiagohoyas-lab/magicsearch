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
        
        # Find the matching link and its parent structure
        for link in soup.find_all('a', href=True):
            href = link.get('href', '')
            if 'miroir' in href.lower() or 'espejo' in href.lower():
                print(f'Link: {href}')
                print(f'Text: {link.get_text(strip=True)}')
                parent = link.parent
                print(f'Parent: {parent.name if parent else None}')
                print(f'Parent class: {parent.get("class") if parent else None}')
                gp = parent.parent if parent else None
                print(f'Grandparent: {gp.name if gp else None}')
                print(f'Grandparent class: {gp.get("class") if gp else None}')
                print('---')
except Exception as e:
    print(f'Error: {e}')