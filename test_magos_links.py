import urllib.request
from bs4 import BeautifulSoup

url = 'https://www.magosartesanos.com/'
headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}

try:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=10) as resp:
        html = resp.read().decode('utf-8')
    soup = BeautifulSoup(html, 'html.parser')
    
    for link in soup.find_all('a', href=True):
        href = link.get('href')
        text = link.get_text(strip=True)
        if href.startswith('contents/es/p') and '_' in href:
            print(f'href: {href}')
            print(f'text: "{text}"')
            print(f'link HTML: {str(link)[:200]}')
            print('---')

except Exception as e:
    print(f'Error: {e}')
    import traceback
    traceback.print_exc()