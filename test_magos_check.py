from scrapers.magos_artesanos import buscar_productos
results = buscar_productos('')
print(f'Total cached: {len(results)}')
for r in results:
    nombre = r['nombre'].lower()
    if 'espejo' in nombre or 'miroir' in nombre or 'mirror' in nombre:
        print(f'MATCH: {r["nombre"]}')