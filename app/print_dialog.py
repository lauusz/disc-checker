"""One-page preview of the Excel-rendered PDF, printer selection, and archive save."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QPainter
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtPrintSupport import QPrinter, QPrinterInfo
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from scanner.excel_report import ReportBuild
from scanner.excel_writer import safe_filename_name, unique_path

MAX_PRINT_DPI = 300  # plenty for text and charts; higher only grows the page bitmap


def check_folder(folder: Path) -> str | None:
    """Return an error message if the archive folder cannot be written, else None."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=folder):
            pass
    except OSError as exc:
        return f"Folder tidak bisa ditulis: {folder}\n{exc}"
    return None


class PrintPreviewDialog(QDialog):
    def __init__(
        self,
        build: ReportBuild,
        name: str,
        archive_dir: Path,
        is_current: Callable[[], bool],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Pratinjau Cetak Hasil")
        self.resize(760, 920)
        self.build = build
        self.name = name
        self.archive_dir = archive_dir
        self.is_current = is_current
        self.printed = False
        self.archived_path: Path | None = None
        self._busy = False

        self.document = QPdfDocument(self)
        self.document.load(str(build.pdf_path))
        self.view = QPdfView(self)
        self.view.setDocument(self.document)
        self.view.setPageMode(QPdfView.PageMode.SinglePage)
        self.view.setZoomMode(QPdfView.ZoomMode.FitInView)

        self.notice = QLabel("\n".join(build.notices))
        self.notice.setWordWrap(True)
        self.notice.setStyleSheet("color:#8a5a00; font-weight:600;")
        self.notice.setVisible(bool(build.notices))
        self.printer_combo = QComboBox()
        self.printer_combo.setPlaceholderText("Pilih printer")
        self.printer_combo.addItems(QPrinterInfo.availablePrinterNames())
        self.printer_combo.setCurrentIndex(self.printer_combo.findText(QPrinterInfo.defaultPrinterName()))
        has_printers = self.printer_combo.count() > 0
        self.printer_combo.setEnabled(has_printers)
        printer_label = QLabel("&Printer")
        printer_label.setBuddy(self.printer_combo)
        printer_row = QHBoxLayout()
        printer_row.addWidget(printer_label)
        printer_row.addWidget(self.printer_combo, 1)

        self.status = QLabel("Belum dicetak." if has_printers else "Tidak ada printer yang terpasang di Windows.")
        self.status.setWordWrap(True)

        self.print_button = QPushButton("Cetak")
        self.print_button.setAutoDefault(False)
        self.save_button = QPushButton("Ulangi simpan Excel")
        self.save_button.setVisible(False)
        close_button = QPushButton("Tutup")
        self.print_button.clicked.connect(self.print_report)
        self.printer_combo.currentIndexChanged.connect(self._sync_print_button)
        self.save_button.clicked.connect(self._archive)
        close_button.clicked.connect(self.reject)
        self._sync_print_button()

        buttons = QHBoxLayout()
        buttons.addWidget(self.status, 1)
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.print_button)
        buttons.addWidget(close_button)
        layout = QVBoxLayout(self)
        layout.addWidget(self.notice)
        layout.addWidget(self.view, 1)
        layout.addLayout(printer_row)
        layout.addLayout(buttons)

    # -- printing -------------------------------------------------------------
    def _sync_print_button(self) -> None:
        self.print_button.setEnabled(not self._busy and self.printer_combo.currentIndex() >= 0)

    def print_report(self) -> None:
        if self._busy or self.printer_combo.currentIndex() < 0:
            return
        self._busy = True
        self.print_button.setEnabled(False)
        try:
            self._print_report()
        finally:
            self._busy = False
            self._sync_print_button()

    def _print_report(self) -> None:
        if not self.is_current():
            QMessageBox.warning(self, "DISC Checker", "Data berubah sejak pratinjau dibuat. Tutup dan tekan Cetak Hasil lagi.")
            return
        printer_name = self.printer_combo.currentText()
        printer_info = QPrinterInfo.printerInfo(printer_name)
        printer = QPrinter(printer_info, QPrinter.PrinterMode.HighResolution)
        if not printer.isValid() or printer.printerName() != printer_name:
            problem = f"Printer tidak tersedia: {printer_name}"
            self.status.setText(problem)
            QMessageBox.warning(self, "DISC Checker", problem)
            return
        problem = check_folder(self.archive_dir)
        if problem:
            self.status.setText(problem)
            QMessageBox.warning(self, "DISC Checker", problem)
            return
        error = self._send_to_printer(printer)
        if error:
            self.status.setText(f"Pengiriman ke printer gagal: {error}")
            QMessageBox.critical(self, "DISC Checker", f"Pengiriman ke printer gagal:\n{error}")
            return
        self.printed = True
        self.archived_path = None
        self._archive()

    def _send_to_printer(self, printer: QPrinter) -> str | None:
        painter = QPainter()
        if not painter.begin(printer):
            return "printer tidak bisa dibuka."
        try:
            for page in range(self.document.pageCount()):
                if page:
                    printer.newPage()
                target = painter.viewport()
                size = self.document.pagePointSize(page)
                scale = min(target.width() / size.width(), target.height() / size.height())
                width, height = round(size.width() * scale), round(size.height() * scale)
                cap = MAX_PRINT_DPI / max(printer.resolution(), 1)
                image = self.document.render(page, QSize(max(1, round(width * min(cap, 1))), max(1, round(height * min(cap, 1)))))
                if image.isNull():
                    return "halaman PDF gagal dirender."
                x = target.x() + (target.width() - width) // 2
                y = target.y() + (target.height() - height) // 2
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                painter.drawImage(x, y, image.scaled(width, height, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation))
        finally:
            painter.end()
        if printer.printerState() == QPrinter.PrinterState.Error:
            return "printer melaporkan error."
        return None

    # -- archive --------------------------------------------------------------
    def _archive(self) -> None:
        sent = "Pekerjaan cetak dikirim ke printer (kertas belum tentu sudah keluar)."
        try:
            self.archive_dir.mkdir(parents=True, exist_ok=True)
            target = unique_path(self.archive_dir / f"{safe_filename_name(self.name)}_DISC.xlsx")
            shutil.copy2(self.build.workbook_path, target)
        except OSError as exc:
            self.save_button.setVisible(True)
            self.status.setText(f"{sent}\nExcel BELUM tersimpan: {exc}")
            QMessageBox.warning(self, "DISC Checker", f"{sent}\n\nExcel belum tersimpan:\n{exc}\n\nGunakan 'Ulangi simpan Excel' (tanpa mencetak ulang).")
            return
        self.archived_path = target
        self.save_button.setVisible(False)
        self.status.setText(f"{sent}\nExcel tersimpan di {target}")

    def reject(self) -> None:
        # QDialog.closeEvent and Esc both route here, so this guards every way out.
        if self.printed and self.archived_path is None:
            answer = QMessageBox.question(self, "DISC Checker", "Excel belum tersimpan. Tutup tanpa menyimpan arsip?")
            if answer != QMessageBox.StandardButton.Yes:
                return
        super().reject()
