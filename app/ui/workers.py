"""Threads de traitement (analyse et génération) pour l'interface."""

from __future__ import annotations

from PySide6.QtCore import QThread, Signal

from app.core.pipeline import Pipeline


class AnalyzeWorker(QThread):
    progress = Signal(int, str)
    folder_done = Signal(int, object)
    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(self, pipeline: Pipeline, parent=None):
        super().__init__(parent)
        self.pipeline = pipeline
        self._stopped = False

    def stop(self) -> None:
        self._stopped = True

    def run(self) -> None:  # pragma: no cover - exécution en thread
        try:
            results = []
            for index, folder in enumerate(self.pipeline.folders()):
                if self._stopped:
                    break
                images, _ = self.pipeline.folders_and_images(folder)
                self.progress.emit(
                    int(index / max(len(self.pipeline.folders()), 1) * 100),
                    f"Analyse : {folder.name} ({len(images)} image(s))",
                )
                result = self.pipeline.analyze_folder(folder)
                results.append(result)
                self.folder_done.emit(index, result)
            self.progress.emit(100, "Analyse terminée")
            self.finished_ok.emit(results)
        except Exception as exc:  # pragma: no cover - protection anti-crash
            self.failed.emit(f"{type(exc).__name__} : {exc}")


class GenerateWorker(QThread):
    progress = Signal(int, str)
    folder_done = Signal(int, object)
    finished_ok = Signal(object, str)
    failed = Signal(str)

    def __init__(self, pipeline: Pipeline, results: list, parent=None):
        super().__init__(parent)
        self.pipeline = pipeline
        self.results = results
        self._stopped = False

    def stop(self) -> None:
        self._stopped = True

    def run(self) -> None:  # pragma: no cover - exécution en thread
        try:
            total = max(len(self.results), 1)
            for index, result in enumerate(self.results):
                if self._stopped:
                    break
                self.progress.emit(int(index / total * 100), f"Génération : {result.name}")
                self.pipeline.generate_folder(result)
                self.folder_done.emit(index, result)

            self.progress.emit(96, "Rédaction du rapport de traitement…")
            report_path = ""
            try:
                report_path = str(self.pipeline.build_report(self.results))
            except Exception as exc:
                self.failed.emit(f"Rapport : {type(exc).__name__} : {exc}")

            self.progress.emit(100, "Génération terminée")
            self.finished_ok.emit(self.results, report_path)
        except Exception as exc:  # pragma: no cover - protection anti-crash
            self.failed.emit(f"{type(exc).__name__} : {exc}")
