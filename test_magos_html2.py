import urllib.request
import urllib.parse
from bs4 import BeautifulSoup

query = 'espejo'
url = f'https://www.magosartesanos.com/contents/es/search.php?searchphrase={urllib.parse.quote(query)}&start_page=1&searchFormSortBy=R-A&searchFormRootUse=A'

headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}

try:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=10) as resp:
        html = resp.read().decode('utf-8')
        print(f'HTML length: {len(html)}')
        # Print first 5000 chars to understand structure
        print(html[:5000])
except Exception as e:
    print(f'Error: {e}')