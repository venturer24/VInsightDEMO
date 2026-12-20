# VInsight Minimal — Laragon

Versi backend minimal tanpa AI yang mempertahankan aset visual (logo dan `static/css/theme.css`) dari ZIP asli. Modul aktif: Dashboard ringkas, Produk, Kasir, Transaksi, dan Laporan.

## Prasyarat
- Windows 10/11
- Python 3.10+
- Laragon dengan MySQL atau MariaDB

## Instalasi
1. Ekstrak folder ini ke lokasi proyek, misalnya `C:\laragon\www\VInsight_Minimal_Laragon` atau folder kerja Python kamu.
2. Buka Laragon dan klik **Start All** (atau mulai service MySQL/MariaDB saja).
3. Buka HeidiSQL/phpMyAdmin dari Laragon. Jalankan isi `database/schema.sql` untuk membuat database `vinsight_minimal`.
4. Salin `.env.example` menjadi `.env`. Sesuaikan `DATABASE_URL` dengan username/password database Laragon. Default Laragon sering memakai user `root` tanpa password, tetapi sesuaikan jika instalasimu berbeda.
5. Jalankan `scripts\start_minimal_laragon.bat` atau dari PowerShell:
   ```powershell
   py -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   Copy-Item .env.example .env
   python app.py
   ```
6. Buka `http://127.0.0.1:5000`.

## Modul
- Produk: tambah, edit, cari, arsip, kode unik, harga jual, HPP, stok.
- Kasir: beberapa produk per transaksi, validasi stok, metode pembayaran, uang bayar dan kembalian.
- Transaksi: riwayat berdasarkan rentang tanggal, detail transaksi.
- Laporan: omzet, modal/HPP, estimasi laba kotor, kuantitas terjual, top produk per periode.
- Stok dikurangi dan transaksi/detail disimpan dalam satu commit database.

## Catatan penting
- Ini versi minimal lokal; belum ada login/multi-user/role.
- Produk yang sudah dipakai pada transaksi tidak dihapus permanen; gunakan arsip.
- Laporan laba adalah omzet dikurangi HPP item, belum memasukkan biaya operasional, pajak, atau diskon.
- Template AI, rekomendasi, paket, dan fitur lanjutan dari ZIP disimpan sebagai arsip tetapi tidak didaftarkan pada aplikasi minimal.
- Jangan menggunakan `debug=True` pada server publik. Ganti `SECRET_KEY` dan kredensial database sebelum deployment.
