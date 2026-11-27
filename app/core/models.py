"""Modèles de données partagés entre le moteur et l'interface."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class PageItem:
    """Une image appartenant à une instruction, avec son analyse."""

    path: Path
    signals: Any = None
    reason: str = ""
    warning: str = ""
    order: int = 0

    @property
    def name(self) -> str:
        return self.path.name


@dataclass
class FolderResult:
    """Résultat du traitement d'un sous-dossier de ``Instruction``."""

    folder: Path
    pdf_path: Path
    images: list[PageItem] = field(default_factory=list)
    detected_paths: list[Path] = field(default_factory=list)
    skipped_files: list[str] = field(default_factory=list)
    duplicate_files: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    confidence: str = "faible"
    ambiguous: list[str] = field(default_factory=list)
    status: str = "en attente"  # en attente | généré | ignoré | erreur
    page_count: int = 0
    pdf_size: int = 0

    @property
    def name(self) -> str:
        return self.folder.name

    @property
    def image_count(self) -> int:
        return len(self.images)

    def ordered_paths(self) -> list[Path]:
        return [item.path for item in sorted(self.images, key=lambda i: i.order)]

    def reorder(self, paths: list[Path]) -> None:
        """Applique un ordre manuel (liste de chemins)."""
        by_path = {item.path: item for item in self.images}
        ordered = [by_path[p] for p in paths if p in by_path]
        ordered += [item for item in self.images if item.path not in set(paths)]
        self.images = ordered
        for index, item in enumerate(ordered, start=1):
            item.order = index

    @property
    def confidence_label(self) -> str:
        return {
            "élevée": "ordre fiable",
            "moyenne": "à vérifier",
            "faible": "ordre incertain",
        }.get(self.confidence, self.confidence)
