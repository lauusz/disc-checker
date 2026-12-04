# DISC Checker

DISC Checker is a small Windows desktop application for scanning DISC answer sheet photos, reviewing the detected answers, and exporting the result into an Excel file based on the `DISC.xlsx` template.

The app runs locally and does not use any AI API. Image scanning is handled with OpenCV, and Excel output is generated with `openpyxl`.

## Features

- Scan DISC answer sheet photos from image files.
- Supports `JPG`, `JPEG`, `PNG`, and `HEIC` images.
- Shows a scan preview with zoom controls.
- Allows manual review and correction before export.
- Exports results to Excel using the `NAMA_DISC.xlsx` filename format.
- Can be run from source or built into a Windows `.exe`.

## Project Structure

```text
app/
  desktop.py                 PySide6 desktop app (scan, review, Cetak Hasil)
  requirements.txt           Python dependencies
  scanner/                   Scanner and Excel export core
  config/answer_boxes.json   Answer box coordinates

DISC.xlsx                    Excel output template
template.JPEG                Scan reference template
run.bat                      App launcher
build_exe.bat                EXE build script
example/                     Optional local test images, ignored by git
```

## Requirements

- Windows
- Python 3.12 or another compatible Python 3 version
- `DISC.xlsx` and `template.JPEG` must be placed in the project root

## Setup

Run these commands from the project root:

```powershell
python -m venv app/.venv
app\.venv\Scripts\python.exe -m pip install -r app/requirements.txt
```

## Run the App

Fastest option:

```text
Double-click run.bat
```

Or run it from the terminal:

```powershell
app\.venv\Scripts\python.exe app/desktop.py
```

## How to Use

1. Fill in participant data: name, age, gender, and test date.
2. Click `Pilih Foto` and select a DISC answer sheet photo.
3. Click `Scan Foto`.
4. Review the scan preview and detected answers.
5. Correct any wrong or uncertain answers manually.
6. Click `Export Excel` to save `NAMA_DISC.xlsx` and then choose `Buka Excel` or `Buka Folder`. For printing, click `Cetak Hasil`, select a printer in the preview, and click `Cetak`. The Excel archive is saved after the print job is sent.
7. Both actions save Excel files to the `results` folder beside the EXE, or at the project root when running from source.

## Build an EXE

Install PyInstaller inside the virtual environment:

```powershell
app\.venv\Scripts\python.exe -m pip install pyinstaller
```

Then run:

```text
Double-click build_exe.bat
```

The build output will be created at:

```text
dist\DISC Checker\DISC Checker.exe
```

## Test the Scanner

All images inside the `example` folder can be tested automatically:

```powershell
app\.venv\Scripts\python.exe app/test_scanner.py example
```

Debug output and scan summaries are saved to:

```text
app/outputs/testing
```

## Calibrate Answer Boxes

Answer box coordinates are stored in:

```text
app/config/answer_boxes.json
```

Render all boxes as an overlay:

```powershell
app\.venv\Scripts\python.exe app/calibrate_boxes.py render
```

Render a crop for one question:

```powershell
app\.venv\Scripts\python.exe app/calibrate_boxes.py crop 9
```

Move one answer box:

```powershell
app\.venv\Scripts\python.exe app/calibrate_boxes.py nudge 9 P 2 --dx 4 --dy -2
```

If the answer sheet layout changes, update `template.JPEG`, then recheck the coordinates in `answer_boxes.json`.

## GitHub Upload Notes

Important source files to push:

```text
app/
.gitignore
DISC.xlsx
template.JPEG
run.bat
build_exe.bat
README.md
```

Generated folders such as `app/.venv`, `build`, `dist`, and `outputs` usually do not need to be pushed unless you intentionally want to share the built EXE.
