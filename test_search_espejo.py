import asyncio
from playwright.async_api import async_playwright

async def test_search():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        
        # Go to the site
        await page.goto('http://127.0.0.1:8765')
        await page.wait_for_load_state('networkidle')
        
        # Wait for page to load
        await page.wait_for_selector('#q-input', timeout=10000)
        
        # Fill search term
        await page.fill('#q-input', 'espejo')
        
        # Select Spanish stores (click 'Todas las tiendas de España')
        await page.click('button:has-text("Todas las tiendas de España")')
        
        # Wait a bit for checkboxes to be checked
        await page.wait_for_timeout(1000)
        
        # Click search
        await page.click('button[type=submit]')
        
        # Wait for results
        await page.wait_for_selector('#results-panel', timeout=30000)
        
        # Wait for loading to finish
        await page.wait_for_selector('#loading.httx-indicator', state='hidden', timeout=60000)
        
        # Get results
        content = await page.content()
        print('=== PAGE CONTENT ===')
        print(content[:10000])
        
        # Check for errors
        error_elements = await page.query_selector_all('.text-amber-800, .text-red-800, [role="alert"]')
        for el in error_elements:
            text = await el.text_content()
            print(f'ERROR/ALERT: {text}')
        
        # Check progress modal
        btn_progreso = await page.query_selector('#btn-progreso')
        if btn_progreso:
            await btn_progreso.click()
            await page.wait_for_timeout(1000)
            prog_list = await page.query_selector('#prog-list')
            if prog_list:
                prog_html = await prog_list.inner_html()
                print('=== PROGRESS LIST ===')
                print(prog_html)
        
        await browser.close()

asyncio.run(test_search())