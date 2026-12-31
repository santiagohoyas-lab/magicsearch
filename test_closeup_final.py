from scrapers.closeupmagicshop import buscar_productos
results = buscar_productos('espejo')
print(f'CloseUpMagicShop: {len(results)} results')
for r in results:
    print(f'  {r["nombre"]} - {r["precio"]}')