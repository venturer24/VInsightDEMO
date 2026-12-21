@echo off
cd /d "%~dp0.."
echo ==========================================
echo VInsight - Ollama Granite
 echo Model: granite4.1:3b
echo ==========================================
echo.
echo Pastikan model sudah tersedia dengan:
echo   ollama pull granite4.1:3b
echo.
ollama serve
pause
