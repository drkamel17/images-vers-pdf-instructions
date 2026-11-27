"""Diagnostic : affiche les dernières lignes OCR de chaque image (pieds de page)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.analysis import detect_page_number, normalize_line
from app.core.images import list_folder_files, list_instruction_folders
from app.core.ocr import OcrService
from app.core.pipeline import DEFAULT_CACHE_DIR


def main() -> int:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else "Instruction")
    only = sys.argv[2] if len(sys.argv) > 2 else ""
    service = OcrService(Path(DEFAULT_CACHE_DIR) / "ocr")

    for folder in list_instruction_folders(root):
        if only and only not in folder.name:
            continue
        images, _ = list_folder_files(folder)
        print("=" * 90)
        print(folder.name)
        for path in images:
            result = service.recognize(path)
            number, zone, confidence = detect_page_number(result)
            height = max(result.height, 1)
            tail = [
                f"{normalize_line(line.text)[:40]!r}@y{line.y_center / height:.2f}/x{line.x_center / max(result.width, 1):.2f}"
                for line in result.lines[-3:]
            ]
            head = [normalize_line(line.text)[:34] for line in result.lines[:2]]
            print(f"  {path.name[:38]:<38} detected={number!s:<5} | HEAD {head} | TAIL {tail}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
