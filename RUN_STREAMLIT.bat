@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
 echo Run INSTALL_STREAMLIT.bat first.
 pause
 exit /b 1
)
.venv\Scripts\python.exe -m streamlit run streamlit_app.py
pause
