# Catatan keamanan VInsight (build publik/lomba)

## 1. Siapkan secret key

Buat nilai acak dari terminal pada lingkungan Python proyek:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

Salin hasilnya ke `.env` sebagai `SECRET_KEY=<hasil-yang-dibuat>`. Jangan commit atau membagikan `.env`. File `.env.example` hanya template.

## 2. Instal dependensi

```bash
pip install -r requirements.txt
```

## 3. Cookie sesi

Untuk pengembangan lokal HTTP, `SESSION_COOKIE_SECURE=false` agar login tetap berfungsi. Saat aplikasi dipasang di HTTPS, ubah menjadi `SESSION_COOKIE_SECURE=true`.

## 4. Jalankan dengan Waitress

Jangan gunakan server development Flask untuk publik. Jalankan dari folder proyek setelah konfigurasi `.env` siap:

```bash
waitress-serve --call app:create_app
```

## 5. Catatan perubahan

- Lupa/reset password dinonaktifkan pada build ini sampai pengiriman email SMTP siap; tautan publik di halaman login juga dihapus.
- CSRF aktif untuk form POST dan request JSON POST dari kasir serta AI. Hanya `/payment/notification` yang dikecualikan karena webhook server-to-server; status pembayaran tetap diverifikasi melalui API Midtrans.
- Endpoint AI health memerlukan login dan tidak mengembalikan `base_url`; diagnostics dibatasi ke role owner.
- Pesan kegagalan Midtrans tidak menampilkan isi respons provider ke pengguna. Detail teknis dicatat melalui logger.
- Endpoint `/api/ai/diagnostics` menggunakan `current_user.role == "owner"` sebagai pemeriksaan hak akses. Pastikan nilai role owner pada model sesuai dengan konfigurasi aplikasi.

## 6. Catatan tambahan (tahap lanjutan)

- **Mode ringkas AI.** Jika Langflow/Gemini gagal, `/api/ai/chat` membalas ringkasan dari data (rekomendasi bundling/promo teratas) dengan `"fallback": true`; UI menampilkan "Mode ringkas (AI sedang tidak tersedia)". Siapkan juga video demo cadangan.
- **Rate limit AI.** `/api/ai/chat` dibatasi `10/minute; 100/day` per user (Flask-Limiter). Storage default `memory://` (reset saat server restart, tidak dibagi antar-proses); pakai `RATELIMIT_STORAGE_URI=redis://...` jika memakai banyak worker.
- **Verifikasi angka AI.** Angka pada `facts` dicocokkan dengan data database; jika ada yang tidak cocok, `grounding.numbers_verified=false` dan UI menampilkan peringatan kecil.
- **Zona waktu.** Timestamp database tetap UTC; "hari ini"/"bulan ini" dihitung dalam WIB lewat `waktu.py` (kuota impor bulanan, kuota analisis/AI bulanan, dan semua `date.today()` di aplikasi).
- Role: aplikasi hanya memakai owner, jadi tidak ada decorator `owner_required` tambahan.
