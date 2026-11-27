"""Test de bout en bout : analyse, génération des PDF, rapport, vérifications."""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.pipeline import Pipeline  # noqa: E402


def main() -> int:
    root = Path("Instruction")
    pipeline = Pipeline(root=root, overwrite=True)
    print("OCR :", pipeline.engine_label)

    results = pipeline.analyze(on_progress=lambda p, m: None)
    print(f"{len(results)} sous-dossiers, {sum(r.image_count for r in results)} images")

    pipeline.generate_all(results, on_progress=lambda p, m: None)
    report = pipeline.build_report(results)
    print("Rapport :", report, report.stat().st_size, "octets")

    import pymupdf

    failures = []
    for result in results:
        if not result.pdf_path.exists():
            failures.append(f"{result.name}: PDF absent")
            continue
        with pymupdf.open(result.pdf_path) as document:
            pages = document.page_count
            first = document[0].rect
        if pages != result.image_count:
            failures.append(f"{result.name}: {pages} pages pour {result.image_count} images")
        print(
            f"  {result.pdf_path.name[:60]:<60} {pages:3d} pages  "
            f"{result.pdf_path.stat().st_size / 1024:8.0f} Ko  "
            f"page1={first.width:.0f}x{first.height:.0f}  [{result.status}]"
        )
        if result.errors:
            print("     erreurs :", result.errors)

    if failures:
        print("ECHECS :")
        for failure in failures:
            print("  -", failure)
        return 1
    print("OK : tous les PDF contiennent une page par image.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
