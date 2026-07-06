from __future__ import annotations

import argparse
import csv
from pathlib import Path

from scanner.image_scanner import scan_disc_image


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".heic"}


def main() -> None:
    parser = argparse.ArgumentParser(description="Scan semua gambar DISC di sebuah folder.")
    parser.add_argument("folder", nargs="?", default="example", help="Folder gambar test.")
    parser.add_argument("--out", default="app/outputs/testing", help="Folder output testing.")
    args = parser.parse_args()

    image_dir = Path(args.folder)
    output_dir = Path(args.out)
    output_dir.mkdir(parents=True, exist_ok=True)

    images = sorted(path for path in image_dir.iterdir() if path.suffix.lower() in IMAGE_EXTENSIONS)
    if not images:
        print(f"Tidak ada file gambar di {image_dir}.")
        return

    rows = []
    for image_path in images:
        print(f"Scanning {image_path.name}...")
        result = scan_disc_image(image_path, debug_dir=output_dir / image_path.stem)
        review_count = sum(1 for question in result.questions if question.status != "ok")
        answered_count = sum(
            1
            for question, answer in result.answers.items()
            if answer.get("P") is not None and answer.get("K") is not None
        )
        rows.append(
            {
                "file": image_path.name,
                "answered": answered_count,
                "needs_review": review_count,
                "warnings": " | ".join(result.warnings),
                "debug_image": result.debug_image or "",
            }
        )

    summary_path = output_dir / "summary.csv"
    with summary_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["file", "answered", "needs_review", "warnings", "debug_image"])
        writer.writeheader()
        writer.writerows(rows)

    print(f"Done. Summary: {summary_path}")


if __name__ == "__main__":
    main()
