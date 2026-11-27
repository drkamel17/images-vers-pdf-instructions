"""Outil de diagnostic : analyse un dossier et affiche l'ordre détecté."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.pipeline import Pipeline


def main() -> int:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else "Instruction")
    pipeline = Pipeline(root=root, ocr_preference=sys.argv[2] if len(sys.argv) > 2 else "auto")
    print("Moteur OCR :", pipeline.engine_label)

    def progress(percent: int, message: str) -> None:
        print(f"[{percent:3d}%] {message}", flush=True)

    results = pipeline.analyze(on_progress=progress)
    for result in results:
        print("\n" + "=" * 100)
        print(f"{result.name}  |  {result.image_count} image(s)  |  fiabilité : {result.confidence}")
        if result.errors:
            print("  erreurs :", result.errors)
        if result.notes:
            print("  notes   :", result.notes)
        for item in result.images:
            signals = item.signals
            num = f"p{signals.page_number}" + (f"/{signals.page_total}" if signals.page_total else "") if signals.page_number else "  -"
            cover = "GARDE" if signals.is_cover else ("SIGN" if signals.is_signature else "     ")
            annex = f"A{signals.annex_no}" + ("+" if signals.annex_suite else " ") if signals.annex_no else "   "
            fiche = f"F{signals.fiche_no}" if signals.fiche_no else "  "
            section = f"s{signals.section_first:.2f}" if signals.section_first is not None else "     "
            print(
                f"  {item.order:2d}. [{num:>5}] {cover} {annex} {fiche} {section} letters={signals.letters:4d} "
                f"oe={int(signals.open_end)} os={int(signals.open_start)} "
                f"| {item.name[:34]:<34} | {item.reason[:52]}"
                + (f"  ⚠ {item.warning}" if item.warning else "")
            )
            print(f"       texte: {signals.preview[:110]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
