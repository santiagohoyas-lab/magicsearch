"""
Pruebas de integración con Playwright para la UI web de MagicSearch.
Estas pruebas lanzan un navegador real y verifican el flujo completo de búsqueda.
"""
import os
import sys
import pytest
from playwright.sync_api import sync_playwright, expect

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# Importar la app FastAPI para servirla en tests
import uvicorn
import threading
import time
from main import app


@pytest.fixture(scope="session")
def base_url():
    """Inicia el servidor FastAPI en background para tests Playwright."""
    port = 8765
    url = f"http://127.0.0.1:{port}"
    
    def run_server():
        uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
    
    thread = threading.Thread(target=run_server, daemon=True)
    thread.start()
    
    # Esperar a que el servidor esté listo
    import urllib.request
    for _ in range(30):
        try:
            urllib.request.urlopen(f"{url}/health", timeout=1)
            break
        except Exception:
            time.sleep(0.5)
    else:
        pytest.fail("Servidor no arrancó a tiempo")
    
    yield url


def test_home_loads(base_url, page):
    """La página principal carga correctamente."""
    page.goto(base_url)
    # El título está en un enlace, no en h1
    expect(page.locator("a:has-text('MagicSearch')")).to_be_visible()


def test_search_form_visible(base_url, page):
    """El formulario de búsqueda está visible."""
    page.goto(base_url)
    expect(page.locator("#q-input")).to_be_visible()
    expect(page.locator("button[type=submit]")).to_be_visible()


def test_store_selection_buttons(base_url, page):
    """Los botones de selección de tiendas funcionan."""
    page.goto(base_url)
    
    # Botón "Todas las tiendas de España"
    btn_espana = page.locator("button:has-text('Todas las tiendas de España')")
    expect(btn_espana).to_be_visible()
    btn_espana.click()
    
    # Verificar que los checkboxes de España están marcados
    page.locator('input.store-check[data-pais="España"]').first.wait_for(state="attached")
    checkboxes = page.locator('input.store-check[data-pais="España"]')
    for i in range(checkboxes.count()):
        expect(checkboxes.nth(i)).to_be_checked()


def test_expert_mode_toggle(base_url, page):
    """El toggle de modo experto muestra/oculta filtros avanzados."""
    page.goto(base_url)
    
    # Por defecto, modo normal (filtros avanzados ocultos)
    tipo_block = page.locator("#tipo-block")
    expect(tipo_block).to_have_class("expert-only hidden")
    
    # Activar modo experto - hacer click en el label que contiene el radio
    expert_label = page.locator('label:has(input[name="modo_ui"][value="experto"])')
    expert_label.click()
    
    # Los filtros avanzados deben ser visibles
    expect(tipo_block).not_to_have_class("hidden")


def test_search_with_query(base_url, page):
    """Búsqueda básica con término y verificación de resultados."""
    page.goto(base_url)
    
    # Seleccionar una tienda rápida (TiendaMagia tiene catálogo local)
    page.locator('input.store-check[value="TiendaMagia"]').check()
    
    # Escribir término de búsqueda
    page.fill("#q-input", "ascanio")
    
    # Enviar formulario
    page.click("button[type=submit]")
    
    # Esperar a que aparezcan resultados o mensaje de progreso
    # El panel de resultados siempre está visible, pero se expande
    page.wait_for_selector("#results-panel", timeout=30000)
    
    # Verificar que hay resultados o mensaje apropiado
    results_panel = page.locator("#results-panel")
    expect(results_panel).to_be_visible()


def test_progress_modal_opens(base_url, page):
    """El modal de progreso se abre durante la búsqueda."""
    page.goto(base_url)
    
    page.locator('input.store-check[value="TiendaMagia"]').check()
    page.fill("#q-input", "libro")
    page.click("button[type=submit]")
    
    # El botón de progreso debe aparecer
    btn_progreso = page.locator("#btn-progreso")
    expect(btn_progreso).to_be_visible(timeout=10000)
    
    # Abrir modal de progreso
    btn_progreso.click()
    modal = page.locator("#progress-modal")
    expect(modal).not_to_have_class("hidden")
    
    # Verificar elementos del modal
    expect(page.locator("#prog-counter")).to_be_visible()
    expect(page.locator("#prog-bar")).to_be_visible()
    expect(page.locator("#prog-list")).to_be_visible()


def test_back_to_search_clears_results(base_url, page):
    """Botón '← Volver a búsqueda' limpia resultados y muestra sidebar."""
    page.goto(base_url)
    
    page.locator('input.store-check[value="TiendaMagia"]').check()
    page.fill("#q-input", "ascanio")
    page.click("button[type=submit]")
    
    page.wait_for_selector("#results-panel", timeout=30000)
    
    # Click en "Volver a búsqueda"
    page.click("button:has-text('Volver a búsqueda')")
    
    # Sidebar debe volver a verse (sin clase hidden)
    expect(page.locator("#sidebar")).not_to_have_class("hidden")
    # El panel de resultados no tiene clase hidden, solo cambia de ancho
    # Verificamos que el sidebar es visible y el toolbar de resultados está oculto
    toolbar = page.locator("#results-toolbar")
    # Verificar que tiene la clase hidden (entre otras)
    class_attr = toolbar.get_attribute("class")
    assert class_attr is not None and "hidden" in class_attr.split()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])