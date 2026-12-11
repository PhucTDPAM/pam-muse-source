@echo off
chcp 65001 >nul
rem Chay Pam Muse tu ma nguon (src\) - dung khi dang sua code. Nguoi dung binh thuong mo "Pam Muse.exe".
cd /d "%~dp0"
python -c "import playwright" 2>nul || (
  echo Dang cai Playwright...
  python -m pip install playwright
)
title Pam Muse (ma nguon)
python -B src\app.py
if errorlevel 1 pause
