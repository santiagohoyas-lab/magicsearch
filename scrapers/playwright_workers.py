"""
Playwright workers para TiendaMagia, Cloudflare y Vanishing Inc.

Mantiene navegadores Chromium reutilizables en hilos dedicados
para evitar la latencia de arranque en cada petición.
"""

import os
import sys
import threading
import queue as _queue
import concurrent.futures
from typing import Optional

from .base import timeout_tienda


# ─── Estado global ────────────────────────────────────────────────────────────

_TM_PW_LOCK = threading.RLock()
_TM_PW_WORKER = None
_CF_PW_LOCK = threading.RLock()
_CF_PW_WORKER = None
_VI_PW_LOCK = threading.RLock()
_VI_PW_WORKER = None


# ─── Worker base ──────────────────────────────────────────────────────────────

class _TMPlaywrightWorker:
    """Hilo dedicado que mantiene Chromium y el contexto reutilizables."""

    def __init__(self, name='tm-playwright', headless=True, args=None,
                 locale='es-ES',
                 user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
                 stealth=False):
        self.headless = headless
        self.args = args or []
        self.locale = locale
        self.user_agent = user_agent
        self.stealth = stealth
        self._jobs = _queue.Queue()
        self._browser = None
        self._context = None
        self._retired = False
        self._init_error = None
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._loop, name=name, daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout=60):
            self.retire()
            raise RuntimeError('Playwright tardó demasiado en iniciar')
        if self._init_error:
            raise self._init_error

    def _ensure_browser(self, p):
        if getattr(self, '_browser', None) is None or not self._browser.is_connected():
            self._context = None
            launch_args = list(self.args)
            if self.headless:
                for a in ('--no-sandbox', '--disable-dev-shm-usage'):
                    if a not in launch_args:
                        launch_args.append(a)
            self._browser = p.chromium.launch(
                headless=self.headless,
                args=launch_args,
                channel='chromium' if self.headless else None,
            )
            self._context = self._browser.new_context(
                locale=self.locale,
                viewport={'width': 1366, 'height': 768},
                user_agent=self.user_agent,
            )
            if self.stealth:
                self._context.add_init_script(
                    "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
                )

    def _close_browser(self):
        for attr in ('_context', '_browser'):
            obj = getattr(self, attr, None)
            if obj is not None:
                try:
                    obj.close()
                except Exception:
                    pass
                setattr(self, attr, None)

    def _fetch_one(self, p, url, wait_ms, timeout):
        self._ensure_browser(p)
        page = self._context.new_page()
        try:
            page.goto(url, wait_until='domcontentloaded', timeout=timeout)
            if wait_ms:
                page.wait_for_timeout(wait_ms)
            if self.stealth:
                for _ in range(6):
                    try:
                        titulo = page.title()
                    except Exception:
                        break
                    low_t = titulo.lower()
                    if not any(s in low_t for s in ('just a moment', 'un momento',
                                                    'something went wrong', 'algo sali')):
                        break
                    page.wait_for_timeout(1000)
            return page.content()
        finally:
            try:
                page.close()
            except Exception:
                pass

    def _fetch_one_wait_selector(self, p, url, wait_ms, timeout, selector, selector_timeout=15000):
        """Fetch and wait for a specific selector to appear."""
        self._ensure_browser(p)
        page = self._context.new_page()
        try:
            page.goto(url, wait_until='networkidle', timeout=timeout)
            # Wait for the selector to appear
            try:
                page.wait_for_selector(selector, timeout=selector_timeout)
            except Exception:
                pass  # Selector didn't appear, continue anyway
            if wait_ms:
                page.wait_for_timeout(wait_ms)
            # Try scrolling to trigger lazy loading
            try:
                page.evaluate('window.scrollTo(0, document.body.scrollHeight)')
                page.wait_for_timeout(2000)
            except Exception:
                pass
            if self.stealth:
                for _ in range(6):
                    try:
                        titulo = page.title()
                    except Exception:
                        break
                    low_t = titulo.lower()
                    if not any(s in low_t for s in ('just a moment', 'un momento',
                                                    'something went wrong', 'algo sali')):
                        break
                    page.wait_for_timeout(1000)
            return page.content()
        finally:
            try:
                page.close()
            except Exception:
                pass

    def _loop(self):
        from playwright.sync_api import sync_playwright
        try:
            with sync_playwright() as p:
                self._ensure_browser(p)
                self._ready.set()
                while not self._retired:
                    job = self._jobs.get()
                    if job is None:
                        break
                    if len(job) == 5:
                        # Old format: (self, url, wait_ms, timeout, fut)
                        _, url, wait_ms, timeout, fut = job
                        if fut.cancelled():
                            continue
                        try:
                            fut.set_result(self._fetch_one(p, url, wait_ms, timeout))
                        except Exception:
                            try:
                                self._close_browser()
                                fut.set_result(self._fetch_one(p, url, wait_ms, timeout))
                            except Exception as e2:
                                fut.set_exception(e2)
                    else:
                        # New format: (self, url, wait_ms, timeout, fut, selector, selector_timeout)
                        _, url, wait_ms, timeout, fut, selector, selector_timeout = job
                        if fut.cancelled():
                            continue
                        try:
                            fut.set_result(self._fetch_one_wait_selector(p, url, wait_ms, timeout, selector, selector_timeout))
                        except Exception:
                            try:
                                self._close_browser()
                                fut.set_result(self._fetch_one_wait_selector(p, url, wait_ms, timeout, selector, selector_timeout))
                            except Exception as e2:
                                fut.set_exception(e2)
        except Exception as e:
            self._init_error = e
            self._retired = True
            self._ready.set()
        finally:
            self._close_browser()
            while True:
                try:
                    job = self._jobs.get_nowait()
                except Exception:
                    break
                if job is not None and not job[4].done():
                    job[4].set_exception(self._init_error or RuntimeError('TiendaMagia: navegador cerrado'))

    def fetch(self, url, wait_ms, timeout):
        fut = concurrent.futures.Future()
        self._jobs.put((self, url, wait_ms, timeout, fut))
        return fut.result(timeout=timeout / 1000 + 30)

    def fetch_wait_selector(self, url, wait_ms, timeout, selector, selector_timeout=15000):
        fut = concurrent.futures.Future()
        self._jobs.put((self, url, wait_ms, timeout, fut, selector, selector_timeout))
        return fut.result(timeout=timeout / 1000 + 30)

    def retire(self):
        self._retired = True
        try:
            self._jobs.put(None)
        except Exception:
            pass


# ─── Workers específicos ──────────────────────────────────────────────────────

def _tm_get_pw_worker():
    """Worker para TiendaMagia (espera a instalación si es necesario)."""
    global _TM_PW_WORKER
    _esperar_instalacion_chromium()
    with _TM_PW_LOCK:
        worker = _TM_PW_WORKER
        if worker is None or worker._retired or not worker._thread.is_alive():
            try:
                worker = _TMPlaywrightWorker()
            except Exception as e:
                low = str(e).lower()
                if ("executable doesn't exist" in low or 'playwright install' in low) and _auto_instalar_chromium():
                    worker = _TMPlaywrightWorker()
                else:
                    raise
            _TM_PW_WORKER = worker
        return worker


def _cf_get_pw_worker():
    """Worker para Cloudflare (stealth mode)."""
    global _CF_PW_WORKER
    _esperar_instalacion_chromium()
    with _CF_PW_LOCK:
        worker = _CF_PW_WORKER
        if worker is None or worker._retired or not worker._thread.is_alive():
            worker = _TMPlaywrightWorker(
                name='cf-playwright',
                headless=True,
                args=['--disable-blink-features=AutomationControlled'],
                stealth=True,
            )
            _CF_PW_WORKER = worker
        return worker


def _vi_get_pw_worker():
    """Worker para Vanishing Inc. (Chromium visible fuera de pantalla en Windows)."""
    global _VI_PW_WORKER
    _esperar_instalacion_chromium()
    with _VI_PW_LOCK:
        worker = _VI_PW_WORKER
        if worker is None or worker._retired or not worker._thread.is_alive():
            headless = (not sys.platform.startswith('win')) and not os.environ.get('DISPLAY')
            worker = _TMPlaywrightWorker(
                name='vi-playwright',
                headless=headless,
                args=['--disable-blink-features=AutomationControlled',
                      '--window-position=-32000,-32000',
                      '--window-size=1366,768'],
                locale='en-GB',
                user_agent=('Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                            'AppleWebKit/537.36 (KHTML, like Gecko) '
                            'Chrome/126.0.0.0 Safari/537.36'),
                stealth=True,
            )
            _VI_PW_WORKER = worker
        return worker


# ─── Funciones públicas de fetch ──────────────────────────────────────────────

def _tm_pw_fetch_html(url: str, wait_ms: int = 2500, timeout: Optional[int] = None, cloudflare: bool = False) -> str:
    """Obtiene HTML con Playwright reutilizando navegador/contexto (Cloudflare opcional)."""
    if timeout is None:
        timeout = int(timeout_tienda('TiendaMagia') * 1000)
    get_worker = _cf_get_pw_worker if cloudflare else _tm_get_pw_worker
    lock = _CF_PW_LOCK if cloudflare else _TM_PW_LOCK
    worker = get_worker()
    try:
        return worker.fetch(url, wait_ms, timeout)
    except Exception:
        with lock:
            if cloudflare:
                global _CF_PW_WORKER
                if _CF_PW_WORKER is worker:
                    worker.retire()
                    _CF_PW_WORKER = None
            else:
                global _TM_PW_WORKER
                if _TM_PW_WORKER is worker:
                    worker.retire()
                    _TM_PW_WORKER = None
        raise


def _vi_pw_fetch_html(url: str, wait_ms: int = 2500, timeout: Optional[int] = None) -> str:
    """Obtiene HTML de Vanishing Inc. con Chromium visible fuera de pantalla."""
    if timeout is None:
        timeout = int(timeout_tienda('Vanishing Inc.') * 1000)
    worker = _vi_get_pw_worker()
    try:
        return worker.fetch(url, wait_ms, timeout)
    except Exception:
        with _VI_PW_LOCK:
            global _VI_PW_WORKER
            if _VI_PW_WORKER is worker:
                worker.retire()
                _VI_PW_WORKER = None
        raise


def _vi_pw_fetch_html_wait_products(url: str, wait_ms: int = 2500, timeout: Optional[int] = None) -> str:
    """Obtiene HTML de Vanishing Inc. esperando a que aparezcan los productos."""
    if timeout is None:
        timeout = int(timeout_tienda('Vanishing Inc.') * 1000)
    worker = _vi_get_pw_worker()
    try:
        # Wait for product grid to appear - Vanishing Inc. uses grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-4
        # with direct <a> children having class 'group block'
        return worker.fetch_wait_selector(url, wait_ms, timeout, 'div.grid.grid-cols-1.sm\\:grid-cols-2.md\\:grid-cols-3.lg\\:grid-cols-4.gap-4 > a.group, div.grid[class*="grid-cols-1"][class*="grid-cols-2"][class*="grid-cols-3"][class*="grid-cols-4"][class*="gap-4"] > a.group', selector_timeout=30000)
    except Exception:
        with _VI_PW_LOCK:
            global _VI_PW_WORKER
            if _VI_PW_WORKER is worker:
                worker.retire()
                _VI_PW_WORKER = None
        raise


# ─── Instalación y precalentamiento de Chromium ──────────────────────────────

_PW_INSTALL_INTENTADO = False
_PW_STARTUP_LANZADO = False
_PW_INSTALL_THREAD = None


def _chromium_disponible() -> bool:
    """Comprueba si el binario de Chromium ya está instalado y completo."""
    import glob
    cache = os.path.expanduser('~/.cache/ms-playwright')
    for patron in ('chromium-*/chrome-linux64/chrome',
                   'chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell'):
        for ruta in glob.glob(os.path.join(cache, patron)):
            if os.path.isfile(ruta) and os.access(ruta, os.X_OK):
                return True
    return False


def _auto_instalar_chromium() -> bool:
    """Instala Chromium de Playwright solo si no está ya disponible."""
    global _PW_INSTALL_INTENTADO
    if _PW_INSTALL_INTENTADO:
        return False
    _PW_INSTALL_INTENTADO = True
    if _chromium_disponible():
        return True
    import subprocess
    log_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '_pw_install.log')
    cmds = [
        [sys.executable, '-m', 'playwright', 'install', 'chromium'],
        [sys.executable, '-m', 'playwright', 'install', '--with-deps', 'chromium'],
    ]
    with open(log_path, 'w', encoding='utf-8') as log:
        for cmd in cmds:
            try:
                r = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, timeout=540)
                if r.returncode == 0:
                    return True
            except Exception as e:
                log.write(f'\nError: {e}\n')
    return False


def _esperar_instalacion_chromium() -> None:
    """Espera unos segundos a la instalación de Chromium; si sigue, falla rápido con aviso claro."""
    hilo = _PW_INSTALL_THREAD
    if hilo is not None and hilo.is_alive():
        hilo.join(timeout=4)
        if hilo.is_alive():
            raise RuntimeError('Chromium se está instalando en el servidor. Prueba de nuevo en un minuto.')


def _precalentar_chromium() -> None:
    """Deja Chromium abierto en segundo plano para que la primera búsqueda no espere."""
    try:
        _tm_get_pw_worker()
    except Exception:
        pass


def iniciar_instalacion_chromium() -> None:
    """Lanza en segundo plano la instalación y el arranque de Chromium si falta."""
    global _PW_STARTUP_LANZADO, _PW_INSTALL_THREAD
    if _PW_STARTUP_LANZADO:
        return
    _PW_STARTUP_LANZADO = True

    def _tarea():
        _auto_instalar_chromium()
        _precalentar_chromium()

    _PW_INSTALL_THREAD = threading.Thread(target=_tarea, name='pw-install', daemon=True)
    _PW_INSTALL_THREAD.start()


# ─── Limpieza al salir ────────────────────────────────────────────────────────

def _tm_pw_shutdown():
    global _TM_PW_WORKER, _CF_PW_WORKER
    cf = _CF_PW_WORKER
    _CF_PW_WORKER = None
    if cf is not None:
        cf.retire()
        cf._thread.join(timeout=5)
    with _TM_PW_LOCK:
        worker = _TM_PW_WORKER
        _TM_PW_WORKER = None
    if worker is not None:
        worker.retire()
        worker._thread.join(timeout=5)


def _vi_pw_shutdown():
    global _VI_PW_WORKER
    with _VI_PW_LOCK:
        worker = _VI_PW_WORKER
        _VI_PW_WORKER = None
    if worker is not None:
        worker.retire()
        worker._thread.join(timeout=5)


import atexit
atexit.register(_tm_pw_shutdown)
atexit.register(_vi_pw_shutdown)