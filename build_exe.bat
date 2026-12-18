@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Dong goi VietsubTool

set PY=
py -3.11 --version >nul 2>nul && set PY=py -3.11
if not defined PY ( py -3 --version >nul 2>nul && set PY=py -3 )
if not defined PY ( python --version >nul 2>nul && set PY=python )
if not defined PY (
  echo Khong tim thay Python. Cai Python 3.11 tu python.org (nho tick "Add python.exe to PATH"),
  echo hoac dung cach GitHub Actions trong HUONG_DAN.txt - khong can cai gi.
  pause
  exit /b 1
)

echo === Dung Python: %PY% ===
%PY% -c "import sys;print('Phien ban:',sys.version.split()[0])"

if not exist ".build\Scripts\python.exe" %PY% -m venv .build
if errorlevel 1 (
  echo Khong tao duoc moi truong .build
  pause
  exit /b 1
)

".build\Scripts\python.exe" -m pip install -U pip
".build\Scripts\python.exe" -m pip install -r requirements.txt
".build\Scripts\python.exe" -m pip install "pyinstaller==6.22.3"
if errorlevel 1 (
  echo === Cai thu vien loi. Xem dong loi phia tren. ===
  pause
  exit /b 1
)

".build\Scripts\python.exe" -m PyInstaller VietsubTool.spec --noconfirm --clean
if errorlevel 1 (
  echo === Dong goi loi. ===
  pause
  exit /b 1
)

rem Model Whisper: dong san vao goi de chay offline. Loi thi van build tiep (app tu tai khi co mang).
".build\Scripts\python.exe" tools\tai_model.py dist\VietsubTool\models small
if errorlevel 1 echo [CANH BAO] Khong tai duoc model - app se tu tai lan dau chay (can mang).

start /wait "" "dist\VietsubTool\VietsubTool.exe" --selftest
type "dist\VietsubTool\selftest.log"

echo.
echo XONG. App nam o thu muc dist\VietsubTool - chep CA thu muc di dau cung chay duoc.
echo Muon chay bang GPU: python tools\tai_cuda.py  (tai them ~1.1GB), roi mo lai app.
pause
