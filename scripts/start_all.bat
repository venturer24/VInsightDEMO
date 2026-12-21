@echo off
set "ROOT=%~dp0.."
echo Starting VInsight stack...
echo.
start "VInsight - Ollama" "%ComSpec%" /k ""%~dp0start_ollama.bat""
timeout /t 2 /nobreak >nul
start "VInsight - Langflow" "%ComSpec%" /k ""%~dp0start_langflow.bat""
timeout /t 4 /nobreak >nul
start "VInsight - Flask" "%ComSpec%" /k ""%~dp0start_vinsight.bat""
echo.
echo 3 terminal telah dibuka.
pause
