from scrapers.magos_artesanos import buscar_productos
results = buscar_productos('varita')
print(f'Magos Artesanos (varita): {len(results)} results')
for r in results:
    print(f'  {r["nombre"]} - {r["precio"]}')