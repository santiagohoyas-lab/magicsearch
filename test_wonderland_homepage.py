import urllib.request
from bs4 import BeautifulSoup

url = 'https://wonderlandmagic.com/'
headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}

try:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=10) as resp:
        html = resp.read().decode('utf-8')
    soup = BeautifulSoup(html, 'html.parser')
    
    # Print all forms in detail
    forms = soup.find_all('form')
    for i, form in enumerate(forms):
        print(f'Form {i}:')
        print(f'  action: {form.get("action")}')
        print(f'  method: {form.get("method", "GET")}')
        for inp in form.find_all('input'):
            print(f'  input: name={inp.get("name")}, type={inp.get("type")}, value={inp.get("value")}')
    
    # Check for JavaScript search
    scripts = soup.find_all('script')
    for script in scripts:
        if script.string and ('search' in script.string.lower() or 'keyword' in script.string.lower()):
            print(f'\nScript with search: {script.string[:500]}')

except Exception as e:
    print(f'Error: {e}')