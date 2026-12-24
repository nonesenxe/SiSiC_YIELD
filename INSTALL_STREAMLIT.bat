@echo off
cd /d "%~dp0"
py -3 -m venv .venv
if errorlevel 1 goto fail
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto fail
echo Ready. Configure .streamlit\secrets.toml, then run RUN_STREAMLIT.bat.
pause
exit /b 0
:fail
echo Installation failed. Check Python 3.11+ and network access.
pause
exit /b 1
