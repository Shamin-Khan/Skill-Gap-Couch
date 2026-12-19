@echo off
cd /d "%~dp0"
echo Run this ONCE while you have internet.
python -m venv .venv || goto :error
.venv\Scripts\python -m pip install -r requirements.txt || goto :error
ollama pull qwen3.5:4b || goto :error
ollama pull nomic-embed-text || goto :error
echo Setup complete. From now on use run.bat (works offline).
pause
exit /b 0
:error
echo Setup failed. Check that Python and Ollama are installed and you are online.
pause
exit /b 1
