@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv (
  echo انشاء البيئة الافتراضية...
  python -m venv .venv || (echo Python غير مثبت. ثبته من python.org وفعل خيار Add to PATH & pause & exit /b 1)
  .venv\Scripts\python -m pip install --upgrade pip
)
fc /b requirements.txt .venv\installed-req.txt >nul 2>&1 || (
  echo تثبيت/تحديث المكتبات...
  .venv\Scripts\pip install -r requirements.txt && copy /y requirements.txt .venv\installed-req.txt >nul
)
start "" .venv\Scripts\pythonw.exe main.py
