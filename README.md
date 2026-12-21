# VInsight | Vercel + Neon

VInsight adalah platform analisis transaksi UMKM untuk rekomendasi bundling,
promosi, pengukuran dampak promo, dan AI Insight.

## Arsitektur
- Backend: Flask, Flask-SQLAlchemy, Flask-Login.
- Hosting: Vercel Python Runtime.
- Database: Neon PostgreSQL.
- Python: 3.12.8.
- Business Case Simulator menggunakan dataset contoh terpisah.

## Deploy ke Vercel
1. Push repository ke GitHub.
2. Import repository VInsightDEMO di dashboard Vercel.
3. Pilih branch main sebagai Production Branch.
4. Pastikan Root Directory menunjuk ke root repository.
5. Gunakan deteksi Flask otomatis.
6. Atur environment variables.
7. Deploy dan periksa Build Logs serta Runtime Logs.

Aplikasi Flask menyediakan objek aplikasi tingkat modul bernama app
di app.py.

## Environment Variables
Atur melalui Vercel Project Settings > Environment Variables.

- SECRET_KEY: wajib, gunakan kunci session yang kuat.
- DATABASE_URL: wajib untuk koneksi Neon PostgreSQL.
- Variabel lain: periksa .env.example sesuai fitur yang digunakan.

Jangan menyimpan file .env, password, API key, atau connection string di GitHub.

## Database Neon
Gunakan connection string PostgreSQL dari Neon dengan SSL.

Aplikasi tidak menjalankan pembuatan tabel atau migrasi database
secara otomatis ketika aplikasi dimulai.

Jangan menjalankan inisialisasi database secara otomatis sebagai
bagian dari deployment Vercel.

## Endpoint
- / : halaman utama.
- /healthz : pemeriksaan koneksi database.
- /demo/business-case : Business Case Simulator.

Endpoint /healthz memerlukan konfigurasi database yang valid.

## Business Case Simulator
- Dataset contoh: business_case/data.py.
- Perhitungan: business_case/calculations.py.
- Input dihitung per request dan tidak disimpan ke database.

## Pengujian
Jalankan pengujian lokal menggunakan Python dan pytest.
Pengujian lokal tidak menggantikan pemeriksaan deployment
dan koneksi ke database Neon sesungguhnya.

## Catatan Deployment
- Folder templates/ dan static/ diperlukan oleh Flask.
- .vercelignore mengecualikan file pengembangan yang tidak diperlukan.
- render.yaml dan Procfile bukan konfigurasi deployment Vercel.
- Jangan mengandalkan penyimpanan file lokal Vercel Function
  untuk menyimpan data permanen.
