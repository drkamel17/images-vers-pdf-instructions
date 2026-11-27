"""Vérification de démarrage de l'interface (hors écran)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication  # noqa: E402

from app.ui.main_window import MainWindow  # noqa: E402


def main() -> int:
    app = QApplication([])
    window = MainWindow()
    window.show()
    app.processEvents()
    print("Fenêtre :", window.windowTitle(), "| taille :", window.size().width(), "x", window.size().height())
    print("Dossier prérempli :", window.path_edit.text())
    print("Bouton analyse actif :", window.btn_analyze.isEnabled())
    window.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
