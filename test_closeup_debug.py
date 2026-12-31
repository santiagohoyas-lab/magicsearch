from scrapers.closeupmagicshop import _buscar_en_sitio_closeupmagicshop
results = _buscar_en_sitio_closeupmagicshop('espejo')
print(f'Type: {type(results)}')
if isinstance(results, str):
    print(f'Error: {results}')
else:
    print(f'Results: {len(results)}')
    for r in results[:10]:
        print(f'  {r["nombre"]} - {r["precio"]}')