@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv (
  python -m venv .venv
  .venv\Scripts\python -m pip install --upgrade pip
)
.venv\Scripts\pip install -U -r requirements.txt pyinstaller
copy /y requirements.txt .venv\installed-req.txt >nul
.venv\Scripts\pyinstaller --noconfirm --windowed --name TurboDM --icon app.ico ^
  --collect-submodules yt_dlp --collect-all yt_dlp_ejs --collect-binaries imageio_ffmpeg main.py
echo.
echo تم البناء: dist\TurboDM\TurboDM.exe
if "%~1"=="" if not defined TDM_NOPAUSE pause
