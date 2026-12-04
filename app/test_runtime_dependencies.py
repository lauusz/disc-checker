from __future__ import annotations

from pathlib import Path

from scanner.excel_report import ReportError, _text_or_raise
from scanner.excel_writer import export_disc_workbook
from scanner.image_scanner import scan_disc_image


def main() -> None:
    requirements = (Path(__file__).resolve().parent / "requirements.txt").read_text(encoding="utf-8").lower()

    assert "flask" not in requirements
    assert "werkzeug" not in requirements
    assert "pyside6" in requirements and "pywin32" in requirements
    assert _text_or_raise("Teks profil", "x") == "Teks profil"
    for bad in (None, "  ", -2146826246, "#N/A"):  # empty or Excel error values must block printing
        try:
            _text_or_raise(bad, "Job Match (Result!B86)")
        except ReportError as exc:
            assert "Job Match" in str(exc)
        else:
            raise AssertionError(bad)
    assert callable(scan_disc_image)
    assert callable(export_disc_workbook)


if __name__ == "__main__":
    main()
