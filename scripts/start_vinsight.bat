@echo off
cd /d "%~dp0.."
echo ==========================================
echo VInsight Flask
 echo ==========================================
echo.
if exist .venv\Scripts\activate.bat call .venv\Scripts\activate.bat
python app.py
pause
