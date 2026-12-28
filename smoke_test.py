"""Comprobación rápida de las 11 tiendas del buscador.

Uso:
    python smoke_test.py
    python smoke_test.py --query "sara"
    python smoke_test.py --tiendas "MagicaPlanet,CloseUpMagicShop" --timeout 30
    python smoke_test.py --json informe_smoke.json

Respeta la configuración por tienda de scraper.py (CONFIG_TIENDAS) y las
variables de entorno MAGICSEARCH_TIMEOUT / MAGICSEARCH_RETRIES.
"""

import argparse
import json
import logging
import sys
import time

import scraper


def _selftest():
    from scraper import _coincide_producto, _normalizar, _consultas_busqueda_tienda
    ok = True
    casos = [
        ('fuera de este mundo', 'Out of This World by Paul Curry', True),
        ('out of this world', 'Fuera de este mundo', True),
        ('moneda mordida', 'Bite Coin', False),  # nombres distintos: no debe forzar match falso
    ]
    for q, titulo, esperado in casos:
        res = bool(_coincide_producto(_normalizar(q), titulo, '', False))
        marca = 'OK' if res == esperado else 'FALLO'
        if res != esperado:
            ok = False
        print(f"[{marca}] coincide '{q}' vs '{titulo}' => {res} (esperado {esperado})")

    consultas = _consultas_busqueda_tienda('fuera de este mundo', 'Vanishing Inc.')
    esperado_alt = any('out of this world' in c.lower() for c in consultas)
    marca = 'OK' if esperado_alt else 'FALLO'
    if not esperado_alt:
        ok = False
    print(f"[{marca}] fallback UK fuera de este mundo incluye 'out of this world' => {consultas[:5]}")

    consultas2 = _consultas_busqueda_tienda('baraja', 'Alakazam')
    esperado_alt2 = any('deck' in c.lower() or 'card' in c.lower() for c in consultas2)
    marca = 'OK' if esperado_alt2 else 'FALLO'
    if not esperado_alt2:
        ok = False
    print(f"[{marca}] fallback UK baraja incluye sinónimo EN => {consultas2[:5]}")

    return 0 if ok else 1


def main():
    parser = argparse.ArgumentParser(description="Smoke test de las tiendas de MagicSearch")
    parser.add_argument("--query", default="gea", help="Término de búsqueda (por defecto: gea)")
    parser.add_argument("--tiendas", default="",
                        help="Lista separada por comas; vacío = todas las tiendas")
    parser.add_argument("--timeout", type=int, default=None,
                        help="Sobreescribe el timeout (segundos) de todas las tiendas")
    parser.add_argument("--retries", type=int, default=None,
                        help="Sobreescribe el número de reintentos")
    parser.add_argument("--json", dest="ruta_json", default=None,
                        help="Guarda el informe en un archivo JSON")
    parser.add_argument("--verbose", action="store_true", help="Muestra avisos de reintentos")
    parser.add_argument("--selftest", action="store_true",
                        help="Ejecuta comprobaciones locales de sinónimos/frases (sin red)")
    args = parser.parse_args()

    if args.selftest:
        return _selftest()

    logging.basicConfig(
        level=logging.WARNING if args.verbose else logging.ERROR,
        format="%(levelname)s %(name)s: %(message)s",
    )

    if args.timeout is not None:
        scraper.CONFIG_POR_DEFECTO['timeout'] = args.timeout
        for cfg in scraper.CONFIG_TIENDAS.values():
            cfg['timeout'] = args.timeout
    if args.retries is not None:
        scraper.CONFIG_POR_DEFECTO['retries'] = args.retries
        for cfg in scraper.CONFIG_TIENDAS.values():
            cfg['retries'] = args.retries

    seleccion = {s.strip() for s in args.tiendas.split(',') if s.strip()}
    tiendas = [(n, fn) for n, fn in scraper.BUSCADORES_TIENDAS
               if not seleccion or n in seleccion]
    if not tiendas:
        print("No se ha reconocido ninguna tienda. Disponibles:")
        for n, _ in scraper.BUSCADORES_TIENDAS:
            print(" -", n)
        return 2

    print(f"Smoke test | query='{args.query}' | tiendas={len(tiendas)}")
    print(f"{'Tienda':<20} {'Estado':<7} {'N':>5} {'Tiempo':>8} {'Intentos':>9}  Detalle")
    print("-" * 92)

    scraper.reiniciar_estado_busqueda()
    inicio_total = time.monotonic()
    filas = []
    for nombre, _ in tiendas:
        cfg = scraper.config_tienda(nombre)
        res = scraper.buscar_en_tienda(nombre, args.query)
        info = scraper.estado_ultima_busqueda().get(nombre, {})
        estado = 'OK' if isinstance(res, list) else 'FALLO'
        n = len(res) if isinstance(res, list) else 0
        detalle = '' if isinstance(res, list) else str(res)
        if len(detalle) > 46:
            detalle = detalle[:43] + '...'
        fila = {
            'tienda': nombre,
            'estado': estado,
            'resultados': n,
            'segundos': info.get('segundos'),
            'intentos': info.get('intentos'),
            'timeout': cfg['timeout'],
            'detalle': detalle,
        }
        filas.append(fila)
        print(f"{nombre:<20} {estado:<7} {n:>5} {fila['segundos'] or 0:>7.2f}s "
              f"{fila['intentos'] or 1:>9}  {detalle}")

    fallidas = [f for f in filas if f['estado'] == 'FALLO']
    total_seg = round(time.monotonic() - inicio_total, 2)
    print("-" * 92)
    print(f"Total: {sum(f['resultados'] for f in filas)} resultado(s) | "
          f"{len(filas) - len(fallidas)} OK, {len(fallidas)} fallidas | {total_seg} s")

    if args.ruta_json:
        with open(args.ruta_json, 'w', encoding='utf-8') as f:
            json.dump({'query': args.query, 'segundos': total_seg, 'tiendas': filas},
                      f, ensure_ascii=False, indent=2)
        print(f"Informe guardado en {args.ruta_json}")

    return 1 if fallidas else 0


if __name__ == '__main__':
    sys.exit(main())
