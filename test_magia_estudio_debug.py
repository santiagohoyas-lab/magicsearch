from scrapers.magia_estudio import _buscar_en_sitio_magia_estudio
results = _buscar_en_sitio_magia_estudio('espejo')
print(f'Type: {type(results)}')
if isinstance(results, str):
    print(f'Error: {results}')
else:
    print(f'Results: {len(results)}')
    for r in results[:10]:
        print(f'  {r["nombre"]} - {r["precio"]}')