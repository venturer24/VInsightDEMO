# Business Case Simulator - Add-on package

Isi modul ini dapat dipindahkan ke project VInsight yang memiliki Flask dan struktur
folder standar. Salin folder `business_case/`, `blueprints/business_case.py`,
`templates/business_case/`, dan `tests/test_business_case.py`.

Integrasi ke `app.py`:
1. Import `business_case_bp` di dalam `create_app()`.
2. Daftarkan dengan `app.register_blueprint(business_case_bp)`.
3. Tambahkan link `url_for('business_case.index')` pada landing page atau navbar.

Modul menghitung hanya berdasarkan parameter request dan dataset contoh statis.
Tidak ada model database, query SQL, atau penyimpanan hasil.
