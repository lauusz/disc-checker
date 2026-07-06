from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AnswerCell:
    question: int
    option: int
    kind: str
    cell: str


QUESTION_COLUMNS = [
    (1, "B", "D"),
    (9, "I", "K"),
    (17, "P", "R"),
]

QUESTION_BASE_ROWS = [8, 14, 20, 26, 32, 38, 44, 50]


def excel_answer_cells() -> dict[int, dict[str, list[str]]]:
    cells: dict[int, dict[str, list[str]]] = {}
    for start_question, p_col, k_col in QUESTION_COLUMNS:
        for block_index, base_row in enumerate(QUESTION_BASE_ROWS):
            question = start_question + block_index
            cells[question] = {
                "P": [f"{p_col}{base_row + offset}" for offset in range(4)],
                "K": [f"{k_col}{base_row + offset}" for offset in range(4)],
            }
    return cells


def normalized_question_blocks() -> dict[int, tuple[float, float, float, float]]:
    """Approximate question block positions after page perspective correction.

    Coordinates are normalized x, y, width, height on a landscape page image.
    They are intentionally kept in one place so calibration can be adjusted as
    more samples are added.
    """

    col_x = [0.000, 0.335, 0.670]
    col_w = 0.315
    row_y = [0.000, 0.125, 0.250, 0.375, 0.500, 0.625, 0.750, 0.875]
    row_h = 0.105

    blocks: dict[int, tuple[float, float, float, float]] = {}
    for col_index, start_question in enumerate([1, 9, 17]):
        for row_index in range(8):
            blocks[start_question + row_index] = (
                col_x[col_index],
                row_y[row_index],
                col_w,
                row_h,
            )
    return blocks


def answer_box_ratio(kind: str, option: int) -> tuple[float, float, float, float]:
    """Return answer box position inside a question block.

    The block contains: number column, P answer column, K answer column, text.
    """

    if kind not in {"P", "K"}:
        raise ValueError(f"Unknown answer kind: {kind}")
    if option < 1 or option > 4:
        raise ValueError(f"Option must be 1..4, got {option}")

    p_x = 0.155
    k_x = 0.255
    box_w = 0.085
    row_h = 0.25
    return (p_x if kind == "P" else k_x, (option - 1) * row_h, box_w, row_h)


def blank_answer_payload() -> dict[int, dict[str, int | None]]:
    return {question: {"P": None, "K": None} for question in range(1, 25)}
