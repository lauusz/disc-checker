from __future__ import annotations

import datetime as dt
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageOps
from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from print_dialog import PrintPreviewDialog
from scanner.excel_report import ReportBuild, build_report
from scanner.excel_writer import export_disc_workbook, safe_filename_name
from scanner.image_scanner import QuestionScan, ScanResult, scan_disc_image
from scanner.mapping import blank_answer_payload


APP_DIR = Path(__file__).resolve().parent


def resource_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    return APP_DIR.parent


def output_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return APP_DIR.parent


PROJECT_ROOT = output_root()
TEMPLATE_PATH = resource_root() / "DISC.xlsx"
OUTPUT_DIR = PROJECT_ROOT / "outputs" / "desktop"
RESULTS_DIR = PROJECT_ROOT / "results"
SUPPORTED_IMAGES = (".jpg", ".jpeg", ".png", ".heic")
MIN_ZOOM = 25
MAX_ZOOM = 300
INPUT_PREVIEW_SIZE = (270, 540)
INDONESIAN_MONTHS = (
    "JANUARI",
    "FEBRUARI",
    "MARET",
    "APRIL",
    "MEI",
    "JUNI",
    "JULI",
    "AGUSTUS",
    "SEPTEMBER",
    "OKTOBER",
    "NOVEMBER",
    "DESEMBER",
)


def participant_payload(name: str, age: str, gender: str, test_date: str) -> dict[str, str]:
    return {
        "name": name.strip(),
        "age": age.strip(),
        "gender": gender.strip(),
        "test_date": test_date.strip(),
    }


def answer_payload_from_values(values: dict[int, dict[str, Any]]) -> dict[int, dict[str, int | None]]:
    answers = blank_answer_payload()
    for question in range(1, 25):
        kinds = values.get(question, {})
        answers[question]["P"] = _option_value(kinds.get("P"))
        answers[question]["K"] = _option_value(kinds.get("K"))
    return answers


def fit_image_size(image_size: tuple[int, int], box_size: tuple[int, int]) -> tuple[int, int]:
    width, height = image_size
    box_width, box_height = box_size
    scale = min(box_width / max(width, 1), box_height / max(height, 1))
    return max(1, round(width * scale)), max(1, round(height * scale))


def clamp_zoom(value: int) -> int:
    return max(MIN_ZOOM, min(MAX_ZOOM, int(value)))


def zoom_image_size(image_size: tuple[int, int], zoom_percent: int) -> tuple[int, int]:
    width, height = image_size
    scale = clamp_zoom(zoom_percent) / 100
    return max(1, round(width * scale)), max(1, round(height * scale))


def fit_zoom_percent(image_size: tuple[int, int], box_size: tuple[int, int]) -> int:
    width, _ = image_size
    fitted_width, _ = fit_image_size(image_size, box_size)
    return clamp_zoom(round((fitted_width / max(width, 1)) * 100))


def answer_grid_position(question: int) -> tuple[int, int]:
    block = (question - 1) // 8
    row = ((question - 1) % 8) + 1
    return row, block * 5


def question_rows(questions: list[QuestionScan]) -> list[dict[str, Any]]:
    by_number = {item.question: item for item in questions}
    rows = []
    for question in range(1, 25):
        item = by_number.get(question)
        rows.append(
            {
                "question": question,
                "p_option": item.p_option if item else None,
                "k_option": item.k_option if item else None,
                "status": item.status if item else "review",
            }
        )
    return rows


def default_test_date() -> str:
    today = dt.date.today()
    return f"{today.day} {INDONESIAN_MONTHS[today.month - 1]} {today.year}"


def _option_value(value: Any) -> int | None:
    try:
        option = int(value)
    except (TypeError, ValueError):
        return None
    return option if 1 <= option <= 4 else None


def pil_to_pixmap(image: Image.Image) -> QPixmap:
    image = image.convert("RGB")
    qimage = QImage(image.tobytes(), image.width, image.height, image.width * 3, QImage.Format.Format_RGB888)
    return QPixmap.fromImage(qimage.copy())  # copy: QImage only borrows the bytes


def load_photo(path: Path) -> Image.Image:
    return ImageOps.exif_transpose(Image.open(path)).convert("RGB")


class _Signals(QObject):
    done = Signal(int, object)
    failed = Signal(int, str)


class _Job(QRunnable):
    """Run fn on the pool; the token lets the window drop results it no longer wants."""

    def __init__(self, token: int, fn: Callable[[], Any]) -> None:
        super().__init__()
        self.token, self.fn, self.signals = token, fn, _Signals()

    def run(self) -> None:
        try:
            result = self.fn()
        except Exception as exc:  # always reported to the operator
            self.signals.failed.emit(self.token, str(exc))
            return
        self.signals.done.emit(self.token, result)


class DiscCheckerWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("DISC Checker")
        self.resize(1360, 780)

        self.photo_path: Path | None = None
        self.scan_result: ScanResult | None = None
        self.result_image: Image.Image | None = None
        self.zoom = 100
        self.answer_boxes: dict[int, dict[str, QComboBox]] = {}
        self.pool = QThreadPool.globalInstance()
        self._jobs: list[_Job] = []  # keep Python refs until the job reports back
        self.scan_token = 0
        self.build_token = 0
        self.build: ReportBuild | None = None
        self.build_key: tuple | None = None
        self.session_dir: Path | None = None
        self.scanning = False
        self.building = False

        self._build_ui()

    # ---- UI construction ---------------------------------------------------
    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        grid = QGridLayout(root)

        left = QVBoxLayout()
        left.addWidget(self._participant_box())
        left.addWidget(self._photo_box(), 1)
        grid.addLayout(left, 0, 0)

        right = QHBoxLayout()
        right.addWidget(self._result_box(), 1)
        right.addWidget(self._answer_box())
        grid.addLayout(right, 0, 1)
        grid.setColumnStretch(1, 1)

        footer = QHBoxLayout()
        self.status = QLabel("Pilih foto lembar DISC untuk mulai.")
        self.export_button = QPushButton("Export Excel")
        self.print_button = QPushButton("Cetak Hasil")
        self.export_button.clicked.connect(self.export_excel)
        self.print_button.clicked.connect(self.print_result)
        footer.addWidget(self.status, 1)
        footer.addWidget(self.export_button)
        footer.addWidget(self.print_button)
        grid.addLayout(footer, 1, 0, 1, 2)
        self._sync_buttons()

    def _participant_box(self) -> QGroupBox:
        box = QGroupBox("Data peserta")
        box.setFixedWidth(300)
        form = QGridLayout(box)
        self.name_edit, self.age_edit = QLineEdit(), QLineEdit()
        self.gender_box = QComboBox()
        self.gender_box.addItems(["", "Perempuan", "Laki-laki"])
        self.date_edit = QLineEdit(default_test_date())
        fields = (
            ("Nama", self.name_edit),
            ("Usia", self.age_edit),
            ("Jenis kelamin", self.gender_box),
            ("Tanggal tes", self.date_edit),
        )
        for row, (label, widget) in enumerate(fields):
            form.addWidget(QLabel(label), row, 0)
            form.addWidget(widget, row, 1)
        form.setColumnStretch(1, 1)
        return box

    def _photo_box(self) -> QGroupBox:
        box = QGroupBox("Foto")
        box.setFixedWidth(300)
        layout = QVBoxLayout(box)
        self.choose_button = QPushButton("Pilih Foto")
        self.choose_button.clicked.connect(self.choose_photo)
        self.photo_label = QLabel("Belum ada foto")
        self.input_preview = QLabel("Preview foto")
        self.input_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.input_preview.setFrameShape(QLabel.Shape.Box)
        self.scan_button = QPushButton("Scan Foto")
        self.scan_button.clicked.connect(self.scan_photo)
        layout.addWidget(self.choose_button)
        layout.addWidget(self.photo_label)
        layout.addWidget(self.input_preview, 1)
        layout.addWidget(self.scan_button)
        return box

    def _result_box(self) -> QGroupBox:
        box = QGroupBox("Preview hasil scan")
        layout = QVBoxLayout(box)
        bar = QHBoxLayout()
        buttons = (("Fit", self.fit_result_image), ("-", lambda: self.zoom_result(-25)), ("+", lambda: self.zoom_result(25)))
        for text, handler in buttons:
            button = QPushButton(text)
            button.setFixedWidth(48)
            button.clicked.connect(handler)
            bar.addWidget(button)
        self.zoom_label = QLabel("100%")
        self.warning_label = QLabel("")
        self.warning_label.setStyleSheet("color:#8a5a00;")
        bar.addWidget(self.zoom_label)
        bar.addWidget(self.warning_label, 1)
        self.result_label = QLabel(EMPTY_RESULT_TEXT)
        self.result_label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.result_scroll = QScrollArea()
        self.result_scroll.setWidget(self.result_label)
        layout.addLayout(bar)
        layout.addWidget(self.result_scroll, 1)
        return box

    def _answer_box(self) -> QGroupBox:
        box = QGroupBox("Review jawaban")
        box.setFixedWidth(540)
        layout = QVBoxLayout(box)
        self.review_hint = QLabel("Belum ada hasil scan.")
        self.review_hint.setWordWrap(True)
        self.answer_grid = QGridLayout()
        layout.addWidget(self.review_hint)
        layout.addLayout(self.answer_grid)
        layout.addStretch(1)
        return box

    # ---- state helpers -------------------------------------------------------
    def participant(self) -> dict[str, str]:
        return participant_payload(
            self.name_edit.text(), self.age_edit.text(), self.gender_box.currentText(), self.date_edit.text()
        )

    def answers(self) -> dict[int, dict[str, int | None]]:
        """Final answers = whatever the review form shows now, operator corrections included."""
        return answer_payload_from_values(
            {q: {k: box.currentText() for k, box in kinds.items()} for q, kinds in self.answer_boxes.items()}
        )

    def _key(self) -> tuple:
        """Identity of everything a report depends on; a different key means the preview is stale."""
        answers = self.answers()
        return (
            tuple(sorted(self.participant().items())),
            tuple((q, a["P"], a["K"]) for q, a in sorted(answers.items())),
            str(self.photo_path),
            id(self.scan_result),
        )

    def _sync_buttons(self) -> None:
        idle = not (self.scanning or self.building)
        has_scan = self.scan_result is not None
        self.choose_button.setEnabled(not self.building)
        self.scan_button.setEnabled(idle and self.photo_path is not None)
        self.export_button.setEnabled(idle and has_scan)
        self.print_button.setEnabled(idle and has_scan)

    def _run(self, token: int, fn: Callable[[], Any], done: Callable, failed: Callable) -> None:
        job = _Job(token, fn)
        self._jobs.append(job)

        def finish(handler):
            def inner(*args):
                self._jobs.remove(job)
                handler(*args)

            return inner

        job.signals.done.connect(finish(done))
        job.signals.failed.connect(finish(failed))
        self.pool.start(job)

    def _discard_session(self) -> None:
        """Drop the cached report and its temp files (PDF + working workbook)."""
        self.build = self.build_key = None
        if self.session_dir:
            shutil.rmtree(self.session_dir, ignore_errors=True)
            self.session_dir = None

    # ---- photo and scan --------------------------------------------------------
    def choose_photo(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Pilih foto lembar DISC", "", "Image files (*.jpg *.jpeg *.png *.heic);;All files (*.*)"
        )
        if not path:
            return
        try:
            preview = load_photo(Path(path))
        except Exception as exc:
            QMessageBox.critical(self, "DISC Checker", f"Foto tidak bisa dibuka.\n{exc}")
            return
        self.scan_token += 1  # a scan still running belongs to the previous photo; its result is dropped
        self.scanning = False
        self.photo_path, self.scan_result = Path(path), None
        self._discard_session()
        self.photo_label.setText(self.photo_path.name)
        size = fit_image_size(preview.size, INPUT_PREVIEW_SIZE)
        self.input_preview.setPixmap(pil_to_pixmap(preview.resize(size, Image.Resampling.LANCZOS)))
        self.result_image = None
        self.result_label.clear()
        self.result_label.setText(EMPTY_RESULT_TEXT)
        self.result_label.adjustSize()
        self.warning_label.setText("")
        self._render_answers([])
        self.status.setText("Foto siap discan.")
        self._sync_buttons()

    def scan_photo(self) -> None:
        if not self.photo_path or self.scanning:
            return
        self.scan_token += 1
        token, photo = self.scan_token, self.photo_path
        debug_dir = OUTPUT_DIR / dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        self.scanning = True
        self.status.setText("Scanning foto...")
        self._sync_buttons()
        self._run(token, lambda: scan_disc_image(photo, debug_dir=debug_dir), self._scan_finished, self._scan_failed)

    def _scan_failed(self, token: int, message: str) -> None:
        if token != self.scan_token:
            return
        self.scanning = False
        self.status.setText("Scan gagal.")
        self._sync_buttons()
        QMessageBox.critical(self, "DISC Checker", message)

    def _scan_finished(self, token: int, result: ScanResult) -> None:
        if token != self.scan_token:
            return
        self.scanning = False
        self.scan_result = result
        self._discard_session()
        rows = question_rows(result.questions)
        self._render_answers(rows)
        flagged = [str(r["question"]) for r in rows if r["status"] != "ok"]
        self.warning_label.setText(f"{len(result.warnings)} item perlu dicek manual." if result.warnings else "")
        self.review_hint.setText(("Perlu diperiksa: no. " + ", ".join(flagged)) if flagged else "Semua soal terbaca jelas.")
        self.status.setText("Scan selesai. Cek jawaban sebelum export atau cetak.")
        if result.debug_image:
            self.result_image = load_photo(Path(result.debug_image))
            self.fit_result_image()
        self._sync_buttons()

    def _render_answers(self, rows: list[dict[str, Any]]) -> None:
        while self.answer_grid.count():
            self.answer_grid.takeAt(0).widget().deleteLater()
        self.answer_boxes = {}
        if not rows:
            self.review_hint.setText("Belum ada hasil scan.")
            return
        for block in range(3):
            for offset, title in enumerate(("No", "P", "K", "Status")):
                self.answer_grid.addWidget(QLabel(f"<b>{title}</b>"), 0, block * 5 + offset)
        for item in rows:
            question = int(item["question"])
            row, column = answer_grid_position(question)
            number = QLabel(f"{question:02d}")
            status = QLabel(str(item["status"]).upper())
            if item["status"] != "ok":
                number.setStyleSheet("color:#b00020; font-weight:700;")
                status.setStyleSheet("color:#b00020; font-weight:700;")
            boxes = {}
            for kind, offset in (("P", 1), ("K", 2)):
                combo = QComboBox()
                combo.addItems(["", "1", "2", "3", "4"])
                combo.setCurrentText(str(item[f"{kind.lower()}_option"] or ""))
                boxes[kind] = combo
                self.answer_grid.addWidget(combo, row, column + offset)
            self.answer_boxes[question] = boxes
            self.answer_grid.addWidget(number, row, column)
            self.answer_grid.addWidget(status, row, column + 3)

    # ---- scan overlay viewer ----------------------------------------------------
    def fit_result_image(self) -> None:
        if self.result_image is None:
            return
        view = self.result_scroll.viewport().size()
        self.zoom = fit_zoom_percent(self.result_image.size, (max(1, view.width() - 20), max(1, view.height() - 20)))
        self._render_result_image()

    def zoom_result(self, delta: int) -> None:
        if self.result_image is None:
            return
        self.zoom = clamp_zoom(self.zoom + delta)
        self._render_result_image()

    def _render_result_image(self) -> None:
        size = zoom_image_size(self.result_image.size, self.zoom)
        self.result_label.setPixmap(pil_to_pixmap(self.result_image.resize(size, Image.Resampling.LANCZOS)))
        self.result_label.adjustSize()
        self.zoom_label.setText(f"{self.zoom}%")

    # ---- Export Excel ---------------------------------------------------------------
    def export_excel(self) -> None:
        if not self.scan_result:
            QMessageBox.warning(self, "DISC Checker", "Scan foto dulu sebelum export.")
            return
        if not TEMPLATE_PATH.exists():
            QMessageBox.critical(self, "DISC Checker", "DISC.xlsx tidak ditemukan di root project.")
            return
        try:
            path = export_disc_workbook(
                template_path=TEMPLATE_PATH,
                output_dir=RESULTS_DIR,
                participant=self.participant(),
                answers=self.answers(),
            )
        except Exception as exc:
            QMessageBox.critical(self, "DISC Checker", str(exc))
            return
        self.status.setText(f"Export selesai: {path.name}")
        dialog = QMessageBox(self)
        dialog.setWindowTitle("DISC Checker")
        dialog.setIcon(QMessageBox.Icon.Information)
        dialog.setText("Excel berhasil disimpan.")
        dialog.setInformativeText(str(path))
        open_excel = dialog.addButton("Buka Excel", QMessageBox.ButtonRole.ActionRole)
        open_folder = dialog.addButton("Buka Folder", QMessageBox.ButtonRole.ActionRole)
        dialog.addButton("Tutup", QMessageBox.ButtonRole.RejectRole)
        dialog.exec()

        clicked = dialog.clickedButton()
        if clicked == open_excel:
            destination = path
        elif clicked == open_folder:
            destination = path.parent
        else:
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(destination))):
            QMessageBox.warning(self, "DISC Checker", f"Tidak bisa membuka:\n{destination}")

    # ---- Cetak Hasil ----------------------------------------------------------------
    def print_result(self) -> None:
        if self.building or self.scanning:  # double-click guard
            return
        if not self.scan_result:
            QMessageBox.warning(self, "DISC Checker", "Scan foto dulu sebelum mencetak.")
            return
        if not TEMPLATE_PATH.exists():
            QMessageBox.critical(self, "DISC Checker", "DISC.xlsx tidak ditemukan.")
            return
        key = self._key()
        if self.build and self.build_key == key and self.build.pdf_path.exists():
            self._show_preview()
            return
        self._discard_session()  # form changed since the last preview: rebuild from the latest data
        self.session_dir = Path(tempfile.mkdtemp(prefix="disc_print_"))
        self.build_token += 1
        token, session = self.build_token, self.session_dir
        participant, answers = self.participant(), self.answers()
        name = safe_filename_name(participant["name"] or "PESERTA")
        self.building = True
        self.status.setText("Menyiapkan laporan di Excel...")
        self._sync_buttons()
        self._run(
            token,
            lambda: build_report(TEMPLATE_PATH, session, participant, answers, name),
            lambda t, build: self._build_finished(t, build, key),
            self._build_failed,
        )

    def _build_failed(self, token: int, message: str) -> None:
        if token != self.build_token:
            return
        self.building = False
        self._discard_session()
        self.status.setText("Laporan gagal dibuat. Data review tetap tersimpan.")
        self._sync_buttons()
        QMessageBox.critical(self, "DISC Checker", message)

    def _build_finished(self, token: int, build: ReportBuild, key: tuple) -> None:
        if token != self.build_token:
            return
        self.building = False
        self.build, self.build_key = build, key
        self.status.setText(f"Laporan siap (profil {build.profile}).")
        self._sync_buttons()
        self._show_preview()

    def _show_preview(self) -> None:
        key = self.build_key
        dialog = PrintPreviewDialog(
            self.build, self.participant()["name"] or "PESERTA", RESULTS_DIR, lambda: self._key() == key, self
        )
        dialog.exec()
        if dialog.archived_path:
            self.status.setText(f"Pekerjaan cetak dikirim. Excel tersimpan di {dialog.archived_path}")
            self._discard_session()  # printed and archived: temp PDF and workbook are no longer needed
        elif dialog.printed:
            self.status.setText("Pekerjaan cetak dikirim, tetapi Excel belum tersimpan.")
        dialog.deleteLater()

    def closeEvent(self, event) -> None:
        self.scan_token += 1
        self.build_token += 1
        self._discard_session()
        super().closeEvent(event)


EMPTY_RESULT_TEXT = "Overlay hasil scan akan tampil di sini"


def main() -> None:
    if sys.platform == "win32":
        os.environ.setdefault("QT_QPA_PLATFORM", "windows:darkmode=0")
    app = QApplication(sys.argv)
    window = DiscCheckerWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
