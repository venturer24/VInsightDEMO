import os
from dotenv import load_dotenv

load_dotenv()


class Config:
    # Wajib disetel melalui environment/.env; aplikasi gagal start jika tidak ada.
    SECRET_KEY = os.environ["SECRET_KEY"]
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true"

    DB_USER = os.environ.get("DB_USER", "root")
    DB_PASSWORD = os.environ.get("DB_PASSWORD", "")
    DB_HOST = os.environ.get("DB_HOST", "localhost")
    DB_PORT = os.environ.get("DB_PORT", "3306")
    DB_NAME = os.environ.get("DB_NAME", "vinsight_db")

    # Midtrans Sandbox
    MIDTRANS_SERVER_KEY = os.environ.get("MIDTRANS_SERVER_KEY", "")
    MIDTRANS_SIGNATURE_SECRET_KEY = os.environ.get("MIDTRANS_SIGNATURE_SECRET_KEY", "")
    MIDTRANS_CLIENT_KEY = os.environ.get("MIDTRANS_CLIENT_KEY", "")
    MIDTRANS_IS_PRODUCTION = os.environ.get("MIDTRANS_IS_PRODUCTION", "false").lower() == "true"
    # Harga Pro: promo (dikunci PRO_PROMO_BULAN bulan sejak pembayaran pertama),
    # lalu kembali ke harga normal.
    MIDTRANS_PRO_PRICE = int(os.environ.get("MIDTRANS_PRO_PRICE", "59000"))
    MIDTRANS_PRO_PRICE_NORMAL = int(os.environ.get("MIDTRANS_PRO_PRICE_NORMAL", "79000"))
    PRO_PROMO_BULAN = int(os.environ.get("PRO_PROMO_BULAN", "24"))

    # Langflow / AI integration (Gemini via Langflow)
    LANGFLOW_BASE_URL = os.environ.get("LANGFLOW_BASE_URL", "http://localhost:7860")
    LANGFLOW_API_KEY = os.environ.get("LANGFLOW_API_KEY", "")
    LANGFLOW_FLOW_ID = os.environ.get("LANGFLOW_FLOW_ID", "")
    LANGFLOW_TIMEOUT_SECONDS = int(os.environ.get("LANGFLOW_TIMEOUT_SECONDS", "60"))

    # DATABASE_URL takes precedence so the same app can run on Neon PostgreSQL.
    # Accept provider-style postgres:// URLs and use the maintained psycopg 3 driver.
    DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
    if DATABASE_URL.startswith("postgres://"):
        DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+psycopg://", 1)
    elif DATABASE_URL.startswith("postgresql://"):
        DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg://", 1)
    elif DATABASE_URL.startswith("postgresql+psycopg2://"):
        DATABASE_URL = DATABASE_URL.replace("postgresql+psycopg2://", "postgresql+psycopg://", 1)

    SQLALCHEMY_DATABASE_URI = DATABASE_URL or (
        f"mysql+pymysql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
    )
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True, "pool_recycle": 300}
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Rate limit (Flask-Limiter). memory:// cukup untuk 1 proses; pakai redis:// bila multi-proses.
    RATELIMIT_STORAGE_URI = os.environ.get("RATELIMIT_STORAGE_URI", "memory://")
    RATELIMIT_HEADERS_ENABLED = True
