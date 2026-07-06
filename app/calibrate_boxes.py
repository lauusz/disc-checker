from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps


APP_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = APP_DIR.parent
CONFIG_PATH = APP_DIR / "config" / "answer_boxes.json"
TEMPLATE_PATH = PROJECT_ROOT / "template.JPEG"
OUTPUT_DIR = APP_DIR / "outputs" / "calibration"


def main() -> None:
    parser = argparse.ArgumentParser(description="Manual calibration helper untuk kotak jawaban DISC.")
    sub = parser.add_subparsers(dest="command", required=True)

    render = sub.add_parser("render", help="Render overlay semua kotak jawaban dari answer_boxes.json.")
    render.add_argument("--out", default=str(OUTPUT_DIR), help="Folder output overlay/crop.")

    crop = sub.add_parser("crop", help="Render crop detail untuk satu nomor soal.")
    crop.add_argument("question", type=int)
    crop.add_argument("--out", default=str(OUTPUT_DIR), help="Folder output crop.")

    nudge = sub.add_parser("nudge", help="Geser/ubah satu kotak atau satu soal.")
    nudge.add_argument("question", type=int)
    nudge.add_argument("kind", choices=["P", "K", "all"])
    nudge.add_argument("option", help="1..4 atau all")
    nudge.add_argument("--dx", type=int, default=0)
    nudge.add_argument("--dy", type=int, default=0)
    nudge.add_argument("--dw", type=int, default=0)
    nudge.add_argument("--dh", type=int, default=0)

    set_box = sub.add_parser("set", help="Set koordinat satu kotak secara eksplisit.")
    set_box.add_argument("question", type=int)
    set_box.add_argument("kind", choices=["P", "K"])
    set_box.add_argument("option", type=int)
    set_box.add_argument("x", type=int)
    set_box.add_argument("y", type=int)
    set_box.add_argument("w", type=int)
    set_box.add_argument("h", type=int)

    args = parser.parse_args()
    if args.command == "render":
        render_overlay(Path(args.out))
    elif args.command == "crop":
        render_question_crop(args.question, Path(args.out))
    elif args.command == "nudge":
        nudge_boxes(args.question, args.kind, args.option, args.dx, args.dy, args.dw, args.dh)
        render_question_crop(args.question, OUTPUT_DIR)
    elif args.command == "set":
        set_one_box(args.question, args.kind, args.option, args.x, args.y, args.w, args.h)
        render_question_crop(args.question, OUTPUT_DIR)


def load_config() -> dict:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def save_config(payload: dict) -> None:
    CONFIG_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def load_template() -> Image.Image:
    return ImageOps.exif_transpose(Image.open(TEMPLATE_PATH)).convert("RGB")


def render_overlay(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = load_config()
    image = load_template()
    draw = ImageDraw.Draw(image)
    font = _font(24)

    for question, kinds in payload["answers"].items():
        for kind, boxes in kinds.items():
            for index, box in enumerate(boxes, start=1):
                x, y, w, h = box
                color = "#00A651" if kind == "P" else "#F7941D"
                draw.rectangle((x, y, x + w, y + h), outline=color, width=5)
                draw.text((x, max(0, y - 28)), f"{question}{kind}{index}", fill=color, font=font)

    path = out_dir / "answer_boxes_overlay.jpg"
    image.save(path, quality=92)
    print(path)


def render_question_crop(question: int, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = load_config()
    image = load_template()
    qkey = str(question)
    if qkey not in payload["answers"]:
        raise SystemExit(f"Soal {question} tidak ada di config.")

    boxes = [box for kind in ("P", "K") for box in payload["answers"][qkey][kind]]
    left = max(0, min(box[0] for box in boxes) - 90)
    top = max(0, min(box[1] for box in boxes) - 70)
    right = min(image.width, max(box[0] + box[2] for box in boxes) + 260)
    bottom = min(image.height, max(box[1] + box[3] for box in boxes) + 90)

    draw = ImageDraw.Draw(image)
    font = _font(22)
    for kind, color in (("P", "#00A651"), ("K", "#F7941D")):
        for index, box in enumerate(payload["answers"][qkey][kind], start=1):
            x, y, w, h = box
            draw.rectangle((x, y, x + w, y + h), outline=color, width=5)
            draw.text((x, max(0, y - 25)), f"{question}{kind}{index}", fill=color, font=font)

    crop = image.crop((left, top, right, bottom))
    crop = crop.resize((crop.width * 2, crop.height * 2))
    path = out_dir / f"question_{question:02d}_boxes.jpg"
    crop.save(path, quality=94)
    print(path)


def nudge_boxes(question: int, kind: str, option: str, dx: int, dy: int, dw: int, dh: int) -> None:
    payload = load_config()
    qkey = str(question)
    kinds = ["P", "K"] if kind == "all" else [kind]
    options = [1, 2, 3, 4] if option == "all" else [int(option)]

    for current_kind in kinds:
        for current_option in options:
            idx = current_option - 1
            box = payload["answers"][qkey][current_kind][idx]
            box[0] += dx
            box[1] += dy
            box[2] += dw
            box[3] += dh

    save_config(payload)
    print(f"Updated question {question}, kind={kind}, option={option}.")


def set_one_box(question: int, kind: str, option: int, x: int, y: int, w: int, h: int) -> None:
    payload = load_config()
    payload["answers"][str(question)][kind][option - 1] = [x, y, w, h]
    save_config(payload)
    print(f"Set question {question} {kind}{option} = {[x, y, w, h]}")


def _font(size: int):
    try:
        return ImageFont.truetype("arial.ttf", size=size)
    except OSError:
        return ImageFont.load_default()


if __name__ == "__main__":
    main()
