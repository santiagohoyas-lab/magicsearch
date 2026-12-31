from scrapers.magia_estudio import buscar_productos
results = buscar_productos('espejo')
print(f'Magia Estudio: {len(results)} results')
for r in results:
    print(f'  {r["nombre"]} - {r["precio"]}')