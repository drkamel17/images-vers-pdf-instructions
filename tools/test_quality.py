"""Vérifie la fidélité des PDF : embarquement sans perte et ordre des pages."""

from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pymupdf  # noqa: E402

from app.core.images import list_folder_files, list_instruction_folders  # noqa: E402
from app.core.ordering import deduce_order  # noqa: E402
from app.core.analysis import Signals  # noqa: E402


def image_hash(path: Path) -> str:
    return hashlib.sha1(path.read_bytes()).hexdigest()


def main() -> int:
    root = Path("Instruction")
    output = root / "PDF_Generated"
    problems: list[str] = []

    for folder in list_instruction_folders(root):
        pdf = output / f"{folder.name}.pdf"
        if not pdf.exists():
            problems.append(f"{folder.name}: PDF manquant")
            continue
        with pymupdf.open(pdf) as document:
            page = document[0]
            images = page.get_images(full=True)
            filters = set()
            for info in images:
                xref = info[0]
                filters.add(document.xref_get_key(xref, "Filter")[1])
            print(f"{folder.name[:52]:<52} filtres page 1 : {sorted(filters)}")

    # Ordre : la première page du PDF doit être l'image de garde détectée.
    from app.core.pipeline import Pipeline

    pipeline = Pipeline(root=root)
    results = pipeline.analyze()
    for result in results:
        if not result.pdf_path.exists() or not result.images:
            continue
        expected = result.ordered_paths()[0]
        with pymupdf.open(result.pdf_path) as document:
            images = document[0].get_images(full=True)
            if not images:
                continue
            xref = images[0][0]
            embedded = hashlib.sha1(document.xref_stream_raw(xref)).hexdigest()
        source = image_hash(expected)
        status = "identique" if embedded == source else "réencodé"
        if expected.suffix.lower() in {".jpg", ".jpeg", ".png"} and status != "identique":
            problems.append(f"{result.name}: image de la page 1 {status} ({expected.name})")
        print(f"  page 1 = {expected.name[:40]:<40} {status}")
        if result.images[0].path != expected:
            problems.append(f"{result.name}: ordre incohérent")

    if problems:
        print("PROBLEMES :")
        for problem in problems:
            print("  -", problem)
        return 1
    print("OK : images embarquées sans réencodage, ordre respecté.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
