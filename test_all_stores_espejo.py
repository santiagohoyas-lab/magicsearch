import time
from scrapers.registry import BUSCADORES_TIENDAS

query = 'espejo'
print(f'Testing all stores with query: "{query}"\n')

for tienda, fn in BUSCADORES_TIENDAS.items():
    inicio = time.time()
    try:
        resultados = fn(query)
        duracion = time.time() - inicio
        if isinstance(resultados, list):
            print(f'✓ {tienda}: {len(resultados)} results ({duracion:.2f}s)')
            for r in resultados[:3]:
                print(f'    - {r["nombre"][:60]} - {r["precio"]}')
            if len(resultados) > 3:
                print(f'    ... and {len(resultados) - 3} more')
        else:
            print(f'✗ {tienda}: ERROR - {resultados} ({duracion:.2f}s)')
    except Exception as e:
        duracion = time.time() - inicio
        print(f'✗ {tienda}: EXCEPTION - {type(e).__name__}: {e} ({duracion:.2f}s)')
    print()