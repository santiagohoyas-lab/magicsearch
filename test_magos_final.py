from scrapers.magos_artesanos import buscar_productos
results = buscar_productos('espejo')
print(f'Magos Artesanos: {len(results)} results')
for r in results:
    print(f'  {r["nombre"]}')