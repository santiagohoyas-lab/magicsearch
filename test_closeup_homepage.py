import urllib.request
from bs4 import BeautifulSoup

url = 'https://closeupmagicshop.com/'
headers = {'User-Agent': 'Mozilla/5.0'}
try:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=10) as resp:
        html = resp.read().decode('utf-8')
    print(f'Status: {resp.status}')
    print(f'Final URL: {resp.geturl()}')
    soup = BeautifulSoup(html, 'html.parser')
    print(f'Title: {soup.title.string if soup.title else "No title"}')
    # Check for search form
    forms = soup.find_all('form')
    for f in forms:
        action = f.get('action', '')
        method = f.get('method', 'GET')
        print(f'Form: action={action}, method={method}')
        for inp in f.find_all('input'):
            print(f'  Input: name={inp.get("name")}, type={inp.get("type")}')
except Exception as e:
    print(f'Error: {type(e).__name__}: {e}')