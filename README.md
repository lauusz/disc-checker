# DISC Checker

DISC Checker adalah aplikasi desktop sederhana untuk membaca foto lembar jawaban DISC, membantu review jawaban hasil scan, lalu mengekspor hasilnya ke file Excel berdasarkan template `DISC.xlsx`.

Aplikasi ini berjalan lokal di Windows dan tidak memakai API AI. Proses scan menggunakan OpenCV, sedangkan hasil akhir ditulis ke workbook Excel dengan `openpyxl`.

## Fitur

- Scan foto lembar jawaban DISC dari file gambar.
- Mendukung format `JPG`, `JPEG`, `PNG`, dan `HEIC`.
- Preview hasil scan dengan kontrol zoom.
- Review dan koreksi jawaban manual sebelum export.
- Export hasil ke file Excel dengan format `NAMA_DISC.xlsx`.
- Bisa dijalankan dari source atau dibuild menjadi file `.exe`.

## Struktur Penting

```text
app/
  desktop.py                 Aplikasi desktop Tkinter
  requirements.txt           Dependency Python
  scanner/                   Core scanner dan export Excel
  config/answer_boxes.json   Koordinat kotak jawaban

DISC.xlsx                    Template output Excel
template.JPEG                Template referensi scan
run.bat                      Shortcut menjalankan aplikasi
build_exe.bat                Script build aplikasi menjadi EXE
example/                     Contoh foto untuk testing
```

## Kebutuhan

- Windows
- Python 3.12 atau versi Python 3 yang kompatibel
- File `DISC.xlsx` dan `template.JPEG` harus berada di root project

## Setup

Jalankan dari root project:

```powershell
python -m venv app/.venv
app\.venv\Scripts\python.exe -m pip install -r app/requirements.txt
```

## Menjalankan Aplikasi

Cara cepat:

```text
Double-click run.bat
```

Atau jalankan lewat terminal:

```powershell
app\.venv\Scripts\python.exe app/desktop.py
```

## Cara Pemakaian

1. Isi data peserta: nama, usia, jenis kelamin, dan tanggal tes.
2. Klik `Pilih Foto`, lalu pilih foto lembar jawaban DISC.
3. Klik `Scan Foto`.
4. Cek preview hasil scan dan panel review jawaban.
5. Koreksi jawaban yang masih salah atau perlu dicek manual.
6. Klik `Export Excel`.
7. Pilih folder output.
8. File Excel hasil export akan tersimpan dengan format `NAMA_DISC.xlsx`.

## Build Menjadi EXE

Install PyInstaller di virtual environment:

```powershell
app\.venv\Scripts\python.exe -m pip install pyinstaller
```

Lalu jalankan:

```text
Double-click build_exe.bat
```

Hasil build akan berada di:

```text
dist\DISC Checker\DISC Checker.exe
```

## Testing Scanner

Semua gambar di folder `example` bisa dites otomatis:

```powershell
app\.venv\Scripts\python.exe app/test_scanner.py example
```

Output debug dan ringkasan scan tersimpan di:

```text
app/outputs/testing
```

## Kalibrasi Kotak Jawaban

Koordinat kotak jawaban berada di:

```text
app/config/answer_boxes.json
```

Render overlay semua kotak:

```powershell
app\.venv\Scripts\python.exe app/calibrate_boxes.py render
```

Render crop satu nomor:

```powershell
app\.venv\Scripts\python.exe app/calibrate_boxes.py crop 9
```

Geser satu kotak:

```powershell
app\.venv\Scripts\python.exe app/calibrate_boxes.py nudge 9 P 2 --dx 4 --dy -2
```

Jika layout kertas berubah, perbarui `template.JPEG`, lalu cek ulang koordinat di `answer_boxes.json`.

## Catatan Upload ke GitHub

File source yang penting untuk di-push:

```text
app/
DISC.xlsx
template.JPEG
run.bat
build_exe.bat
README.md
```

Folder hasil generate seperti `app/.venv`, `build`, `dist`, dan `outputs` biasanya tidak perlu ikut di-push kecuali memang ingin membagikan hasil build EXE.
