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
        
        # Find all article elements
        articles = soup.find_all('article')
        print(f'Found {len(articles)} articles')
        
        for i, article in enumerate(articles[:5]):
            print(f'\n--- Article {i} ---')
            print(f'Classes: {article.get("class")}')
            print(f'HTML: {str(article)[:1000]}')
except Exception as e:
    print(f'Error: {e}')