# VInsight · Neon Demo Edition

VInsight adalah platform analisis transaksi UMKM untuk rekomendasi bundling, promosi,
pengukuran dampak promo, dan AI Insight. Paket ini disiapkan untuk demo publik dengan
**Neon PostgreSQL + Render**. Business Case Simulator merupakan demo interaktif publik
dengan dataset contoh yang terisolasi dari data usaha pengguna.

## Arsitektur demo

- Backend: Flask + Flask-SQLAlchemy + Flask-Login.
- Database demo: Neon PostgreSQL (driver psycopg 3).
- Hosting web: Render Web Service.
- Business Case Simulator: `/demo/business-case` (tanpa login dan tanpa menulis ke database).
- Health check: `/healthz`.

Aplikasi tetap mendukung MySQL lama melalui variabel `DB_*`, tetapi bila `DATABASE_URL`
diisi, koneksi tersebut menjadi prioritas.

## Jalankan lokal dengan Neon

1. Buat project/database di Neon.
2. Dari Neon Console, salin **pooled connection string** untuk database yang akan dipakai.
   Pastikan connection string memiliki `sslmode=require`.
3. Salin `.env.example` menjadi `.env`.
4. Isi `SECRET_KEY` dengan nilai acak dan isi `DATABASE_URL` dengan connection string Neon.
   Jangan commit `.env` dan jangan membagikan connection string.
5. Instal dependensi dan jalankan:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -c "import secrets; print(secrets.token_hex(32))"
gunicorn "app:create_app()" --bind 127.0.0.1:5000
```

Buka `http://127.0.0.1:5000` dan `http://127.0.0.1:5000/demo/business-case`.
Saat pertama kali berjalan, `create_app()` membuat tabel yang belum ada dan menjalankan
migrasi kompatibilitas yang idempoten. Gunakan database Neon khusus demo, bukan database
produksi yang berisi data penting.

## Deploy ke Render

1. Push isi folder project ini ke repository GitHub.
2. Di Render pilih **New → Blueprint** dan hubungkan repository.
3. Render membaca `render.yaml`. Nilai `SECRET_KEY` dibuat otomatis.
4. Pada Environment service Render, isi `DATABASE_URL` dengan pooled connection string Neon.
5. Deploy. Tunggu health check `/healthz` berstatus sehat.
6. Buka URL Render dan uji halaman `/demo/business-case`, registrasi, login, produk,
   transaksi, analisis, rekomendasi, dan AI fallback.

Render Free dapat mengalami cold start dan memiliki batas penggunaan. Demo publik dapat
tidak langsung merespons setelah lama tidak dipakai.

## Environment variables

| Variable | Fungsi |
|---|---|
| `SECRET_KEY` | Wajib, kunci session Flask yang kuat |
| `DATABASE_URL` | URL SQLAlchemy Neon PostgreSQL, prioritas utama |
| `SESSION_COOKIE_SECURE` | `true` pada HTTPS |
| `RATELIMIT_STORAGE_URI` | `memory://` untuk satu proses demo |
| `MIDTRANS_SERVER_KEY` / `MIDTRANS_CLIENT_KEY` | Opsional, integrasi pembayaran |
| `LANGFLOW_BASE_URL` / `LANGFLOW_API_KEY` / `LANGFLOW_FLOW_ID` | Opsional, integrasi AI Langflow |
| `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT`, `DB_NAME` | Fallback MySQL jika `DATABASE_URL` kosong |

## Business Case Simulator

URL: `/demo/business-case`

- Menggunakan data contoh statis di `business_case/data.py`.
- Rumus ada di `business_case/calculations.py` dan tidak mengimpor database.
- Input dikirim melalui query string GET, dihitung untuk request tersebut, dan tidak disimpan.
- Angka kenaikan penjualan adalah asumsi pengguna, bukan prediksi atau klaim kausal.
- Modul ini tidak membaca atau mengubah tabel UMKM, Produk, maupun Transaksi.

## Pengujian

```bash
python -m pytest -q
```

Test memakai SQLite in-memory untuk pengujian lokal. Itu memvalidasi fungsi dan sebagian alur
aplikasi, tetapi **tidak menggantikan smoke test terhadap database Neon sesungguhnya**.
Setelah deploy, verifikasi `/healthz` dan alur aplikasi dengan akun demo baru.

## Keamanan dan batasan demo

- Gunakan pooled connection string Neon dan simpan hanya pada Environment Variables Render.
- Jangan masukkan secret ke GitHub, ZIP publik, screenshot, atau chat.
- Midtrans tetap Sandbox sampai credential dan webhook diverifikasi.
- `memory://` rate limiter hanya cocok untuk satu proses dan tidak berbagi hitungan antar worker.
- `create_all()` bukan sistem migrasi penuh. Untuk perubahan skema selanjutnya, siapkan migrasi
  terkontrol dan backup sebelum mengubah database berisi data penting.
- Business Case Simulator bukan nasihat keuangan; hasil sangat bergantung pada asumsi input.
