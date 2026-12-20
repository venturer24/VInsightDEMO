
from flask import request


def args_bersih(nama_argumen):
    """Ambil parameter URL yang diizinkan dan abaikan nilai kosong."""
    hasil = {}

    for nama in nama_argumen:
        nilai = request.args.get(nama)

        if nilai is not None:
            nilai = nilai.strip()
            if nilai:
                hasil[nama] = nilai

    return hasil


def baca_halaman():
    """Baca nomor halaman dari URL; gunakan halaman 1 jika tidak valid."""
    try:
        halaman = int(request.args.get("page", 1))
    except (TypeError, ValueError):
        return 1

    return max(1, halaman)


def paginasi(query, halaman, per_halaman=10):
    """Jalankan pagination SQLAlchemy dengan batas halaman yang aman."""
    halaman = max(1, int(halaman))
    per_halaman = max(1, int(per_halaman))

    return query.paginate(
        page=halaman,
        per_page=per_halaman,
        error_out=False,
    )
