import os, json
cache_file = 'C:\\Users\\user\\Magicsearch\\magicsearch\\scrapers\\magos_artesanos_products_cache.json'
print(f'Exists: {os.path.exists(cache_file)}')
if os.path.exists(cache_file):
    with open(cache_file, 'r', encoding='utf-8') as f:
        data = json.load(f)
    print(f'Cache size: {len(data)}')
    for p in data[:5]:
        print(f'  {p["nombre"]}')