from scrapers.magicaplanet import _buscar_en_sitio_magicaplanet
results = _buscar_en_sitio_magicaplanet('espejo')
for r in results:
    nombre = r['nombre'].lower()
    if 'miroir' in nombre or 'espejo' in nombre or 'mirror' in nombre:
        print(f'MATCH: {r["nombre"]}')