"""Web entry point. Vercel detects this FastAPI app automatically; files in public/ are served by Vercel directly.

Routes: GET and POST /api/analyze (the upload service). Everything else is the website in public/.
"""
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "engine"))

from fastapi import FastAPI, Request  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import JSONResponse, RedirectResponse  # noqa: E402
from starlette.concurrency import run_in_threadpool  # noqa: E402

try:
    import service  # noqa: E402
    SERVICE_ERROR = None
except Exception as exc:          # a missing file or library must not turn into an unreadable server error page
    service = None
    SERVICE_ERROR = (type(exc).__name__ + ": " + str(exc))[:300]

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

# Same-site calls never need CORS. This only matters if another website calls the service.
app.add_middleware(CORSMiddleware, allow_origins=[os.environ.get("ALLOWED_ORIGIN", "*")],
                   allow_methods=["GET", "POST", "OPTIONS"], allow_headers=["Content-Type"])


@app.get("/api/analyze")
async def status():
    if service is None:
        return JSONResponse({"status": "error", "engine_ready": False, "engine_error": SERVICE_ERROR, "ai_suggestions": False})
    code, payload = await run_in_threadpool(service.process, "GET")
    return JSONResponse(payload, status_code=code)


@app.post("/api/analyze")
async def analyze(request: Request):
    if service is None:
        return JSONResponse({"error": "The analysis service could not start (" + str(SERVICE_ERROR) + ")."}, status_code=503)
    code, payload = await run_in_threadpool(service.process, "POST", await request.body())
    return JSONResponse(payload, status_code=code)


@app.get("/", include_in_schema=False)
async def home():
    # Vercel serves public/index.html straight from its CDN; this only runs if a request reaches the app.
    return RedirectResponse("/index.html")


if not os.environ.get("VERCEL"):   # local preview only: on Vercel the public/ folder is handled by the platform
    from fastapi.staticfiles import StaticFiles
    app.mount("/", StaticFiles(directory=str(ROOT / "public"), html=True), name="public")
