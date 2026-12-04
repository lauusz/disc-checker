"""Render the DISC Result report through a private, hidden Excel instance.

Everything that touches COM lives in build_report(), which must run on one
thread (it initialises COM itself). The template is never opened: we work on
a copy, so neither DISC.xlsx nor the operator's own Excel session is touched.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .mapping import excel_answer_cells

RESULT_SHEET = "Result"
INPUT_SHEET = "DISC Test"
PROFILE_CELL = "CY11"
# (label shown to the operator, anchor cell of the merged block)
DYNAMIC_BLOCKS = (("Deskripsi Kepribadian", "B77"), ("Job Match", "B86"))
MIN_AREA = ("A1", "U89")  # candidate area; widened to include any chart that sticks out
# A4 portrait minus the workbook margins (0.7in sides, 0.75in top/bottom), in points.
PRINTABLE_PT = (595.3 - 2 * 0.7 * 72, 841.9 - 2 * 0.75 * 72)
MIN_READABLE_SCALE = 0.6
MAX_ROW_PT = 409.5  # Excel's hard row-height limit

_XL_PDF = 0
_XL_TOP = -4160
_XL_PORTRAIT = 1
_XL_PAPER_A4 = 9


class ReportError(Exception):
    """Operator-readable failure; the UI shows str(error) and returns to review."""


@dataclass
class ReportBuild:
    workbook_path: Path
    pdf_path: Path
    profile: str
    notices: list[str] = field(default_factory=list)  # layout warnings shown in the preview
    block_heights: dict[str, float] = field(default_factory=dict)
    print_area: str = ""
    page_scale: float = 1.0


def build_report(
    template_path: Path,
    work_dir: Path,
    participant: dict[str, str],
    answers: dict[int, dict[str, int | None]],
    base_name: str,
) -> ReportBuild:
    try:
        import pythoncom
        import win32com.client
    except ImportError as exc:  # pragma: no cover - packaging problem
        raise ReportError(f"pywin32 belum terpasang: {exc}") from exc

    work_dir.mkdir(parents=True, exist_ok=True)
    workbook_path = work_dir / f"{base_name}_DISC.xlsx"
    pdf_path = work_dir / f"{base_name}_Result.pdf"
    shutil.copy2(template_path, workbook_path)

    pythoncom.CoInitialize()
    excel = workbook = None
    pid = None
    try:
        try:
            excel = win32com.client.DispatchEx("Excel.Application")  # always a new, app-owned instance
        except Exception as exc:
            raise ReportError(
                "Microsoft Excel tidak terpasang atau gagal dibuka. Pasang/perbaiki Excel lalu coba lagi. "
                f"Data review tidak berubah.\nDetail: {exc}"
            ) from exc
        pid = _excel_pid(excel)
        excel.Visible = False
        excel.DisplayAlerts = False
        excel.AskToUpdateLinks = False
        try:
            workbook = excel.Workbooks.Open(str(workbook_path))
            return _build(excel, workbook, workbook_path, pdf_path, participant, answers)
        except ReportError:
            raise
        except Exception as exc:
            raise ReportError(f"Excel gagal memproses laporan: {exc}") from exc
    finally:
        _shutdown(excel, workbook, pid)
        pythoncom.CoUninitialize()


def _build(excel, workbook, workbook_path: Path, pdf_path: Path, participant, answers) -> ReportBuild:
    # --- fill input only; formulas, charts and helper sheets stay as they are
    sheet = workbook.Worksheets(INPUT_SHEET)
    for cell, key in (("F2", "name"), ("F3", "age"), ("F4", "gender"), ("F5", "test_date")):
        sheet.Range(cell).Value = participant.get(key, "").strip()
    for question, kinds in excel_answer_cells().items():
        for kind, cells in kinds.items():
            for cell in cells:
                sheet.Range(cell).ClearContents()
            option = answers.get(question, {}).get(kind)
            if isinstance(option, int) and 1 <= option <= 4:
                sheet.Range(cells[option - 1]).Value = "x"

    excel.CalculateFull()
    result = workbook.Worksheets(RESULT_SHEET)

    # --- read the profile and both lookups; refuse to continue on any Excel error
    profile = _text_or_raise(result.Range(PROFILE_CELL).Value, "Kode profil (Result!CY11)")
    texts = {
        label: _text_or_raise(result.Range(anchor).Value, f"{label} (Result!{anchor})")
        for label, anchor in DYNAMIC_BLOCKS
    }

    # --- size the merged blocks from the text of this participant
    heights = {label: _fit_block(workbook, result, anchor, texts[label]) for label, anchor in DYNAMIC_BLOCKS}

    # --- print setup: Result only, one page, A4 portrait
    area = _report_area(result)
    ps = result.PageSetup
    ps.PrintArea = area
    ps.Orientation = _XL_PORTRAIT
    ps.PaperSize = _XL_PAPER_A4
    ps.Zoom = False
    ps.FitToPagesWide = 1
    ps.FitToPagesTall = 1

    rng = result.Range(area)
    scale = min(PRINTABLE_PT[0] / rng.Width, PRINTABLE_PT[1] / rng.Height, 1.0)
    notices = []
    if scale < MIN_READABLE_SCALE:
        notices.append(
            f"Laporan diperkecil ke sekitar {scale:.0%} agar muat satu halaman; teks mungkin sulit dibaca. "
            "Periksa pratinjau sebelum mencetak."
        )

    result.ExportAsFixedFormat(_XL_PDF, str(pdf_path), 0, True, False)  # standard quality, honour print area
    workbook.Save()

    pages = _pdf_pages(pdf_path)
    if pages is not None and pages != 1:
        notices.append(f"Laporan menghasilkan {pages} halaman, bukan 1. Periksa pratinjau sebelum mencetak.")
    return ReportBuild(workbook_path, pdf_path, profile, notices, heights, area, scale)


def _fit_block(workbook, result, anchor: str, text: str) -> float:
    """Resize the rows of the merged block at `anchor` so `text` fits. Returns total height in points.

    AutoFit ignores merged cells, so measure in a scratch cell that has the same font, wrap and
    pixel width as the merged area, let Excel auto-fit that row, then spread the height over the block.
    """
    merged = result.Range(anchor).MergeArea
    rows = merged.Rows.Count
    width_pt = merged.Width

    scratch = workbook.Worksheets.Add(After=workbook.Worksheets(workbook.Worksheets.Count))
    try:
        cell = scratch.Range("A1")
        font = merged.Cells(1, 1).Font
        cell.Font.Name, cell.Font.Size = font.Name, font.Size
        cell.Font.Bold, cell.Font.Italic = font.Bold, font.Italic
        cell.WrapText = True
        cell.VerticalAlignment = _XL_TOP
        cell.HorizontalAlignment = merged.Cells(1, 1).HorizontalAlignment
        cell.IndentLevel = merged.Cells(1, 1).IndentLevel
        cell.NumberFormat = "@"  # text starting with "=" must not become a formula
        column = scratch.Columns(1)
        column.ColumnWidth = 10
        for _ in range(4):  # converge on the merged width (column widths are pixel-quantised)
            column.ColumnWidth = column.ColumnWidth * width_pt / column.Width
        cell.Value = text
        scratch.Rows(1).AutoFit()
        needed = scratch.Rows(1).RowHeight
    finally:
        scratch.Delete()

    total = min(needed + font.Size * 0.5, MAX_ROW_PT * rows)  # half a line of slack for printer font metrics
    per_row = min(max(total / rows, 4.0), MAX_ROW_PT)
    for index in range(1, rows + 1):
        merged.Rows(index).RowHeight = per_row
    return per_row * rows


def _report_area(result) -> str:
    """A1:U89, widened if a chart/shape reaches beyond it. Helper columns (BH+, CY) stay outside."""
    last_row = result.Range(MIN_AREA[1]).Row
    last_col = result.Range(MIN_AREA[1]).Column
    for shape in result.Shapes:
        corner = shape.BottomRightCell
        last_row, last_col = max(last_row, corner.Row), max(last_col, corner.Column)
    return result.Range(result.Cells(1, 1), result.Cells(last_row, last_col)).Address


def _text_or_raise(value, label: str) -> str:
    # win32com returns cell errors (#N/A, #REF!, ...) as large negative ints
    if value is None or str(value).strip() == "":
        raise ReportError(f"{label} kosong. Periksa jawaban P/K yang belum terisi, lalu coba lagi.")
    if isinstance(value, int) and value < -2146820000:
        raise ReportError(f"{label} berisi error Excel. Periksa jawaban P/K di form review, lalu coba lagi.")
    text = str(value)
    if text.startswith("#") and text.rstrip("!?").upper() in ("#N/A", "#REF", "#VALUE", "#NAME", "#DIV/0", "#NUM", "#NULL"):
        raise ReportError(f"{label} berisi error Excel ({text}). Periksa jawaban P/K di form review, lalu coba lagi.")
    return text


def _pdf_pages(pdf_path: Path) -> int | None:
    try:
        from PySide6.QtPdf import QPdfDocument

        doc = QPdfDocument()
        doc.load(str(pdf_path))
        return doc.pageCount()
    except Exception:
        return None


def _excel_pid(excel) -> int | None:
    try:
        import win32process

        return win32process.GetWindowThreadProcessId(excel.Hwnd)[1]
    except Exception:
        return None


def _shutdown(excel, workbook, pid: int | None) -> None:
    """Close our workbook and make sure the Excel we started is gone, even after a failure."""
    for step in (lambda: workbook.Close(False), lambda: excel.Quit()):
        try:
            step()
        except Exception:
            pass
    if pid is None:
        return
    try:
        import win32api
        import win32con

        handle = win32api.OpenProcess(win32con.PROCESS_TERMINATE | win32con.SYNCHRONIZE, False, pid)
        try:
            if win32api.WaitForSingleObject(handle, 5000) == win32con.WAIT_TIMEOUT:
                win32api.TerminateProcess(handle, 1)  # hung Quit: kill only our own instance
        finally:
            win32api.CloseHandle(handle)
    except Exception:
        pass  # process already gone
