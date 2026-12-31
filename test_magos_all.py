from scrapers.magos_artesanos import buscar_productos

# Test with empty query to get all
results = buscar_productos('')
print(f'Total cached: {len(results)}')
for r in results:
    print(f'  {r["nombre"]}')