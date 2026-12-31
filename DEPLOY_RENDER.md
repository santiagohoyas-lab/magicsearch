# Despliegue gratis (Render) - Santitiendas web

## Opción recomendada: Render (gratis)

### 1) Sube el proyecto a GitHub
- Crea un repositorio en GitHub.
- Sube estos archivos/carpetas (mínimo):
  - `main.py`
  - `core.py`
  - `scraper.py`
  - `requirements.txt`
  - `templates/` (con `index.html` y `partials/`)
  - `static/`
  - (opcional) `preferencias.json` / caches si quieres, pero mejor no
- No subas `__pycache__` ni `_tmp_*` (ya hay `.gitignore`).

### 2) Crea el servicio en Render
- En https://render.com crea cuenta (gratis).
- **New +** -> **Web Service**
- Conecta tu repo de GitHub.
- Configuración:
  - **Runtime**: Python
  - **Build Command**: `pip install -r requirements.txt`
  - **Start Command**: `uvicorn main:app --host 0.0.0.0 --port $PORT`
  - **Instance Type**: Free

### 3) Abre la URL
Render te dará una URL tipo `https://tu-app.onrender.com`.
Esa URL la puedes abrir desde el móvil.

## Notas importantes
- El plan gratis se "duerme" tras inactividad: la primera carga puede tardar 30-60 s.
- Algunas tiendas pueden bloquear IPs de datacenter o tardar más que en local.
- **Vanishing Inc.** usa Playwright/Chromium y puede no funcionar en el plan gratis. Las tiendas españolas funcionan normal (salvo bloqueos puntuales).
- La caché se guarda en disco del servicio, pero en free puede perderse al reiniciar.

## Alternativa: Hugging Face Spaces (Docker)
También gratis, pero requiere Dockerfile. Si quieres, te preparo el Dockerfile.
