@echo off
setlocal
cd /d "%~dp0.."
echo ==========================================
echo VInsight - Download Ollama Granite 4.1 3B
echo ==========================================
echo.
ollama pull granite4.1:3b
if errorlevel 1 (
  echo.
  echo Gagal mengambil model. Pastikan Ollama sudah terpasang.
  pause
  exit /b 1
)
echo.
echo Model granite4.1:3b siap digunakan.
pause
