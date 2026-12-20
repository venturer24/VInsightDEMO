# Panduan koneksi Neon dan deploy Render

## A. Siapkan Neon

1. Buka project Neon yang akan digunakan untuk demo.
2. Pilih branch/database yang benar.
3. Klik **Connect** dan pilih pooled connection string (host biasanya memiliki akhiran `-pooler`).
4. Salin URL PostgreSQL yang menyertakan `sslmode=require`.
5. Jangan menaruh URL tersebut di source code atau `.env.example`.

## B. Hubungkan Render

1. Push project ke GitHub.
2. Buat Render Blueprint dari `render.yaml`.
3. Buka service `vinsight-neon-demo` → Environment.
4. Tambahkan `DATABASE_URL` dan tempel pooled connection string Neon.
5. Deploy dan tunggu health check `/healthz`.

## C. Smoke test sesudah deploy

- `GET /healthz` harus menghasilkan HTTP 200 dan `database: connected`.
- `GET /demo/business-case` harus tampil dan dapat menghitung skenario.
- Registrasi akun demo baru.
- Login, buat produk, input transaksi, dan cek dashboard.
- Jalankan analisis bundling/promo dengan dataset uji.
- Periksa logout dan login kembali.

## D. Batasan

ZIP ini belum memiliki credential Neon atau Render. Koneksi nyata baru aktif setelah
pemilik project memasukkan `DATABASE_URL` di Environment Render. Jangan mengunggah
credential ke repository. Neon database harus khusus demo atau kosong karena aplikasi
akan membuat tabel dan menjalankan migrasi kompatibilitas saat start.
