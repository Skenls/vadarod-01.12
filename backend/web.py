"""Serve the exported Expo application and the API on the same origin."""

from pathlib import Path

from starlette.staticfiles import StaticFiles

from .api import create_app


def create_web_app():
    app = create_app()
    dist = Path(__file__).resolve().parents[1] / "frontend" / "frontend" / "dist"
    if not (dist / "index.html").is_file():
        raise RuntimeError("Сначала соберите Expo Web: npx expo export --platform web")
    app.mount("/", StaticFiles(directory=dist, html=True), name="expo")
    return app
