"""Settings, read from environment variables so Render (or any host) can configure them."""
import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def build_config(overrides=None):
    data_dir = Path(os.getenv("DATA_DIR", str(BASE_DIR / "data")))
    if overrides and "DATA_DIR" in overrides:
        data_dir = Path(overrides["DATA_DIR"])
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "uploads").mkdir(exist_ok=True)

    secret = os.getenv("SECRET_KEY")
    if not secret:
        # No SECRET_KEY set: create one once and keep it on disk so every worker
        # (and every restart) uses the same key. Set SECRET_KEY explicitly in production.
        key_file = data_dir / ".secret_key"
        if not key_file.exists():
            key_file.write_text(secrets.token_hex(32))
        secret = key_file.read_text().strip()

    cfg = {
        "SECRET_KEY": secret,
        "DATA_DIR": str(data_dir),
        "DB_PATH": str(data_dir / "plant_guardian.db"),
        "UPLOAD_DIR": str(data_dir / "uploads"),
        "MAX_CONTENT_LENGTH": 10 * 1024 * 1024,
        "ALLOWED_EXTENSIONS": {"png", "jpg", "jpeg", "webp"},
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        # Render sets RENDER=true and serves over HTTPS.
        "SESSION_COOKIE_SECURE": bool(os.getenv("RENDER")),
        "PERMANENT_SESSION_LIFETIME": 60 * 60 * 24 * 30,
        "GUEST_TTL_DAYS": 7,
        "HEALTHY_SCORE": 70,
    }
    if overrides:
        cfg.update(overrides)
    return cfg
