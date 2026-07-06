from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from .mapping import excel_answer_cells


def safe_filename_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9 _.-]+", "", name).strip()
    cleaned = re.sub(r"\s+", "_", cleaned)
    return cleaned or "PESERTA"


def export_disc_workbook(
    template_path: Path,
    output_dir: Path,
    participant: dict[str, str],
    answers: dict[int, dict[str, int | None]],
) -> Path:
    workbook = load_workbook(template_path)
    sheet = workbook["DISC Test"]
    answer_cells = excel_answer_cells()

    sheet["F2"] = participant.get("name", "").strip()
    sheet["F3"] = participant.get("age", "").strip()
    sheet["F4"] = participant.get("gender", "").strip()
    sheet["F5"] = participant.get("test_date", "").strip()

    for question, kinds in answer_cells.items():
        for kind, cells in kinds.items():
            for cell in cells:
                sheet[cell] = None
            option = answers.get(question, {}).get(kind)
            if isinstance(option, int) and 1 <= option <= 4:
                sheet[cells[option - 1]] = "x"

    workbook.calculation.fullCalcOnLoad = True
    workbook.calculation.forceFullCalc = True

    output_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{safe_filename_name(participant.get('name', 'PESERTA'))}_DISC.xlsx"
    output_path = unique_path(output_dir / filename)
    workbook.save(output_path)
    return output_path


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem = path.stem
    suffix = path.suffix
    parent = path.parent
    counter = 2
    while True:
        candidate = parent / f"{stem}_{counter}{suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def normalize_answers(raw: dict[str, Any]) -> dict[int, dict[str, int | None]]:
    answers: dict[int, dict[str, int | None]] = {}
    for question in range(1, 25):
        answers[question] = {
            "P": _to_option(raw.get(f"q{question}_P")),
            "K": _to_option(raw.get(f"q{question}_K")),
        }
    return answers


def _to_option(value: Any) -> int | None:
    try:
        option = int(value)
    except (TypeError, ValueError):
        return None
    return option if 1 <= option <= 4 else None
