#!/usr/bin/env python3
"""Build cache for Magia Estudio by scraping category pages."""

import os
import json
import urllib.request
import urllib.parse
import time
from bs4 import BeautifulSoup

CACHE_FILE = os.path.join(os.path.dirname(__file__), 'magicsearch', 'scrapers', 'magia_estudio_products_cache.json')

# Category URLs to scrape - Magia Estudio categories
CATEGORIES = [
    'https://magiaestudio.com/categoria-producto/cartomagia/',
    'https://magiaestudio.com/categoria-producto/monedas/',
    'https://magiaestudio.com/categoria-producto/libros/',
    'https://magiaestudio.com/categoria-producto/mentalismo/',
    'https://magiaestudio.com/categoria-producto/infantil/',
    'https://magiaestudio.com/categoria-producto/accesorios/',
    'https://magiaestudio.com/categoria-producto/dvd/',
    'https://magiaestudio.com/categoria-producto/varitas/',
    'https://magiaestudio.com/categoria-producto/espejos/',
    'https://magiaestudio.com/categoria-producto/sedasyfoullards/',
    'https://magiaestudio.com/categoria-producto/anillos/',
    'https://magiaestudio.com/categoria-producto/bolas/',
    'https://magiaestudio.com/categoria-producto/barajas/',
    'https://magiaestudio.com/tienda/',  # Main shop page
]

headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}

def scrape_category(url):
    """Scrape products from a category page."""
    print(f"Scraping: {url}")
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            html = resp.read().decode('utf-8')
        soup = BeautifulSoup(html, 'html.parser')
        
        # WooCommerce product selectors
        productos = soup.select('li.product, .product-col.product, .product-type-simple, .product-type-variable, article.product')
        resultados = []
        
        for item in productos:
            # Magia Estudio uses .product-loop-title for product links
            a = item.select_one('a.product-loop-title, a.woocommerce-LoopProduct-link, .product-title a, h2 a, h3 a, a[href*="/product/"]')
            if not a:
                continue
            nombre = a.get_text(strip=True)
            href = a.get('href', '')
            if not nombre or not href:
                continue
            
            img = item.select_one('img')
            imagen = img.get('data-src') or img.get('src') or '' if img else ''
            
            price = item.select_one('.price, .woocommerce-Price-amount')
            precio = price.get_text(strip=True) if price else 'Consultar'
            
            stock = 'Consultar'
            en_stock = True
            avail = item.select_one('.stock, .availability, .product-stock')
            if avail:
                txt = avail.get_text(strip=True).lower()
                if any(x in txt for x in ['agotado', 'sin stock', 'out of stock', 'no disponible']):
                    en_stock = False
                    stock = 'Agotado'
                elif any(x in txt for x in ['disponible', 'en stock', 'in stock', 'inmediata']):
                    en_stock = True
                    stock = 'En stock'
            
            resultados.append({
                'nombre': nombre, 'precio': precio, 'url': href,
                'imagen': imagen, 'stock': stock, 'en_stock': en_stock,
                'tienda': 'Magia Estudio',
                'es_libro': 'libro' in nombre.lower() or 'librito' in nombre.lower(),
            })
        
        print(f"  Found {len(resultados)} products")
        return resultados
    except Exception as e:
        print(f"  Error: {e}")
        return []

def scrape_all_categories():
    """Scrape all categories and combine results."""
    all_products = []
    seen_urls = set()
    
    for cat_url in CATEGORIES:
        products = scrape_category(cat_url)
        for p in products:
            if p['url'] not in seen_urls:
                seen_urls.add(p['url'])
                all_products.append(p)
        time.sleep(1)  # Be polite
    
    return all_products

if __name__ == '__main__':
    print("Building Magia Estudio cache...")
    products = scrape_all_categories()
    print(f"\nTotal unique products: {len(products)}")
    
    # Save to cache file
    with open(CACHE_FILE, 'w', encoding='utf-8') as f:
        json.dump(products, f, ensure_ascii=False, indent=2)
    print(f"Cache saved to {CACHE_FILE}")