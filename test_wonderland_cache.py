import os, json
cache_file = 'C:\\\\Users\\\\user\\\\Magicsearch\\\\magicsearch\\\\scrapers\\\\wonderland_magic_products_cache.json'
if os.path.exists(cache_file):
    with open(cache_file, 'r', encoding='utf-8') as f:
        data = json.load(f)
    print(f'Cache size: {len(data)}')
    for p in data[:10]:
        print(f'  {p["nombre"]}')
else:
    print('No cache file')