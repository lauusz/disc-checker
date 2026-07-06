# DISC Checker Core

Core scanner untuk membaca lembar jawaban DISC dari file foto, mengisi template `DISC.xlsx`, lalu menyimpan file Excel baru dengan format `NAMA_DISC.xlsx`.

## Setup

Jalankan dari root project:

```powershell
python -m venv app/.venv
app\.venv\Scripts\python.exe -m pip install -r app/requirements.txt
```

## Menjalankan Desktop App

```powershell
app\.venv\Scripts\python.exe app/desktop.py
```

Atau double-click:

```text
run.bat
```

## Build EXE

Install PyInstaller di venv build machine:

```powershell
app\.venv\Scripts\python.exe -m pip install pyinstaller
```

Lalu double-click:

```text
build_exe.bat
```

Hasilnya:

```text
dist\DISC Checker\DISC Checker.exe
```

## Alur Core

```text
pilih foto -> Scan Foto -> review/koreksi jawaban -> Export Excel
```

Preview hasil scan tampil di panel utama dengan tombol `Fit`, `-`, dan `+` untuk zoom. Koreksi jawaban ada di panel kanan dengan susunan 3 kolom: 1-8, 9-16, dan 17-24.

Format yang didukung: JPG, JPEG, PNG, dan HEIC.

## Testing Dinamis Folder Example

Semua file gambar di folder `example` akan dibaca otomatis.

```powershell
app\.venv\Scripts\python.exe app/test_scanner.py example
```

Hasil debug dan ringkasan capture ada di:

```text
app/outputs/testing
```

## Template Scan

Scanner memakai file berikut sebagai referensi:

```text
template.JPEG
```

File ini harus berada di root project, sejajar dengan `DISC.xlsx`. Foto peserta akan disejajarkan ke `template.JPEG` dengan feature matching/homography.

Koordinat kotak jawaban sekarang bersifat fixed/manual di:

```text
app/config/answer_boxes.json
```

Scanner memakai JSON ini saat proses scan, bukan melakukan grid auto-detection setiap runtime. Jika posisi kotak masih perlu dikoreksi, ubah koordinat di file JSON tersebut.

Jika layout kertas jawaban berubah, ganti `template.JPEG` dengan template kosong terbaru lalu jalankan ulang test scanner.

### Anchor Points

Capture engine sekarang mendukung anchor point. Jika `template.JPEG` dan foto peserta sama-sama memiliki 4 titik anchor hitam solid, alignment akan memakai anchor terlebih dahulu. Jika anchor belum ada atau tidak lengkap, engine otomatis fallback ke feature matching.

Rekomendasi anchor:

- 4 lingkaran hitam solid.
- Diameter sekitar 8-10 mm.
- Diletakkan mengelilingi area grid jawaban, bukan di area instruksi.
- Jangan menempel ke garis tabel, teks, atau kotak jawaban.
- Harus ikut tercetak di template kosong dan semua lembar peserta.

Urutan anchor yang dipakai otomatis:

```text
kiri atas -> kanan atas -> kanan bawah -> kiri bawah
```

Untuk mengecek metode alignment yang dipakai, lihat file `scan.json` pada output testing. Field `alignment.method` akan bernilai `anchors` atau `features`.

### Kalibrasi Manual Kotak

Render overlay semua kotak:

```powershell
app\.venv\Scripts\python.exe app/calibrate_boxes.py render
```

Render crop satu nomor:

```powershell
app\.venv\Scripts\python.exe app/calibrate_boxes.py crop 9
```

Geser satu kotak, misalnya soal 9 kolom P opsi 2 digeser 4px ke kanan dan 2px ke atas:

```powershell
app\.venv\Scripts\python.exe app/calibrate_boxes.py nudge 9 P 2 --dx 4 --dy -2
```

Geser semua kotak di satu soal:

```powershell
app\.venv\Scripts\python.exe app/calibrate_boxes.py nudge 17 all all --dx -3 --dy 2
```

Set koordinat eksplisit:

```powershell
app\.venv\Scripts\python.exe app/calibrate_boxes.py set 9 P 2 1176 724 80 70
```

## Catatan MVP

- Input utama memakai file foto dari perangkat.
- Nama, usia, jenis kelamin, dan tanggal tes diisi manual dari form agar akurat.
- Scanner tidak memakai API AI; hanya OpenCV lokal.
- Jika hasil scan ragu, koreksi jawaban di UI native sebelum export Excel.
