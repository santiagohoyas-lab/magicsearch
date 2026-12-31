from scrapers.magicaplanet import _buscar_en_sitio_magicaplanet, _normalizar, _coincide_producto, _es_libro_magicaplanet

results = _buscar_en_sitio_magicaplanet('espejo')
print(f'Raw results: {len(results)}')

termino = _normalizar('espejo')
print(f'Normalized term: "{termino}"')

def coincide(item):
    titulo = item.get('nombre', '')
    return _coincide_producto(termino, titulo, '', _es_libro_magicaplanet(item.get('url', '')))

filtered = [p for p in results if coincide(p)]
print(f'Filtered: {len(filtered)}')

# Show first few raw results
for r in results[:5]:
    print(f'  {r["nombre"][:60]}')