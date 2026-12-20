from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, current_user
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

db = SQLAlchemy()
login_manager = LoginManager()
login_manager.login_view = "auth.login"
login_manager.login_message = None  # tanpa notifikasi saat diarahkan ke halaman login


def _kunci_limiter():
    """Batas dihitung per user yang login (bukan per IP) supaya adil di balik NAT/proxy."""
    if current_user and current_user.is_authenticated:
        return f"user:{current_user.get_id()}"
    return get_remote_address()


# Storage diatur lewat config RATELIMIT_STORAGE_URI (default memory://).
limiter = Limiter(key_func=_kunci_limiter)
