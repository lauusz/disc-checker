from __future__ import annotations

import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from functools import lru_cache

import numpy as np
from PIL import Image, ImageOps

from .mapping import blank_answer_payload

try:
    from pillow_heif import register_heif_opener

    register_heif_opener()
except ModuleNotFoundError:
    pass


@dataclass
class BoxScore:
    question: int
    kind: str
    option: int
    score: float
    x: int
    y: int
    w: int
    h: int


@dataclass
class QuestionScan:
    question: int
    p_option: int | None
    k_option: int | None
    p_confidence: float
    k_confidence: float
    status: str
    scores: list[BoxScore]


@dataclass
class ScanResult:
    answers: dict[int, dict[str, int | None]]
    questions: list[QuestionScan]
    debug_image: str | None
    warnings: list[str]

    def to_json_dict(self) -> dict:
        return {
            "answers": {str(k): v for k, v in self.answers.items()},
            "questions": [
                {
                    "question": item.question,
                    "p_option": item.p_option,
                    "k_option": item.k_option,
                    "p_confidence": item.p_confidence,
                    "k_confidence": item.k_confidence,
                    "status": item.status,
                    "scores": [asdict(score) for score in item.scores],
                }
                for item in self.questions
            ],
            "debug_image": self.debug_image,
            "warnings": self.warnings,
        }


def scan_disc_image(image_path: Path, debug_dir: Path | None = None) -> ScanResult:
    cv2 = _load_cv2()
    debug_dir = Path(debug_dir) if debug_dir else None
    warnings: list[str] = []

    image = _read_image_with_exif(image_path)
    template_path = _find_template_path()
    reference = _get_template_reference(str(template_path), _template_reference_signature(template_path))
    page, align_info = _align_to_template(cv2, image, reference.image, warnings)
    template_dark = _dark_mask(cv2, reference.image)
    page_dark = _dark_mask(cv2, page)
    answer_boxes = _refine_answer_boxes_for_page(cv2, page_dark, reference.answer_boxes)

    answers = blank_answer_payload()
    questions: list[QuestionScan] = []
    overlay = page.copy()

    for question, cells in answer_boxes.items():
        scores: list[BoxScore] = []
        for kind in ("P", "K"):
            for option in range(1, 5):
                x, y, w, h = cells[kind][option - 1]
                score = _template_difference_score(cv2, page_dark, template_dark, x, y, w, h)
                scores.append(BoxScore(question, kind, option, score, x, y, w, h))

        p_scores = [s for s in scores if s.kind == "P"]
        k_scores = [s for s in scores if s.kind == "K"]
        p_option, p_confidence = _select_option_from_column(cv2, page_dark, template_dark, p_scores)
        k_option, k_confidence = _select_option_from_column(cv2, page_dark, template_dark, k_scores)

        answers[question]["P"] = p_option
        answers[question]["K"] = k_option
        status = "ok" if p_option and k_option and p_confidence >= 0.18 and k_confidence >= 0.18 else "review"
        if status == "review":
            warnings.append(f"Soal {question} perlu dicek manual.")

        questions.append(
            QuestionScan(
                question=question,
                p_option=p_option,
                k_option=k_option,
                p_confidence=round(p_confidence, 3),
                k_confidence=round(k_confidence, 3),
                status=status,
                scores=scores,
            )
        )

        _draw_scores(cv2, overlay, scores, p_option, k_option, status)

    debug_image_path = None
    if debug_dir:
        debug_dir.mkdir(parents=True, exist_ok=True)
        debug_image_path = debug_dir / f"{image_path.stem}_debug.jpg"
        normalized_path = debug_dir / f"{image_path.stem}_normalized.jpg"
        cv2.imwrite(str(normalized_path), page)
        cv2.imwrite(str(debug_image_path), overlay)
        _write_scan_json(debug_dir / f"{image_path.stem}_scan.json", questions, answers, warnings, align_info)

    return ScanResult(
        answers=answers,
        questions=questions,
        debug_image=str(debug_image_path) if debug_image_path else None,
        warnings=warnings,
    )


def _load_cv2():
    try:
        import cv2
    except ModuleNotFoundError as exc:
        raise RuntimeError(
            "OpenCV belum terinstall. Jalankan: python -m pip install -r app/requirements.txt"
        ) from exc
    return cv2


@dataclass
class TemplateReference:
    image: np.ndarray
    answer_boxes: dict[int, dict[str, list[tuple[int, int, int, int]]]]
    anchors: list[tuple[float, float]]


@lru_cache(maxsize=4)
def _get_template_reference(template_path: str, signature: tuple[int, int, int, int]) -> TemplateReference:
    cv2 = _load_cv2()
    image = _read_image_with_exif(Path(template_path))
    boxes = _load_manual_answer_boxes(image.shape)
    if boxes is None:
        boxes = _calibrate_answer_boxes(cv2, image)
    anchors = _detect_anchor_points(cv2, image)
    return TemplateReference(image=image, answer_boxes=boxes, anchors=anchors)


def _template_reference_signature(template_path: Path) -> tuple[int, int, int, int]:
    config_path = _resource_root() / "app" / "config" / "answer_boxes.json"
    template_stat = template_path.stat()
    if config_path.exists():
        config_stat = config_path.stat()
        return (
            int(template_stat.st_mtime_ns),
            int(template_stat.st_size),
            int(config_stat.st_mtime_ns),
            int(config_stat.st_size),
        )
    return int(template_stat.st_mtime_ns), int(template_stat.st_size), 0, 0


def _find_template_path() -> Path:
    root = _resource_root()
    for name in ("template.JPEG", "template.jpg", "template.jpeg", "template.png"):
        path = root / name
        if path.exists():
            return path
    raise RuntimeError("Template kosong tidak ditemukan. Simpan sebagai template.JPEG di root project.")


def _load_manual_answer_boxes(shape: tuple[int, ...]) -> dict[int, dict[str, list[tuple[int, int, int, int]]]] | None:
    config_path = _resource_root() / "app" / "config" / "answer_boxes.json"
    if not config_path.exists():
        return None
    payload = json.loads(config_path.read_text(encoding="utf-8"))
    canvas = payload.get("canvas", {})
    expected_width = int(canvas.get("width", 0))
    expected_height = int(canvas.get("height", 0))
    actual_height, actual_width = shape[:2]
    if expected_width != actual_width or expected_height != actual_height:
        raise RuntimeError(
            "Ukuran template.JPEG berbeda dari app/config/answer_boxes.json. "
            "Perbarui koordinat manual sebelum scan."
        )

    answers: dict[int, dict[str, list[tuple[int, int, int, int]]]] = {}
    for question_key, kinds in payload["answers"].items():
        question = int(question_key)
        answers[question] = {
            "P": [tuple(map(int, box)) for box in kinds["P"]],
            "K": [tuple(map(int, box)) for box in kinds["K"]],
        }
    return answers


def _resource_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    return Path(__file__).resolve().parents[2]


def _read_image_with_exif(image_path: Path) -> np.ndarray:
    image = Image.open(image_path)
    image = ImageOps.exif_transpose(image).convert("RGB")
    return np.array(image)[:, :, ::-1].copy()


def _align_to_template(cv2, image: np.ndarray, template: np.ndarray, warnings: list[str]) -> tuple[np.ndarray, dict]:
    template_anchors = _detect_anchor_points(cv2, template)
    image_anchors = _detect_anchor_points(cv2, image)
    if len(template_anchors) == 4 and len(image_anchors) == 4:
        src = np.float32(image_anchors)
        dst = np.float32(template_anchors)
        homography = cv2.getPerspectiveTransform(src, dst)
        warped = cv2.warpPerspective(image, homography, (template.shape[1], template.shape[0]))
        return warped, {
            "method": "anchors",
            "matches": 4,
            "inliers": 4,
            "image_anchors": [[round(x, 2), round(y, 2)] for x, y in image_anchors],
            "template_anchors": [[round(x, 2), round(y, 2)] for x, y in template_anchors],
        }

    if len(template_anchors) == 4 or len(image_anchors) == 4:
        warnings.append(
            f"Anchor tidak lengkap: template={len(template_anchors)}, foto={len(image_anchors)}. "
            "Scanner memakai feature matching."
        )

    max_side = 1600
    image_small, image_scale = _resize_for_match(cv2, image, max_side)
    template_small, template_scale = _resize_for_match(cv2, template, max_side)
    image_gray = cv2.cvtColor(image_small, cv2.COLOR_BGR2GRAY)
    template_gray = cv2.cvtColor(template_small, cv2.COLOR_BGR2GRAY)

    try:
        detector = cv2.SIFT_create(nfeatures=5000)
        norm = cv2.NORM_L2
    except Exception:
        detector = cv2.ORB_create(7000)
        norm = cv2.NORM_HAMMING

    image_kp, image_des = detector.detectAndCompute(image_gray, None)
    template_kp, template_des = detector.detectAndCompute(template_gray, None)
    if image_des is None or template_des is None:
        warnings.append("Feature matching gagal; foto tidak bisa disejajarkan dengan template.")
        return cv2.resize(image, (template.shape[1], template.shape[0])), {"method": "features", "inliers": 0, "matches": 0}

    matcher = cv2.BFMatcher(norm)
    matches = matcher.knnMatch(image_des, template_des, k=2)
    good = []
    for pair in matches:
        if len(pair) != 2:
            continue
        first, second = pair
        if first.distance < 0.75 * second.distance:
            good.append(first)

    if len(good) < 20:
        warnings.append("Feature matching terlalu sedikit; hasil scan perlu dicek manual.")
        return cv2.resize(image, (template.shape[1], template.shape[0])), {
            "method": "features",
            "inliers": 0,
            "matches": len(good),
        }

    src = np.float32([image_kp[item.queryIdx].pt for item in good]).reshape(-1, 1, 2)
    dst = np.float32([template_kp[item.trainIdx].pt for item in good]).reshape(-1, 1, 2)
    homography, mask = cv2.findHomography(src, dst, cv2.RANSAC, 5.0)
    inliers = int(mask.sum()) if mask is not None else 0
    if homography is None or inliers < 20:
        warnings.append("Homography ke template gagal; hasil scan perlu dicek manual.")
        return cv2.resize(image, (template.shape[1], template.shape[0])), {
            "method": "features",
            "inliers": inliers,
            "matches": len(good),
        }

    src_scale = np.array([[image_scale, 0, 0], [0, image_scale, 0], [0, 0, 1]], dtype=float)
    dst_scale_inv = np.array([[1 / template_scale, 0, 0], [0, 1 / template_scale, 0], [0, 0, 1]], dtype=float)
    full_homography = dst_scale_inv @ homography @ src_scale
    warped = cv2.warpPerspective(image, full_homography, (template.shape[1], template.shape[0]))
    return warped, {"method": "features", "inliers": inliers, "matches": len(good)}


def _resize_for_match(cv2, image: np.ndarray, max_side: int) -> tuple[np.ndarray, float]:
    height, width = image.shape[:2]
    scale = max_side / max(height, width)
    return cv2.resize(image, (int(width * scale), int(height * scale))), scale


def _detect_anchor_points(cv2, image: np.ndarray) -> list[tuple[float, float]]:
    """Detect four large solid black circular anchor points.

    Anchors are expected to be visually distinct: black filled circles around
    the answer grid, larger than normal text and table strokes. If fewer or
    more noisy candidates are found, this function returns the best four only
    when their geometry looks like a page/grid rectangle.
    """

    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    height, width = gray.shape[:2]
    _, mask = cv2.threshold(gray, 70, 255, cv2.THRESH_BINARY_INV)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)), iterations=1)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)), iterations=1)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    min_area = max(120.0, width * height * 0.00008)
    max_area = width * height * 0.01
    candidates = []
    for contour in contours:
        area = cv2.contourArea(contour)
        if not (min_area <= area <= max_area):
            continue
        perimeter = cv2.arcLength(contour, True)
        if perimeter <= 0:
            continue
        circularity = 4.0 * np.pi * area / (perimeter * perimeter)
        x, y, w, h = cv2.boundingRect(contour)
        aspect = w / max(h, 1)
        fill_ratio = area / max(w * h, 1)
        if circularity < 0.55 or not (0.65 <= aspect <= 1.55) or fill_ratio < 0.45:
            continue
        center = (x + w / 2.0, y + h / 2.0)
        candidates.append({"center": center, "area": area, "box": (x, y, w, h), "circularity": circularity})

    if len(candidates) < 4:
        return []

    selected = _select_anchor_quad(candidates, width, height)
    if selected is None:
        return []
    return _order_anchor_points([item["center"] for item in selected])


def _select_anchor_quad(candidates: list[dict], width: int, height: int) -> list[dict] | None:
    candidates = sorted(candidates, key=lambda item: item["area"], reverse=True)[:12]
    best_quad = None
    best_score = -1.0
    for i in range(len(candidates)):
        for j in range(i + 1, len(candidates)):
            for k in range(j + 1, len(candidates)):
                for l in range(k + 1, len(candidates)):
                    quad = [candidates[i], candidates[j], candidates[k], candidates[l]]
                    points = _order_anchor_points([item["center"] for item in quad])
                    xs = [point[0] for point in points]
                    ys = [point[1] for point in points]
                    bbox_w = max(xs) - min(xs)
                    bbox_h = max(ys) - min(ys)
                    if bbox_w < width * 0.35 or bbox_h < height * 0.25:
                        continue
                    polygon_area = _polygon_area(points)
                    if polygon_area < width * height * 0.08:
                        continue
                    side_balance = min(bbox_w / max(bbox_h, 1), bbox_h / max(bbox_w, 1))
                    area_score = sum(item["area"] for item in quad)
                    score = polygon_area + area_score * 20 + side_balance * 10000
                    if score > best_score:
                        best_score = score
                        best_quad = quad
    return best_quad


def _polygon_area(points: list[tuple[float, float]]) -> float:
    area = 0.0
    for index, (x1, y1) in enumerate(points):
        x2, y2 = points[(index + 1) % len(points)]
        area += (x1 * y2) - (x2 * y1)
    return abs(area) / 2.0


def _order_anchor_points(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    pts = np.array(points, dtype="float32")
    sums = pts.sum(axis=1)
    diffs = np.diff(pts, axis=1).reshape(-1)
    ordered = [
        tuple(pts[np.argmin(sums)]),
        tuple(pts[np.argmin(diffs)]),
        tuple(pts[np.argmax(sums)]),
        tuple(pts[np.argmax(diffs)]),
    ]
    return [(float(x), float(y)) for x, y in ordered]


def _order_points(points: np.ndarray) -> np.ndarray:
    rect = np.zeros((4, 2), dtype="float32")
    sums = points.sum(axis=1)
    diffs = np.diff(points, axis=1)
    rect[0] = points[np.argmin(sums)]
    rect[2] = points[np.argmax(sums)]
    rect[1] = points[np.argmin(diffs)]
    rect[3] = points[np.argmax(diffs)]
    return rect


def _dark_mask(cv2, image: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    return cv2.adaptiveThreshold(
        gray,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV,
        31,
        12,
    )


def _template_difference_score(cv2, page_dark: np.ndarray, template_dark: np.ndarray, x: int, y: int, w: int, h: int) -> float:
    margin_x = max(2, int(w * 0.18))
    margin_y = max(2, int(h * 0.18))
    page_roi = page_dark[y + margin_y : y + h - margin_y, x + margin_x : x + w - margin_x]
    template_roi = template_dark[y + margin_y : y + h - margin_y, x + margin_x : x + w - margin_x]
    if page_roi.size == 0:
        return 0.0
    template_roi = cv2.dilate(template_roi, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)), iterations=1)
    extra = cv2.bitwise_and(page_roi, cv2.bitwise_not(template_roi))
    density = float(np.count_nonzero(extra)) / float(extra.size)
    return density


def _refine_answer_boxes_for_page(
    cv2,
    page_dark: np.ndarray,
    answer_boxes: dict[int, dict[str, list[tuple[int, int, int, int]]]],
) -> dict[int, dict[str, list[tuple[int, int, int, int]]]]:
    """Snap each answer column to nearby table lines on the aligned photo.

    Global homography makes the sheet roughly match the template, but real
    photos still bend/tilt locally. These printed table lines act like small
    anchors for every question block, so the X detection uses the actual cell
    borders seen in the uploaded image.
    """

    refined: dict[int, dict[str, list[tuple[int, int, int, int]]]] = {}
    vertical_lines, horizontal_lines = _table_line_masks(cv2, page_dark)
    height, width = page_dark.shape[:2]
    for question, kinds in answer_boxes.items():
        p_boxes = kinds["P"]
        k_boxes = kinds["K"]
        expected_xs = [p_boxes[0][0], k_boxes[0][0], k_boxes[0][0] + k_boxes[0][2]]
        expected_ys = [box[1] for box in p_boxes] + [p_boxes[-1][1] + p_boxes[-1][3]]

        union_top = max(0, min(expected_ys) - 12)
        union_bottom = min(height, max(expected_ys) + 12)
        union_left = max(0, min(expected_xs) - 12)
        union_right = min(width, max(expected_xs) + 12)

        snapped_xs = [
            _snap_dark_line(
                vertical_lines,
                expected=line_x,
                search_radius=24,
                fixed_start=union_top,
                fixed_end=union_bottom,
                axis="x",
                minimum_ratio=0.28,
            )
            for line_x in expected_xs
        ]
        snapped_ys = [
            _snap_dark_line(
                horizontal_lines,
                expected=line_y,
                search_radius=24,
                fixed_start=union_left,
                fixed_end=union_right,
                axis="y",
                minimum_ratio=0.26,
            )
            for line_y in expected_ys
        ]

        if not _valid_snapped_lines(snapped_xs, minimum_gap=24) or not _valid_snapped_lines(snapped_ys, minimum_gap=18):
            refined[question] = kinds
            continue

        cells = {"P": [], "K": []}
        for option in range(4):
            y0 = snapped_ys[option]
            y1 = snapped_ys[option + 1]
            cells["P"].append(_bounded_box(snapped_xs[0], y0, snapped_xs[1], y1, width, height))
            cells["K"].append(_bounded_box(snapped_xs[1], y0, snapped_xs[2], y1, width, height))
        refined[question] = cells
    return refined


def _table_line_masks(cv2, page_dark: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    horizontal_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (45, 1))
    vertical_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, 45))
    horizontal = cv2.morphologyEx(page_dark, cv2.MORPH_OPEN, horizontal_kernel, iterations=1)
    vertical = cv2.morphologyEx(page_dark, cv2.MORPH_OPEN, vertical_kernel, iterations=1)
    horizontal = cv2.dilate(horizontal, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 1)), iterations=1)
    vertical = cv2.dilate(vertical, cv2.getStructuringElement(cv2.MORPH_RECT, (1, 3)), iterations=1)
    return vertical, horizontal


def _snap_dark_line(
    mask: np.ndarray,
    expected: int,
    search_radius: int,
    fixed_start: int,
    fixed_end: int,
    axis: str,
    minimum_ratio: float,
) -> int:
    height, width = mask.shape[:2]
    if axis == "x":
        low = max(0, expected - search_radius)
        high = min(width, expected + search_radius + 1)
        fixed_start = max(0, fixed_start)
        fixed_end = min(height, fixed_end)
        roi = mask[fixed_start:fixed_end, low:high]
        span = max(1, fixed_end - fixed_start)
        projection = np.count_nonzero(roi, axis=0)
    else:
        low = max(0, expected - search_radius)
        high = min(height, expected + search_radius + 1)
        fixed_start = max(0, fixed_start)
        fixed_end = min(width, fixed_end)
        roi = mask[low:high, fixed_start:fixed_end]
        span = max(1, fixed_end - fixed_start)
        projection = np.count_nonzero(roi, axis=1)

    if projection.size == 0:
        return int(expected)
    smoothed = np.convolve(projection.astype(float), np.ones(5) / 5.0, mode="same")
    best_index = int(np.argmax(smoothed))
    if smoothed[best_index] < span * minimum_ratio:
        return int(expected)
    return int(low + best_index)


def _valid_snapped_lines(lines: list[int], minimum_gap: int) -> bool:
    return all(lines[index + 1] - lines[index] >= minimum_gap for index in range(len(lines) - 1))


def _bounded_box(x0: int, y0: int, x1: int, y1: int, width: int, height: int) -> tuple[int, int, int, int]:
    left = max(0, min(width - 1, int(x0)))
    top = max(0, min(height - 1, int(y0)))
    right = max(left + 4, min(width, int(x1)))
    bottom = max(top + 4, min(height, int(y1)))
    return left, top, right - left, bottom - top


def _select_option(scores: list[BoxScore]) -> tuple[int | None, float]:
    ordered = sorted(scores, key=lambda item: item.score, reverse=True)
    if not ordered:
        return None, 0.0
    best = ordered[0]
    second = ordered[1].score if len(ordered) > 1 else 0.0
    confidence = (best.score - second) / max(best.score, 0.001)
    if best.score < 0.018:
        return None, confidence
    return best.option, confidence


def _select_option_from_column(
    cv2,
    page_dark: np.ndarray,
    template_dark: np.ndarray,
    scores: list[BoxScore],
) -> tuple[int | None, float]:
    """Resolve one P/K column using the largest added-mark component.

    A hand-drawn X often touches the row separator. Per-cell density can then
    bias the result toward the row below. This resolver looks at the whole
    four-row answer column and assigns the largest mark by its upper stroke
    position, which is more stable for X and circled marks.
    """

    fallback_option, fallback_confidence = _select_option(scores)
    if not scores:
        return fallback_option, fallback_confidence

    x0 = min(score.x for score in scores)
    y0 = min(score.y for score in scores)
    x1 = max(score.x + score.w for score in scores)
    y1 = max(score.y + score.h for score in scores)
    page_roi = page_dark[y0:y1, x0:x1]
    template_roi = template_dark[y0:y1, x0:x1]
    if page_roi.size == 0:
        return fallback_option, fallback_confidence

    template_roi = cv2.dilate(template_roi, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)), iterations=1)
    extra = cv2.bitwise_and(page_roi, cv2.bitwise_not(template_roi))
    extra = cv2.morphologyEx(extra, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (2, 2)), iterations=1)
    contours, _ = cv2.findContours(extra, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    components = []
    for contour in contours:
        area = cv2.contourArea(contour)
        bx, by, bw, bh = cv2.boundingRect(contour)
        if area < 12 or bw < 5 or bh < 5:
            continue
        if bw > (x1 - x0) * 0.95 and bh <= 4:
            continue
        components.append((area, bx, by, bw, bh))

    if not components:
        return fallback_option, fallback_confidence

    components.sort(key=lambda item: item[0], reverse=True)
    area, _, by, _, bh = components[0]
    second_area = components[1][0] if len(components) > 1 else 0.0
    if area < 20:
        return fallback_option, fallback_confidence

    anchor_y = y0 + by + (bh * 0.5)
    option = _option_for_y(anchor_y, scores)
    component_confidence = float(area / max(area + second_area, 1.0))
    if fallback_option and fallback_option != option and fallback_confidence >= 0.45:
        return fallback_option, fallback_confidence
    return option, max(fallback_confidence, component_confidence)


def _option_for_y(anchor_y: float, scores: list[BoxScore]) -> int:
    for score in sorted(scores, key=lambda item: item.option):
        if score.y <= anchor_y <= score.y + score.h:
            return score.option
    nearest = min(scores, key=lambda item: abs(anchor_y - (item.y + item.h / 2)))
    return nearest.option


def _draw_scores(cv2, overlay: np.ndarray, scores: list[BoxScore], p_option: int | None, k_option: int | None, status: str) -> None:
    for score in scores:
        selected = (score.kind == "P" and score.option == p_option) or (score.kind == "K" and score.option == k_option)
        color = (0, 160, 0) if selected and status == "ok" else (0, 180, 255) if selected else (180, 180, 180)
        cv2.rectangle(overlay, (score.x, score.y), (score.x + score.w, score.y + score.h), color, 2)
        cv2.putText(
            overlay,
            f"{score.question}{score.kind}{score.option}:{score.score:.2f}",
            (score.x, score.y - 4),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.33,
            color,
            1,
            cv2.LINE_AA,
        )


def _calibrate_answer_boxes(cv2, template: np.ndarray) -> dict[int, dict[str, list[tuple[int, int, int, int]]]]:
    scale = 0.5
    small = cv2.resize(template, (0, 0), fx=scale, fy=scale)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    horizontal_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (45, 1))
    vertical_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, 45))
    horizontal = cv2.morphologyEx(binary, cv2.MORPH_OPEN, horizontal_kernel, iterations=1)
    vertical = cv2.morphologyEx(binary, cv2.MORPH_OPEN, vertical_kernel, iterations=1)
    grid = cv2.add(horizontal, vertical)
    grid = cv2.dilate(grid, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)), iterations=1)
    contours, _ = cv2.findContours(grid, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    raw_boxes = []
    for contour in contours:
        area = cv2.contourArea(contour)
        x, y, w, h = cv2.boundingRect(contour)
        ratio = w / max(h, 1)
        if 1000 < area < 90000 and 1.2 < ratio < 4.5 and w > 100 and h > 30 and y > 300:
            raw_boxes.append((x, y, w, h))

    if len(raw_boxes) < 18:
        raise RuntimeError("Template grid tidak cukup jelas untuk kalibrasi kotak jawaban.")

    columns = _cluster_boxes(raw_boxes, axis=0, count=3)
    rows = _cluster_boxes(raw_boxes, axis=1, count=7)
    column_layout = []
    for cluster in columns:
        column_layout.append(
            (
                int(np.median([box[0] for box in cluster])),
                int(np.median([box[2] for box in cluster])),
            )
        )
    row_layout = []
    for cluster in rows:
        row_layout.append(
            (
                int(np.median([box[1] for box in cluster])),
                int(np.median([box[3] for box in cluster])),
            )
        )

    bottom_candidates = []
    for contour in contours:
        area = cv2.contourArea(contour)
        x, y, w, h = cv2.boundingRect(contour)
        if area > 100000 and y > row_layout[-1][0]:
            bottom_candidates.append((x, y, w, h))
    if bottom_candidates:
        bottom = max(bottom_candidates, key=lambda item: item[2] * item[3])
        row_layout.append((bottom[1], bottom[3]))
    else:
        median_gap = int(np.median([row_layout[i + 1][0] - row_layout[i][0] for i in range(len(row_layout) - 1)]))
        row_layout.append((row_layout[-1][0] + median_gap, row_layout[-1][1]))

    answer_boxes: dict[int, dict[str, list[tuple[int, int, int, int]]]] = {}
    for column_index, start_question in enumerate([1, 9, 17]):
        col_x, col_w = column_layout[column_index]
        for row_index in range(8):
            row_y, row_h = row_layout[row_index]
            question = start_question + row_index
            block = (col_x, row_y, col_w, row_h)
            answer_boxes[question] = _extract_cells_from_block(cv2, vertical, horizontal, block, scale)
    return answer_boxes


def _cluster_boxes(boxes: list[tuple[int, int, int, int]], axis: int, count: int) -> list[list[tuple[int, int, int, int]]]:
    index = 0 if axis == 0 else 1
    ordered = sorted(boxes, key=lambda box: box[index])
    clusters: list[list[tuple[int, int, int, int]]] = []
    for box in ordered:
        center = box[index] + box[2 + axis] / 2
        for cluster in clusters:
            cluster_center = np.median([item[index] + item[2 + axis] / 2 for item in cluster])
            if abs(center - cluster_center) < (120 if axis == 0 else 55):
                cluster.append(box)
                break
        else:
            clusters.append([box])
    clusters = sorted(clusters, key=lambda cluster: np.median([item[index] for item in cluster]))
    if len(clusters) < count:
        raise RuntimeError("Template grid tidak bisa dikelompokkan dengan stabil.")
    if len(clusters) > count:
        clusters = sorted(clusters, key=len, reverse=True)[:count]
        clusters = sorted(clusters, key=lambda cluster: np.median([item[index] for item in cluster]))
    return clusters


def _extract_cells_from_block(
    cv2,
    vertical: np.ndarray,
    horizontal: np.ndarray,
    block: tuple[int, int, int, int],
    scale: float,
) -> dict[str, list[tuple[int, int, int, int]]]:
    x, y, w, h = block
    v_lines = _line_centers(vertical[y : y + h, x : x + w], axis=0, threshold=h * 0.35)
    h_lines = _line_centers(horizontal[y : y + h, x : x + w], axis=1, threshold=w * 0.35)
    if len(v_lines) < 5:
        v_lines = [0, int(w * 0.145), int(w * 0.255), int(w * 0.36), w]
    if len(h_lines) < 5:
        h_lines = [0, int(h * 0.25), int(h * 0.50), int(h * 0.75), h]

    v_lines = sorted(v_lines)[:5]
    h_lines = sorted(h_lines)[:5]
    cells = {"P": [], "K": []}
    for option in range(4):
        y0 = y + h_lines[option]
        y1 = y + h_lines[option + 1]
        for kind, left_index, right_index in (("P", 1, 2), ("K", 2, 3)):
            x0 = x + v_lines[left_index]
            x1 = x + v_lines[right_index]
            full_box = (
                int(x0 / scale),
                int(y0 / scale),
                int(max(4, (x1 - x0) / scale)),
                int(max(4, (y1 - y0) / scale)),
            )
            cells[kind].append(full_box)
    return cells


def _line_centers(mask: np.ndarray, axis: int, threshold: float) -> list[int]:
    projection = mask.sum(axis=axis) / 255
    indices = np.where(projection > threshold)[0]
    if indices.size == 0:
        return []
    clusters = []
    start = prev = int(indices[0])
    for value in indices[1:]:
        value = int(value)
        if value > prev + 2:
            clusters.append((start, prev))
            start = value
        prev = value
    clusters.append((start, prev))
    return [int((start + end) / 2) for start, end in clusters]


def _write_scan_json(
    path: Path,
    questions: list[QuestionScan],
    answers: dict[int, dict[str, int | None]],
    warnings: list[str],
    align_info: dict,
) -> None:
    payload = {
        "answers": {str(k): v for k, v in answers.items()},
        "alignment": align_info,
        "questions": [
            {
                "question": question.question,
                "p_option": question.p_option,
                "k_option": question.k_option,
                "p_confidence": question.p_confidence,
                "k_confidence": question.k_confidence,
                "status": question.status,
            }
            for question in questions
        ],
        "warnings": warnings,
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
