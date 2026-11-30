"""CORS: explicit origins plus an optional regex (used for Vercel preview deploys)."""

from starlette.middleware.cors import CORSMiddleware


def _cors(app):
    return next(m for m in app.user_middleware if m.cls is CORSMiddleware)


def test_cors_origin_regex_is_applied(monkeypatch):
    from app import config, main

    monkeypatch.setenv("CORS_ORIGINS", "https://elev-care.vercel.app")
    monkeypatch.setenv("CORS_ORIGIN_REGEX", r"https://elev-care(-[a-z0-9-]+)?\.vercel\.app")
    config.get_settings.cache_clear()
    try:
        opts = _cors(main.create_app()).kwargs
        assert opts["allow_origins"] == ["https://elev-care.vercel.app"]
        assert opts["allow_origin_regex"] == r"https://elev-care(-[a-z0-9-]+)?\.vercel\.app"
    finally:
        config.get_settings.cache_clear()


def test_cors_regex_off_by_default(monkeypatch):
    from app import config, main

    monkeypatch.delenv("CORS_ORIGIN_REGEX", raising=False)
    config.get_settings.cache_clear()
    try:
        assert _cors(main.create_app()).kwargs["allow_origin_regex"] is None
    finally:
        config.get_settings.cache_clear()
