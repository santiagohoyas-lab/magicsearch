from scrapers.base import _normalizar

print(f'Normalized "espejo": "{_normalizar("espejo")}"')
print(f'Normalized "Miroir": "{_normalizar("Miroir")}"')
print(f'Normalized "Boite Miroir à Monter": "{_normalizar("Boite Miroir à Monter")}"')
print(f'Normalized "espejo" in "Boite Miroir à Monter": {"espejo" in _normalizar("Boite Miroir à Monter")}')

# Test with accents
print(f'Normalized "mirror": "{_normalizar("mirror")}"')
print(f'Normalized "miroir": "{_normalizar("miroir")}"')