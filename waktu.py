"""Helper zona waktu VInsight.

Aturan tunggal: semua timestamp di database (created_at, dst.) disimpan dalam
UTC, sedangkan "hari ini" / "bulan ini" bagi pengguna selalu dihitung dalam WIB
(UTC+7). Untuk query, batas hari/bulan WIB dikonversi dulu ke UTC.
"""
from datetime import datetime, time, timedelta

WIB_OFFSET = timedelta(hours=7)


def sekarang_wib():
    """Waktu sekarang dalam WIB (naive datetime)."""
    return datetime.utcnow() + WIB_OFFSET


def hari_ini_wib():
    """Tanggal hari ini menurut WIB, tidak tergantung zona waktu server."""
    return sekarang_wib().date()


def batas_hari_utc(hari=None):
    """(awal, akhir) satu hari WIB dalam UTC; akhir eksklusif -> pakai `< akhir`."""
    awal_wib = datetime.combine(hari or hari_ini_wib(), time.min)
    awal_utc = awal_wib - WIB_OFFSET
    return awal_utc, awal_utc + timedelta(days=1)


def awal_bulan_utc(sekarang=None):
    """Awal bulan kalender WIB (tanggal 1 pukul 00.00 WIB) dalam UTC."""
    n = sekarang or sekarang_wib()
    return datetime(n.year, n.month, 1) - WIB_OFFSET
