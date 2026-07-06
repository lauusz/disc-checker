from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import desktop
from desktop import (
    INPUT_PREVIEW_SIZE,
    answer_payload_from_values,
    answer_grid_position,
    clamp_zoom,
    fit_image_size,
    fit_zoom_percent,
    output_root,
    participant_payload,
    question_rows,
    resource_root,
    zoom_image_size,
)


@dataclass
class FakeQuestion:
    question: int
    p_option: int | None
    k_option: int | None
    status: str


def main() -> None:
    assert participant_payload(" Budi ", " 25 TAHUN ", " Laki-laki ", " 3 JULI 2026 ") == {
        "name": "Budi",
        "age": "25 TAHUN",
        "gender": "Laki-laki",
        "test_date": "3 JULI 2026",
    }
    assert answer_payload_from_values({1: {"P": "2", "K": ""}, 2: {"P": "x", "K": "4"}})[1] == {
        "P": 2,
        "K": None,
    }
    assert answer_payload_from_values({2: {"P": "x", "K": "4"}})[2] == {"P": None, "K": 4}
    assert fit_image_size((4000, 2000), (800, 600)) == (800, 400)
    assert fit_image_size((100, 300), (800, 600)) == (200, 600)
    assert INPUT_PREVIEW_SIZE[0] <= 280
    assert fit_image_size((3024, 4032), INPUT_PREVIEW_SIZE)[0] <= 280
    assert clamp_zoom(10) == 25
    assert clamp_zoom(500) == 300
    assert zoom_image_size((1000, 500), 50) == (500, 250)
    assert fit_zoom_percent((4000, 2000), (800, 600)) == 25
    assert resource_root() == Path(__file__).resolve().parents[1]
    assert output_root() == Path(__file__).resolve().parents[1]
    assert answer_grid_position(1) == (1, 0)
    assert answer_grid_position(8) == (8, 0)
    assert answer_grid_position(9) == (1, 5)
    assert answer_grid_position(16) == (8, 5)
    assert answer_grid_position(17) == (1, 10)
    assert answer_grid_position(24) == (8, 10)

    rows = question_rows([FakeQuestion(2, 1, 4, "ok")])
    assert len(rows) == 24
    assert rows[0]["question"] == 1
    assert rows[0]["status"] == "review"
    assert rows[1]["question"] == 2
    assert rows[1]["p_option"] == 1
    assert rows[1]["k_option"] == 4
    assert set(rows[1]) == {"question", "p_option", "k_option", "status"}

    original_frozen = getattr(desktop.sys, "frozen", None)
    original_meipass = getattr(desktop.sys, "_MEIPASS", None)
    original_executable = desktop.sys.executable
    try:
        desktop.sys.frozen = True
        desktop.sys._MEIPASS = r"C:\Temp\disc-checker\_internal"
        desktop.sys.executable = r"C:\Temp\disc-checker\DISC Checker.exe"
        assert resource_root() == Path(r"C:\Temp\disc-checker\_internal")
        assert output_root() == Path(r"C:\Temp\disc-checker")
    finally:
        if original_frozen is None:
            delattr(desktop.sys, "frozen")
        else:
            desktop.sys.frozen = original_frozen
        if original_meipass is None:
            delattr(desktop.sys, "_MEIPASS")
        else:
            desktop.sys._MEIPASS = original_meipass
        desktop.sys.executable = original_executable


if __name__ == "__main__":
    main()
