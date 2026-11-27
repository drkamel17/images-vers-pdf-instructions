"""Test fonctionnel de l'interface : analyse, réordonnancement manuel, génération."""

from __future__ import annotations

import hashlib
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pymupdf  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.ui.main_window import MainWindow  # noqa: E402


def wait_for(app: QApplication, worker, timeout: float = 600.0) -> None:
    started = time.time()
    while worker is not None and worker.isRunning():
        app.processEvents()
        time.sleep(0.02)
        if time.time() - started > timeout:
            raise TimeoutError("Traitement trop long")
    app.processEvents()


def main() -> int:
    app = QApplication([])
    window = MainWindow()
    window.show()
    window.path_edit.setText(str(Path("Instruction").resolve()))

    window._start_analysis()
    wait_for(app, window.analyze_worker)

    print("sous-dossiers dans l'arbre :", window.tree.topLevelItemCount())
    print("images dans la liste :", window.list_widget.count())
    print("résumé :", window.summary_label.text())
    if window.tree.topLevelItemCount() != 14 or window.list_widget.count() == 0:
        print("ECHEC : arbre ou liste vide")
        return 1

    result = window.results[0]
    original_first = result.images[0].path
    print("première page détectée :", original_first.name, "|", result.images[0].reason)

    # Réordonnancement manuel : on descend la première page de deux rangs.
    window.list_widget.setCurrentRow(0)
    window._move_selected(1)
    window._move_selected(1)
    window._sync_current_order()
    new_first = result.images[0].path
    print("après déplacement manuel, première page :", new_first.name)
    if new_first == original_first:
        print("ECHEC : le réordonnancement n'a pas été pris en compte")
        return 1

    window._reset_order()
    print("après « rétablir l'ordre détecté » :", result.images[0].path.name)
    if result.images[0].path != original_first:
        print("ECHEC : le rétablissement de l'ordre détecté est inopérant")
        return 1

    window.list_widget.setCurrentRow(0)
    window._move_selected(1)
    window._move_selected(1)
    window._sync_current_order()
    new_first = result.images[0].path

    window.chk_overwrite.setChecked(True)
    window._start_generation()
    wait_for(app, window.generate_worker)

    print("statut :", window.status_label.text())

    with pymupdf.open(result.pdf_path) as document:
        images = document[0].get_images(full=True)
        embedded = hashlib.sha1(document.xref_stream_raw(images[0][0])).hexdigest()
    expected = hashlib.sha1(new_first.read_bytes()).hexdigest()
    order_ok = embedded == expected
    print("page 1 du PDF = image déplacée :", order_ok)

    generated = sum(1 for r in window.results if r.status == "généré")
    report_ok = bool(window.last_report and Path(window.last_report).exists())
    print("PDF générés :", generated, "/", len(window.results))
    print("rapport présent :", report_ok)

    ok = order_ok and generated == len(window.results) and report_ok
    window.close()
    print("OK" if ok else "ECHEC")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
