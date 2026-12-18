import os
from dotenv import load_dotenv

load_dotenv()


def env(key, default=None):
    return os.environ.get(key, default)


class Config:
    SECRET_KEY = env("SECRET_KEY", "dev-secret-change-me")
    SESSION_COOKIE_NAME = env("SESSION_COOKIE_NAME", "complexos_session")
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    PERMANENT_SESSION_LIFETIME = int(env("PERMANENT_SESSION_LIFETIME", "86400"))
    DATABASE_URL = env("DATABASE_URL", "mysql://root:root@localhost:3306/complexos")
    TOKEN_EXPIRY_MINUTES = int(env("TOKEN_EXPIRY_MINUTES", "60"))
    LOGIN_RATE_LIMIT_MAX = int(env("LOGIN_RATE_LIMIT_MAX", "5"))
    LOGIN_RATE_LIMIT_WINDOW = int(env("LOGIN_RATE_LIMIT_WINDOW", "900"))
    UPLOAD_FOLDER = env("UPLOAD_FOLDER", "app/static/uploads")
    MAX_CONTENT_LENGTH = int(env("MAX_CONTENT_LENGTH", "10485760"))
    MIN_PASSWORD_LENGTH = int(env("MIN_PASSWORD_LENGTH", "8"))
    # A Fernet key generated with cryptography. CCTV secrets are not saved unless configured.
    CCTV_ENCRYPTION_KEY = env("CCTV_ENCRYPTION_KEY", "")
    # MediaMTX is deliberately disabled until a server and cameras are installed.
    MEDIAMTX_ENABLED = env("MEDIAMTX_ENABLED", "false").lower() == "true"
    MEDIAMTX_API_URL = env("MEDIAMTX_API_URL", "")
    MEDIAMTX_API_TOKEN = env("MEDIAMTX_API_TOKEN", "")


class DevelopmentConfig(Config):
    DEBUG = True


class ProductionConfig(Config):
    DEBUG = False
    SESSION_COOKIE_SECURE = True


config = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "default": DevelopmentConfig,
}
