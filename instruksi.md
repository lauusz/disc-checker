# Instruksi Pengembangan DISC Checker Full Version

Dokumen ini menjadi rencana kerja setelah template kertas jawaban kosong tersedia. Targetnya bukan lagi MVP, tetapi versi yang stabil untuk dipakai scan lembar jawaban DISC perusahaan dan export otomatis ke file Excel `NAMA_DISC.xlsx`.

## Tujuan Akhir

Membuat aplikasi lokal berbasis upload foto yang dapat:

1. menerima foto lembar jawaban DISC,
2. melakukan alignment foto ke template kertas jawaban kosong,
3. mendeteksi pilihan `P` dan `K` pada 24 soal secara konsisten,
4. menampilkan halaman review/koreksi sebelum export,
5. mengisi template `DISC.xlsx`,
6. menyimpan hasil sebagai `NAMA_DISC.xlsx`,
7. menyediakan mode testing dinamis untuk semua foto di folder `example`.

Tidak menggunakan database dan tidak menggunakan API AI eksternal.

## Input yang Dibutuhkan

Sebelum full version dibuat, siapkan:

1. `template/blank.jpg`
   Foto atau scan lembar jawaban kosong yang benar-benar dipakai untuk test.

2. Template kertas jawaban dengan anchor point
   Idealnya ada 4 titik hitam besar di dekat 4 sudut area kertas atau area grid jawaban. Titik ini harus ikut tercetak pada semua lembar peserta.

3. Sample foto peserta
   Tambahkan bertahap ke folder `example`. Foto boleh dari berbagai angle, lighting, dan perangkat, agar scanner diuji pada kondisi nyata.

4. Ground truth opsional
   File `example/labels.json` berisi jawaban benar untuk sample foto. Ini akan dipakai untuk menghitung akurasi otomatis.

## Hal Penting yang Perlu Diperhatikan

1. Lembar jawaban dan `DISC.xlsx` boleh berbeda pada header, nama, atau instruksi.
   Yang wajib sama adalah urutan 24 soal, 4 opsi per soal, dan posisi logis pilihan `P`/`K`.

2. Scanner tidak boleh mengandalkan koordinat foto mentah.
   Semua foto harus di-warp ke template standar dulu, baru koordinat kotak jawaban dipakai.

3. Deteksi jawaban harus berbasis area kotak, bukan OCR teks.
   Teks soal tidak perlu dibaca karena urutan jawabannya fixed.

4. Harus ada halaman review.
   Walaupun scanner dibuat akurat, aplikasi tetap perlu memberi kesempatan koreksi manual untuk soal yang ragu, kosong, atau terdeteksi ganda.

5. Export Excel harus menjaga formula dan format workbook asli.
   Aplikasi hanya mengisi cell input jawaban dan data peserta, bukan membuat workbook baru dari nol.

## Pipeline Scanner Full Version

Pipeline target:

```text
Upload foto
-> baca EXIF orientation
-> detect 4 anchor point
-> perspective transform ke canvas standar
-> align dengan template kosong
-> crop semua kotak jawaban fixed
-> bandingkan kotak peserta vs template kosong
-> hitung score tinta tambahan
-> pilih 1 P dan 1 K per soal
-> validasi hasil
-> tampilkan review
-> export Excel
```

## Modul yang Akan Dibuat atau Diubah

### 1. Template Manager

File target:

```text
app/scanner/template_manager.py
```

Tugas:

- load `template/blank.jpg`,
- normalisasi template ke canvas standar,
- menyimpan metadata ukuran canvas,
- menyediakan crop template untuk setiap kotak jawaban,
- membaca konfigurasi koordinat dari JSON.

Output pendukung:

```text
app/config/answer_boxes.json
```

Isi JSON:

```json
{
  "canvas": { "width": 2400, "height": 1700 },
  "answers": {
    "1": {
      "P": [[0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]],
      "K": [[0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]
    }
  }
}
```

### 2. Anchor Detection

File target:

```text
app/scanner/anchors.py
```

Tugas:

- mendeteksi 4 titik hitam anchor,
- mengurutkan titik menjadi top-left, top-right, bottom-right, bottom-left,
- melakukan perspective transform,
- memberi error jelas jika anchor tidak ditemukan.

Kriteria:

- anchor harus terdeteksi walau foto agak miring,
- jika kurang dari 4 anchor, hasil scan tidak boleh dipaksa otomatis; status harus masuk review/error.

Status implementasi:

- Deteksi anchor sudah diintegrasikan di `app/scanner/image_scanner.py`.
- Scanner memakai anchor lebih dulu jika template dan foto peserta sama-sama memiliki 4 anchor.
- Jika anchor belum ada/tidak lengkap, scanner fallback ke feature matching.
- Untuk aktivasi penuh, `template.JPEG` perlu diganti dengan versi yang sudah punya 4 anchor dan semua lembar peserta juga harus memakai print-out yang sama.

### 3. Template Alignment

File target:

```text
app/scanner/alignment.py
```

Tugas:

- menerima foto peserta,
- menggunakan anchor untuk warp ke canvas standar,
- opsional fine-tuning alignment dengan fitur garis tabel,
- menghasilkan gambar normalized yang ukurannya sama dengan template.

Kriteria:

- overlay koordinat kotak harus tepat pada kotak jawaban,
- pergeseran kecil harus bisa terlihat di debug image.

### 4. Grid Detection dan Calibration Tool

File target:

```text
app/scanner/grid_detector.py
app/calibrate_template.py
```

Tugas:

- mendeteksi garis tabel pada template kosong,
- membantu membagi area jawaban menjadi cell,
- menghasilkan kandidat koordinat kotak `P` dan `K`,
- menyimpan hasil akhir ke `app/config/answer_boxes.json`.

Catatan:

- Koordinat hasil deteksi boleh dikoreksi manual di JSON jika perlu.
- Setelah koordinat stabil, scanner produksi memakai JSON sebagai sumber utama.

### 5. Mark Detection

File target:

```text
app/scanner/mark_detector.py
```

Tugas:

- crop kotak jawaban dari gambar peserta normalized,
- crop kotak yang sama dari template kosong,
- hitung perbedaan piksel gelap,
- mengurangi pengaruh garis tabel dan teks bawaan,
- menghasilkan score per kotak.

Metode utama:

```text
score = dark_pixels(participant_box - blank_template_box)
```

Kriteria:

- tanda `x` tipis tetap terbaca,
- garis tabel tidak dihitung sebagai jawaban,
- coretan di luar kotak tidak banyak mempengaruhi score.

### 6. Answer Resolver

File target:

```text
app/scanner/answer_resolver.py
```

Tugas:

- memilih opsi dengan score tertinggi untuk `P` dan `K`,
- menghitung confidence,
- mendeteksi kasus invalid:
  - tidak ada jawaban,
  - lebih dari satu jawaban kuat,
  - pilihan `P` dan `K` sama jika aturan melarang,
  - score terlalu dekat,
  - anchor/alignment gagal.

Output per soal:

```json
{
  "question": 1,
  "P": 2,
  "K": 4,
  "status": "ok",
  "confidence": {
    "P": 0.91,
    "K": 0.88
  }
}
```

### 7. Data Mapping ke Excel

File existing:

```text
app/scanner/excel_writer.py
app/scanner/mapping.py
```

Tugas:

- menjaga mapping jawaban ke sheet `DISC Test`,
- mengisi cell `x` sesuai jawaban,
- mengisi data peserta,
- save as `NAMA_DISC.xlsx`,
- memastikan formula Excel recalculated saat file dibuka.

Mapping utama:

```text
Soal 1-8   : P = B, K = D
Soal 9-16  : P = I, K = K
Soal 17-24 : P = P, K = R
```

Baris opsi:

```text
8-11, 14-17, 20-23, 26-29, 32-35, 38-41, 44-47, 50-53
```

### 8. Review UI

File existing:

```text
app/templates/review.html
app/static/style.css
```

Yang perlu ditambahkan:

- preview normalized image,
- overlay kotak jawaban,
- indikator soal `ok`, `review`, atau `error`,
- tampilan score/confidence yang lebih mudah dibaca,
- koreksi manual jawaban `P` dan `K`,
- tombol export hanya setelah user confirm.

### 9. Testing Dinamis

File existing:

```text
app/test_scanner.py
```

Yang perlu ditambahkan:

- membaca semua gambar di `example`,
- menyimpan debug image normalized + overlay,
- membuat `summary.csv`,
- jika ada `example/labels.json`, hitung akurasi:
  - exact question accuracy,
  - P accuracy,
  - K accuracy,
  - jumlah soal review,
  - jumlah error alignment.

Contoh target output:

```text
app/outputs/testing/summary.csv
app/outputs/testing/<nama_file>/normalized.jpg
app/outputs/testing/<nama_file>/overlay.jpg
app/outputs/testing/<nama_file>/scan.json
```

## Struktur Folder Target

```text
disc-checker/
  DISC.xlsx
  instruksi.md
  template/
    blank.jpg
  example/
    IMG_5060.JPG
    labels.json
  app/
    main.py
    requirements.txt
    config/
      answer_boxes.json
    scanner/
      anchors.py
      alignment.py
      answer_resolver.py
      excel_writer.py
      grid_detector.py
      image_scanner.py
      mapping.py
      mark_detector.py
      template_manager.py
    templates/
      index.html
      review.html
    static/
      style.css
    uploads/
    outputs/
```

## Urutan Pengerjaan

1. Simpan template kosong ke `template/blank.jpg`.
2. Tambahkan anchor point pada print-out jika memungkinkan.
3. Implement anchor detection.
4. Implement perspective transform ke canvas standar.
5. Buat calibration tool untuk generate `answer_boxes.json`.
6. Implement template-based mark detection.
7. Implement answer resolver dan confidence logic.
8. Integrasikan scanner baru ke web upload.
9. Perbaiki review UI dengan overlay dan status per soal.
10. Integrasikan export Excel final.
11. Tambahkan testing otomatis dengan `labels.json`.
12. Jalankan regression test pada semua foto di `example`.
13. Kalibrasi threshold sampai hasil stabil.
14. Finalisasi README cara setup dan cara pakai.

## Kriteria Selesai

Versi full dianggap selesai jika:

1. semua foto di `example` bisa diproses tanpa crash,
2. anchor/alignment menghasilkan normalized image yang stabil,
3. overlay kotak jawaban tepat di atas kotak asli,
4. scanner memberi status `review` untuk kasus ragu, bukan mengisi sembarang,
5. export Excel menghasilkan file `NAMA_DISC.xlsx`,
6. sheet `Result` di Excel bisa dipakai untuk print,
7. testing summary menunjukkan akurasi yang dapat diterima berdasarkan `labels.json`,
8. user tetap bisa koreksi manual sebelum export.

## Catatan Keputusan Teknis

- Tetap gunakan OpenCV untuk scanner utama.
- YOLO tidak dipakai di fase full version awal karena template fixed dan anchor/template alignment lebih cocok.
- YOLO dapat dipertimbangkan nanti hanya sebagai pendeteksi tanda `x`, bukan sebagai pengganti mapping fixed.
- Tidak memakai OCR untuk jawaban.
- Data pribadi tetap diinput manual melalui form agar tidak bergantung pada OCR tulisan tangan.
