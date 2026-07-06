from __future__ import annotations

from pathlib import Path

from scanner.excel_writer import export_disc_workbook
from scanner.image_scanner import scan_disc_image


def main() -> None:
    requirements = (Path(__file__).resolve().parent / "requirements.txt").read_text(encoding="utf-8").lower()

    assert "flask" not in requirements
    assert "werkzeug" not in requirements
    assert callable(scan_disc_image)
    assert callable(export_disc_workbook)


if __name__ == "__main__":
    main()
