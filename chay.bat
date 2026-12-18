@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Vietsub Tool

set PY=
py -3.11 --version >nul 2>nul && set PY=py -3.11
if not defined PY ( py -3 --version >nul 2>nul && set PY=py -3 )
if not defined PY ( python --version >nul 2>nul && set PY=python )
if not defined PY (
  echo Khong tim thay Python that tren may.
  echo Cai Python 3.11 tu python.org va tick "Add python.exe to PATH".
  echo Neu da cai roi ma van loi: Settings - Apps - Advanced app settings - App execution aliases - tat python.exe
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo === Lan dau chay: dang tao moi truong, doi vai phut ===
  %PY% -m venv .venv
  if errorlevel 1 (
    echo Khong tao duoc moi truong.
    pause
    exit /b 1
  )
)

if not exist ".venv\da_cai.txt" (
  ".venv\Scripts\python.exe" -m pip install -U pip
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 (
    echo === Cai dat bi loi, xem thong bao phia tren. ===
    pause
    exit /b 1
  )
  echo ok> ".venv\da_cai.txt"
)

".venv\Scripts\python.exe" vietsub_app.py
if errorlevel 1 pause
