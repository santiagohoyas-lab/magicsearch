import urllib.request
from bs4 import BeautifulSoup

url = 'https://www.magosartesanos.com/'
headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}

try:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=10) as resp:
        html = resp.read().decode('utf-8')
    soup = BeautifulSoup(html, 'html.parser')
    
    # Find navigation links
    for link in soup.find_all('a', href=True):
        href = link.get('href')
        text = link.get_text(strip=True)
        if any(kw in href.lower() for kw in ['libro', 'cartomagia', 'moneda', 'mentalismo', 'teoria', 'categoria', 'category']):
            print(f'{href}: {text}')
    
    print('\n--- All links with "libro" or "categoria" ---')
    for link in soup.find_all('a', href=True):
        href = link.get('href')
        text = link.get_text(strip=True)
        if 'libro' in href.lower() or 'categoria' in href.lower() or 'category' in href.lower():
            print(f'{href}: {text}')

except Exception as e:
    print(f'Error: {e}')