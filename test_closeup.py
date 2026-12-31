import urllib.request
import json

# Test CloseUpMagicShop products.json API
url = 'https://closeupmagicshop.com/products.json'

headers = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
    'Accept': 'application/json',
}

try:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        print(f'Status: {resp.status}')
        data = json.loads(resp.read().decode('utf-8'))
        products = data.get('products', [])
        print(f'Products: {len(products)}')
        for p in products[:3]:
            title = p.get('title')
            handle = p.get('handle')
            print(f'  {title}: {handle}')
except Exception as e:
    print(f'Error: {type(e).__name__}: {e}')