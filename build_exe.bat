@echo off
setlocal
cd /d "%~dp0"

if not exist "app\.venv\Scripts\python.exe" (
    echo Virtualenv belum ada. Jalankan setup dependency dulu.
    pause
    exit /b 1
)

app\.venv\Scripts\python.exe -m PyInstaller ^
    --noconfirm ^
    --clean ^
    --windowed ^
    --name "DISC Checker" ^
    --add-data "DISC.xlsx;." ^
    --add-data "template.JPEG;." ^
    --add-data "app\config\answer_boxes.json;app\config" ^
    app\desktop.py

echo.
echo Build selesai: dist\DISC Checker\DISC Checker.exe
pause
