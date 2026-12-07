@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === بناء نسخة exe ===
set TDM_NOPAUSE=1
call build.bat
echo === تجهيز ملفات الإصدار ===
.venv\Scripts\python tools\make_release.py
echo.
echo ارفع الملفات الموجودة في مجلد release على GitHub (Releases - Draft a new release)
explorer release
pause
