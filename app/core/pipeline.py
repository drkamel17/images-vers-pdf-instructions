"""Orchestration complète : découverte, OCR, ordonnancement, PDF, rapport."""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .analysis import analyze
from .images import (
    PDF_OUTPUT_DIR,
    REPORT_NAME,
    find_duplicates,
    list_folder_files,
    list_instruction_folders,
)
from .models import FolderResult
from .ocr import OcrService
from .ordering import deduce_order
from .pdfgen import build_pdf
from .report import build_report_pdf

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CACHE_DIR = PROJECT_ROOT / "cache"

ProgressFn = Callable[[int, str], None]
StopFn = Callable[[], bool]


@dataclass
class PipelineStats:
    folders: int = 0
    images: int = 0
    generated: int = 0
    skipped: int = 0
    errors: int = 0
    to_check: int = 0


@dataclass
class Pipeline:
    root: Path
    cache_dir: Path = field(default=DEFAULT_CACHE_DIR)
    ocr_preference: str = "auto"
    overwrite: bool = False

    def __post_init__(self) -> None:
        self.root = Path(self.root)
        self.output_dir = self.root / PDF_OUTPUT_DIR
        self.ocr = OcrService(Path(self.cache_dir) / "ocr", self.ocr_preference)

    # ------------------------------------------------------------------ infos
    @property
    def engine_label(self) -> str:
        return self.ocr.label

    def folders(self) -> list[Path]:
        return list_instruction_folders(self.root)

    def folders_and_images(self, folder: Path):
        """(images, autres fichiers) d'un sous-dossier."""
        return list_folder_files(Path(folder))

    def count_images(self) -> int:
        total = 0
        for folder in self.folders():
            images, _ = list_folder_files(folder)
            total += len(images)
        return total

    # ---------------------------------------------------------------- analyse
    def analyze_folder(self, folder: Path) -> FolderResult:
        images, others = list_folder_files(folder)
        result = FolderResult(folder=folder, pdf_path=self.output_dir / f"{folder.name}.pdf")
        result.skipped_files = [path.name for path in others]

        if not images:
            result.status = "erreur"
            result.errors.append("Aucune image trouvée dans ce sous-dossier")
            return result

        kept, dropped = find_duplicates(images)
        result.duplicate_files = dropped

        entries = []
        for path in kept:
            ocr_result = self.ocr.recognize(path)
            signals = analyze(path, ocr_result)
            if signals.error:
                result.errors.append(f"{path.name} : {signals.error}")
            entries.append((path, signals))

        outcome = deduce_order(entries)
        result.images = outcome.items
        result.detected_paths = [item.path for item in outcome.items]
        result.confidence = outcome.confidence
        result.ambiguous = outcome.ambiguous
        result.notes = outcome.notes
        result.page_count = len(outcome.items)
        return result

    def analyze(self, on_progress: ProgressFn | None = None, should_stop: StopFn | None = None) -> list[FolderResult]:
        folders = self.folders()
        if not folders:
            return []


        total_images = max(self.count_images(), 1)
        done_images = 0
        results: list[FolderResult] = []

        for folder in folders:
            if should_stop and should_stop():
                break
            images, _ = list_folder_files(folder)
            if on_progress:
                on_progress(
                    int(done_images / total_images * 100),
                    f"Analyse : {folder.name} ({len(images)} image(s))",
                )
            result = self.analyze_folder(folder)
            done_images += len(images)
            results.append(result)

        if on_progress:
            on_progress(100, "Analyse terminée")
        return results

    # -------------------------------------------------------------- génération
    def generate_folder(self, result: FolderResult, overwrite: bool | None = None) -> FolderResult:
        overwrite = self.overwrite if overwrite is None else overwrite

        if not result.images:
            result.status = "erreur"
            if not result.errors:
                result.errors.append("Aucune image à convertir")
            return result

        if result.pdf_path.exists() and not overwrite:
            result.status = "ignoré"
            result.pdf_size = result.pdf_path.stat().st_size
            return result

        try:
            built = build_pdf(result.ordered_paths(), result.pdf_path)
        except Exception as exc:
            result.status = "erreur"
            result.errors.append(f"Génération PDF : {exc}")
            return result

        result.status = "généré"
        result.pdf_size = built.size
        if built.pages != result.image_count:
            result.errors.append(
                f"Le PDF contient {built.pages} page(s) pour {result.image_count} image(s)"
            )
        if built.converted:
            result.notes.append("Formats convertis sans perte : " + ", ".join(built.converted))
        return result

    def generate_all(
        self,
        results: list[FolderResult],
        on_progress: ProgressFn | None = None,
        should_stop: StopFn | None = None,
    ) -> list[FolderResult]:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        total = max(len(results), 1)

        for index, result in enumerate(results):
            if should_stop and should_stop():
                break
            if on_progress:
                on_progress(int(index / total * 100), f"Génération : {result.name}")
            self.generate_folder(result)

        if on_progress:
            on_progress(100, "Génération terminée")
        return results

    # ------------------------------------------------------------------ rapport
    def build_report(self, results: list[FolderResult]) -> Path:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        return build_report_pdf(
            self.output_dir / REPORT_NAME,
            self.root,
            results,
            self.engine_label,
        )

    def stats(self, results: list[FolderResult]) -> PipelineStats:
        stats = PipelineStats(folders=len(results))
        stats.images = sum(result.image_count for result in results)
        stats.generated = sum(1 for result in results if result.status == "généré")
        stats.skipped = sum(1 for result in results if result.status == "ignoré")
        stats.errors = sum(len(result.errors) for result in results)
        stats.to_check = sum(1 for result in results if result.confidence != "élevée" or result.ambiguous)
        return stats

    def clear_cache(self) -> None:
        shutil.rmtree(Path(self.cache_dir) / "ocr", ignore_errors=True)
