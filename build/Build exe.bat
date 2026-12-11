@echo off
chcp 65001 >nul
rem Build lai "Pam Muse.exe" sau khi sua code Python (sua giao dien web\ thi khong can build, chi F5).
rem Kem theo: dong goi lai bo cai may chay (data\goi-may-chay.zip) de admin nhom tai tren web.
cd /d "%~dp0.."
set DIST=%TEMP%\pammuse-dist
set WORK=%TEMP%\pammuse-build
set GOI=%TEMP%\pammuse-goi

python -m PyInstaller --noconfirm --clean --windowed --onedir --name "Pam Muse" --icon "%~dp0assets\logo.ico" --contents-directory _app --paths src --distpath "%DIST%" --workpath "%WORK%" --specpath "%WORK%" src\app.py || (pause & exit /b 1)

echo Dang tat Pam Muse cu...
curl -s -X POST -H "Host: 127.0.0.1:8797" http://127.0.0.1:8797/api/tat >nul 2>&1
timeout /t 5 >nul
taskkill /IM "Pam Muse.exe" /F >nul 2>&1
timeout /t 2 >nul
rmdir /s /q _app
xcopy /e /i /y "%DIST%\Pam Muse\_app" _app >nul
copy /y "%DIST%\Pam Muse\Pam Muse.exe" . >nul

echo Dang dong goi bo cai may chay...
rmdir /s /q "%GOI%" 2>nul
xcopy /e /i /y "%DIST%\Pam Muse\_app" "%GOI%\Pam Muse\_app" >nul
copy /y "%DIST%\Pam Muse\Pam Muse.exe" "%GOI%\Pam Muse\" >nul
type nul > "%GOI%\Pam Muse\_app\chi-may-chay"
powershell -NoProfile -Command "Compress-Archive -Path '%GOI%\Pam Muse' -DestinationPath 'data\goi-may-chay.zip' -Force"

start "" "Pam Muse.exe"
echo Xong: Pam Muse.exe + data\goi-may-chay.zip
pause
