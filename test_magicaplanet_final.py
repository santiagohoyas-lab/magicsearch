from scrapers.magicaplanet import buscar_productos
results = buscar_productos('espejo')
print(f'MagicaPlanet: {len(results)} results')
for r in results:
    print(f'  {r["nombre"]}')