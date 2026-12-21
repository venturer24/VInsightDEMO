@echo off
cd /d "%~dp0.."
echo ==========================================
echo VInsight Minimal - Flask + Laragon MySQL
echo ==========================================
if not exist .venv\Scripts\python.exe (
  echo Membuat virtual environment...
  py -m venv .venv
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt
if not exist .env copy .env.example .env
echo.
echo Pastikan MySQL/MariaDB Laragon sudah berjalan dan database vinsight_minimal sudah dibuat.
echo Aplikasi akan dibuka di http://127.0.0.1:5000
echo.
python app.py
pause
