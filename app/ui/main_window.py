"""Fenêtre principale : analyse, contrôle de l'ordre, génération des PDF."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QImageReader, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSplitter,
    QTextBrowser,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.core.images import PDF_OUTPUT_DIR, REPORT_NAME
from app.core.models import FolderResult
from app.core.pipeline import PROJECT_ROOT, Pipeline
from app.ui.workers import AnalyzeWorker, GenerateWorker

CONFIDENCE_COLORS = {
    "élevée": "#1b7f3b",
    "moyenne": "#b26a00",
    "faible": "#b3261e",
}

STYLE = """
QWidget { font-family: 'Segoe UI'; font-size: 10pt; color: #1f2933; }
QFrame#card { background: #ffffff; border: 1px solid #dfe3e8; border-radius: 8px; }
QLabel#title { font-size: 17pt; font-weight: 600; color: #12365c; }
QLabel#subtitle { color: #5c6b7a; }
QLabel#section { font-weight: 600; color: #12365c; }
QLabel#hint { color: #7a869a; }
QLineEdit { background: #ffffff; border: 1px solid #cfd6e0; border-radius: 5px; padding: 6px 8px; }
QPushButton { background: #12365c; color: #ffffff; border: none; border-radius: 5px; padding: 7px 16px; }
QPushButton:hover { background: #1b4b7d; }
QPushButton:disabled { background: #c3cbd6; color: #f2f4f7; }
QPushButton#ghost { background: #eef2f7; color: #12365c; border: 1px solid #d7dee8; }
QPushButton#ghost:hover { background: #e2e9f3; }
QPushButton#ghost:disabled { background: #f4f6fa; color: #9aa5b1; border: 1px solid #e6eaf1; }
QTreeWidget, QListWidget { background: #ffffff; border: 1px solid #dfe3e8; border-radius: 6px; }
QTreeWidget::item { padding: 5px 2px; }
QListWidget::item { padding: 6px; margin: 2px; border: 1px solid #eef1f6; border-radius: 6px; }
QListWidget::item:selected { background: #e8f1fb; border: 1px solid #b9d3ee; color: #12365c; }
QProgressBar { background: #eef1f6; border: none; border-radius: 4px; height: 18px; text-align: center; color: #12365c; }
QProgressBar::chunk { background-color: #1b7f3b; border-radius: 4px; }
QTextBrowser { background: #fbfcfe; border: 1px solid #e6eaf1; border-radius: 6px; }
QCheckBox { color: #4a5568; }
"""


class OrderList(QListWidget):
    """Liste des pages avec réordonnancement par glisser-déposer."""

    orderChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setIconSize(QSize(74, 74))
        self.setSpacing(2)
        self.setWordWrap(True)

    def dropEvent(self, event):  # noqa: N802 (API Qt)
        super().dropEvent(event)
        self.orderChanged.emit()


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Instructions → PDF")
        self.resize(1240, 820)
        self.setStyleSheet(STYLE)

        self.results: list[FolderResult] = []
        self.current_index = -1
        self.pipeline: Pipeline | None = None
        self.analyze_worker: AnalyzeWorker | None = None
        self.generate_worker: GenerateWorker | None = None
        self._icons: dict[Path, object] = {}
        self.last_report: Path | None = None

        self._build_ui()
        self._prefill_root()

    # ------------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        central = QWidget()
        outer = QVBoxLayout(central)
        outer.setContentsMargins(18, 16, 18, 14)
        outer.setSpacing(12)

        title = QLabel("Conversion des instructions en PDF")
        title.setObjectName("title")
        subtitle = QLabel(
            "L'ordre des pages est déduit du contenu des images (numéros de page, annexes, "
            "continuité du texte) — jamais du nom des fichiers."
        )
        subtitle.setObjectName("subtitle")
        outer.addWidget(title)
        outer.addWidget(subtitle)

        # --- Sélection du dossier -----------------------------------------
        select_card = QFrame()
        select_card.setObjectName("card")
        select_layout = QHBoxLayout(select_card)
        select_layout.setContentsMargins(14, 12, 14, 12)
        select_layout.setSpacing(10)

        select_layout.addWidget(QLabel("Dossier Instruction :"))
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText("C:\\…\\Instruction")
        select_layout.addWidget(self.path_edit, 1)

        self.btn_browse = QPushButton("Parcourir…")
        self.btn_browse.setObjectName("ghost")
        self.btn_browse.clicked.connect(self._browse)
        select_layout.addWidget(self.btn_browse)

        self.btn_analyze = QPushButton("Lancer l'analyse")
        self.btn_analyze.clicked.connect(self._start_analysis)
        select_layout.addWidget(self.btn_analyze)

        outer.addWidget(select_card)

        # --- Corps ---------------------------------------------------------
        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)
        outer.addWidget(splitter, 1)

        # Volet gauche : sous-dossiers
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 8, 0)
        left_layout.setSpacing(6)

        self.folders_label = QLabel("Sous-dossiers")
        self.folders_label.setObjectName("section")
        left_layout.addWidget(self.folders_label)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Sous-dossier", "Pages", "Fiabilité", "Statut"])
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setColumnWidth(0, 320)
        self.tree.setColumnWidth(1, 55)
        self.tree.setColumnWidth(2, 90)
        self.tree.currentItemChanged.connect(self._on_tree_selection)
        self.tree.itemDoubleClicked.connect(self._open_selected_pdf)
        left_layout.addWidget(self.tree, 1)

        self.summary_label = QLabel("Aucune analyse lancée.")
        self.summary_label.setObjectName("hint")
        self.summary_label.setWordWrap(True)
        left_layout.addWidget(self.summary_label)
        splitter.addWidget(left)

        # Volet droit : ordre des pages
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(8, 0, 0, 0)
        right_layout.setSpacing(6)

        order_header = QHBoxLayout()
        self.order_label = QLabel("Ordre des pages")
        self.order_label.setObjectName("section")
        order_header.addWidget(self.order_label)
        order_header.addStretch(1)

        self.btn_up = QPushButton("Monter")
        self.btn_up.setObjectName("ghost")
        self.btn_up.clicked.connect(lambda: self._move_selected(-1))
        self.btn_down = QPushButton("Descendre")
        self.btn_down.setObjectName("ghost")
        self.btn_down.clicked.connect(lambda: self._move_selected(1))
        self.btn_reset = QPushButton("Rétablir l'ordre détecté")
        self.btn_reset.setObjectName("ghost")
        self.btn_reset.clicked.connect(self._reset_order)
        for button in (self.btn_up, self.btn_down, self.btn_reset):
            button.setEnabled(False)
            order_header.addWidget(button)
        right_layout.addLayout(order_header)

        hint = QLabel("Glissez-déposez une page pour corriger l'ordre avant la génération.")
        hint.setObjectName("hint")
        right_layout.addWidget(hint)

        self.list_widget = OrderList()
        self.list_widget.orderChanged.connect(self._renumber)
        self.list_widget.currentItemChanged.connect(self._on_page_selection)
        right_layout.addWidget(self.list_widget, 1)

        self.details = QTextBrowser()
        self.details.setFixedHeight(120)
        self.details.setOpenExternalLinks(False)
        right_layout.addWidget(self.details)

        splitter.addWidget(right)
        splitter.setStretchFactor(0, 5)
        splitter.setStretchFactor(1, 6)

        # --- Barre inférieure ----------------------------------------------
        bottom = QFrame()
        bottom.setObjectName("card")
        bottom_layout = QHBoxLayout(bottom)
        bottom_layout.setContentsMargins(14, 10, 14, 10)
        bottom_layout.setSpacing(12)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setFormat("%p %")
        bottom_layout.addWidget(self.progress, 1)

        self.status_label = QLabel("Prêt.")
        self.status_label.setObjectName("hint")
        bottom_layout.addWidget(self.status_label)

        self.chk_overwrite = QCheckBox("Régénérer les PDF existants")
        bottom_layout.addWidget(self.chk_overwrite)

        self.btn_open_folder = QPushButton("Ouvrir PDF_Generated")
        self.btn_open_folder.setObjectName("ghost")
        self.btn_open_folder.setEnabled(False)
        self.btn_open_folder.clicked.connect(self._open_output_folder)
        bottom_layout.addWidget(self.btn_open_folder)

        self.btn_generate = QPushButton("Générer les PDF")
        self.btn_generate.setEnabled(False)
        self.btn_generate.clicked.connect(self._start_generation)
        bottom_layout.addWidget(self.btn_generate)

        outer.addWidget(bottom)
        self.setCentralWidget(central)

    def _prefill_root(self) -> None:
        candidate = PROJECT_ROOT / "Instruction"
        if candidate.is_dir():
            self.path_edit.setText(str(candidate))

    # -------------------------------------------------------------- helpers
    def _browse(self) -> None:
        start = self.path_edit.text() or str(PROJECT_ROOT)
        folder = QFileDialog.getExistingDirectory(self, "Choisir le dossier Instruction", start)
        if folder:
            self.path_edit.setText(folder)
            self._reset_ui()

    def _reset_ui(self) -> None:
        self.results = []
        self.current_index = -1
        self.tree.clear()
        self.list_widget.clear()
        self.details.clear()
        self.progress.setValue(0)
        self.btn_generate.setEnabled(False)
        self.btn_open_folder.setEnabled(False)
        for button in (self.btn_up, self.btn_down, self.btn_reset):
            button.setEnabled(False)
        self.summary_label.setText("Aucune analyse lancée.")

    def _thumb_icon(self, path: Path):
        if path in self._icons:
            return self._icons[path]
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        size = reader.size()
        if size.isValid():
            reader.setScaledSize(size.scaled(QSize(148, 148), Qt.KeepAspectRatio))
        image = reader.read()
        pixmap = QPixmap.fromImage(image)
        icon = pixmap if not pixmap.isNull() else QPixmap(1, 1)
        from PySide6.QtGui import QIcon

        result = QIcon(icon)
        self._icons[path] = result
        return result

    @staticmethod
    def _short_name(name: str, limit: int = 44) -> str:
        return name if len(name) <= limit else name[: limit - 1] + "…"

    def _item_label(self, position: int, result: FolderResult, item) -> str:
        signals = item.signals
        detail = item.reason or ""
        if signals is not None and signals.page_number:
            detail = f"Page {signals.page_number}" + (
                f" / {signals.page_total}" if signals.page_total else ""
            )
            detail += " — " + (item.reason or "numéro lu dans l'image")
        marker = " ⚠" if item.warning else ""
        return f"{position}. {self._short_name(item.name)}{marker}\n{detail}"

    # -------------------------------------------------------------- analyse
    def _start_analysis(self) -> None:
        root = Path(self.path_edit.text().strip().strip('"'))
        if not root.is_dir():
            QMessageBox.warning(self, "Dossier introuvable", "Sélectionnez le dossier « Instruction ».")
            return

        self._reset_ui()
        self.pipeline = Pipeline(root=root, ocr_preference="auto", overwrite=self.chk_overwrite.isChecked())

        if self.pipeline.ocr.name == "none":
            QMessageBox.warning(
                self,
                "Aucun moteur OCR",
                "Aucun moteur OCR n'est disponible sur cet ordinateur.\n\n"
                "Installez Tesseract OCR ou activez la reconnaissance de caractères de Windows.",
            )

        folders = self.pipeline.folders()
        if not folders:
            QMessageBox.information(
                self,
                "Aucun sous-dossier",
                "Le dossier sélectionné ne contient aucun sous-dossier à traiter.",
            )
            return

        self.folders_label.setText(f"Sous-dossiers ({len(folders)})")
        self.btn_analyze.setEnabled(False)
        self.btn_browse.setEnabled(False)
        self.btn_generate.setEnabled(False)
        self.status_label.setText(f"Analyse avec {self.pipeline.engine_label}…")
        self.progress.setValue(0)

        self.analyze_worker = AnalyzeWorker(self.pipeline, self)
        self.analyze_worker.progress.connect(self._on_progress)
        self.analyze_worker.folder_done.connect(self._on_folder_analyzed)
        self.analyze_worker.finished_ok.connect(self._on_analysis_done)
        self.analyze_worker.failed.connect(self._on_worker_error)
        self.analyze_worker.start()

    def _on_progress(self, percent: int, message: str) -> None:
        self.progress.setValue(max(0, min(100, percent)))
        self.status_label.setText(message)

    def _on_folder_analyzed(self, index: int, result: FolderResult) -> None:
        while len(self.results) <= index:
            self.results.append(result)
        self.results[index] = result

        item = QTreeWidgetItem(
            [
                result.name,
                str(result.image_count),
                result.confidence_label,
                "analysé",
            ]
        )
        item.setData(0, Qt.UserRole, index)
        item.setToolTip(0, str(result.folder))
        item.setForeground(2, self._color(CONFIDENCE_COLORS.get(result.confidence, "#4a5568")))
        if result.errors:
            item.setForeground(3, self._color("#b3261e"))
            item.setText(3, "erreur")
        self.tree.addTopLevelItem(item)

        if self.tree.currentItem() is None:
            self.tree.setCurrentItem(item)

    @staticmethod
    def _color(value: str):
        from PySide6.QtGui import QColor

        return QColor(value)

    def _on_analysis_done(self, results: list) -> None:
        self.results = results
        self.btn_analyze.setEnabled(True)
        self.btn_browse.setEnabled(True)
        self.btn_generate.setEnabled(bool(results))

        stats = self.pipeline.stats(results) if self.pipeline else None
        if stats:
            to_check = sum(1 for r in results if r.confidence != "élevée" or r.ambiguous)
            self.summary_label.setText(
                f"{stats.folders} sous-dossier(s) · {stats.images} image(s) analysée(s) · "
                f"{to_check} à vérifier"
            )
        self.status_label.setText("Analyse terminée. Vérifiez l'ordre puis générez les PDF.")
        self.progress.setValue(100)
        if self.tree.topLevelItemCount():
            self.tree.setCurrentItem(self.tree.topLevelItem(0))

    def _on_worker_error(self, message: str) -> None:
        self.btn_analyze.setEnabled(True)
        self.btn_browse.setEnabled(True)
        self.status_label.setText("Erreur.")
        QMessageBox.critical(self, "Erreur de traitement", message)

    # ------------------------------------------------------------ affichage
    def _on_tree_selection(self, current: QTreeWidgetItem | None, _previous=None) -> None:
        if current is None:
            return
        self._sync_current_order()
        index = current.data(0, Qt.UserRole)
        if index is None or index >= len(self.results):
            return
        self.current_index = int(index)
        self._display_folder(self.results[self.current_index])

    def _display_folder(self, result: FolderResult) -> None:
        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        for position, item in enumerate(result.images, start=1):
            entry = QListWidgetItem(self._thumb_icon(item.path), self._item_label(position, result, item))
            entry.setData(Qt.UserRole, str(item.path))
            entry.setToolTip(f"{item.path}\n{item.reason}\n{item.warning}".strip())
            self.list_widget.addItem(entry)
        self.list_widget.blockSignals(False)

        self.order_label.setText(f"Ordre des pages — {result.name}")
        for button in (self.btn_up, self.btn_down, self.btn_reset):
            button.setEnabled(bool(result.images))

        self.details.setHtml(self._details_html(result, None))

    def _details_html(self, result: FolderResult, item) -> str:
        parts = [f"<b>{self._escape(result.name)}</b><br>"]
        parts.append(
            f'<span style="color:{CONFIDENCE_COLORS.get(result.confidence, "#444")}">'
            f"Fiabilité : {self._escape(result.confidence_label)}</span> — "
            f"{result.image_count} image(s)"
        )
        if result.notes:
            parts.append("<br><i>" + self._escape(" ".join(result.notes)) + "</i>")
        if result.errors:
            parts.append(
                '<br><span style="color:#b3261e">'
                + self._escape(" · ".join(result.errors[:3]))
                + "</span>"
            )
        if item is not None:
            signals = item.signals
            parts.append("<hr>")
            parts.append(f"<b>{self._escape(item.name)}</b><br>")
            parts.append(f"<i>{self._escape(item.reason)}</i><br>")
            infos = []
            if signals is not None:
                if signals.page_number:
                    infos.append(f"Numéro de page : {signals.page_number}")
                if signals.annex_no:
                    infos.append(f"Annexe : {signals.annex_no}")
                if signals.fiche_no:
                    infos.append(f"Fiche : {signals.fiche_no}")
                if signals.section_first is not None:
                    infos.append(f"Sous-section : {signals.section_first:.2f}")
                if signals.rotated:
                    infos.append("Image lue après rotation")
                infos.append(f"Texte OCR : {signals.letters} lettres")
            if infos:
                parts.append(self._escape(" · ".join(infos)) + "<br>")
            if item.warning:
                parts.append(f'<span style="color:#b26a00">⚠ {self._escape(item.warning)}</span><br>')
            if signals is not None and signals.preview:
                parts.append(
                    '<span style="color:#5c6b7a">« '
                    + self._escape(signals.preview[:220])
                    + "… »</span>"
                )
        return "".join(parts)

    @staticmethod
    def _escape(text: str) -> str:
        return (
            str(text)
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )

    def _on_page_selection(self, current: QListWidgetItem | None, _previous=None) -> None:
        if current is None or self.current_index < 0:
            return
        result = self.results[self.current_index]
        path = current.data(Qt.UserRole)
        for item in result.images:
            if str(item.path) == path:
                self.details.setHtml(self._details_html(result, item))
                break

    def _renumber(self) -> None:
        if self.current_index < 0:
            return
        result = self.results[self.current_index]
        mapping = {str(item.path): item for item in result.images}
        for row in range(self.list_widget.count()):
            entry = self.list_widget.item(row)
            path = Path(entry.data(Qt.UserRole))
            item = mapping.get(str(path))
            if item is not None:
                entry.setText(self._item_label(row + 1, result, item))

    def _move_selected(self, delta: int) -> None:
        row = self.list_widget.currentRow()
        if row < 0:
            return
        target = row + delta
        if not (0 <= target < self.list_widget.count()):
            return
        entry = self.list_widget.takeItem(row)
        self.list_widget.insertItem(target, entry)
        self.list_widget.setCurrentRow(target)
        self._renumber()

    def _reset_order(self) -> None:
        if self.current_index < 0:
            return
        result = self.results[self.current_index]
        if not result.images or not result.detected_paths:
            return
        result.reorder(list(result.detected_paths))
        self._display_folder(result)

    def _sync_current_order(self) -> None:
        if self.current_index < 0 or self.current_index >= len(self.results):
            return
        if self.list_widget.count() == 0:
            return
        result = self.results[self.current_index]
        paths = [Path(self.list_widget.item(row).data(Qt.UserRole)) for row in range(self.list_widget.count())]
        if paths:
            result.reorder(paths)

    # ------------------------------------------------------------ génération
    def _start_generation(self) -> None:
        if not self.results or self.pipeline is None:
            return
        self._sync_current_order()

        self.pipeline.overwrite = self.chk_overwrite.isChecked()
        self.btn_generate.setEnabled(False)
        self.btn_analyze.setEnabled(False)
        self.status_label.setText("Génération des PDF…")
        self.progress.setValue(0)

        self.generate_worker = GenerateWorker(self.pipeline, self.results, self)
        self.generate_worker.progress.connect(self._on_progress)
        self.generate_worker.folder_done.connect(self._on_folder_generated)
        self.generate_worker.finished_ok.connect(self._on_generation_done)
        self.generate_worker.failed.connect(self._on_worker_error)
        self.generate_worker.start()

    def _on_folder_generated(self, index: int, result: FolderResult) -> None:
        item = self.tree.topLevelItem(index)
        if item is None:
            return
        if result.status == "généré":
            item.setText(3, f"généré ({result.pdf_size / 1_048_576:.1f} Mo)")
            item.setForeground(3, self._color("#1b7f3b"))
        elif result.status == "ignoré":
            item.setText(3, "existe déjà")
            item.setForeground(3, self._color("#4a5568"))
        elif result.status == "erreur":
            item.setText(3, "erreur")
            item.setForeground(3, self._color("#b3261e"))
        if self.current_index == index:
            self.details.setHtml(self._details_html(result, None))

    def _on_generation_done(self, results: list, report_path: str) -> None:
        self.results = results
        self.btn_analyze.setEnabled(True)
        self.btn_generate.setEnabled(True)
        self.btn_open_folder.setEnabled(True)
        self.last_report = Path(report_path) if report_path else None

        generated = sum(1 for r in results if r.status == "généré")
        skipped = sum(1 for r in results if r.status == "ignoré")
        errors = sum(1 for r in results if r.status == "erreur")
        to_check = sum(1 for r in results if r.confidence != "élevée" or r.ambiguous)

        self.status_label.setText(
            f"{generated} PDF généré(s) · {skipped} déjà présent(s) · "
            f"{to_check} à vérifier" + (f" · {errors} erreur(s)" if errors else "")
        )
        self.progress.setValue(100)
        self.summary_label.setText(
            f"PDF écrits dans {PDF_OUTPUT_DIR} · rapport : {REPORT_NAME}"
        )
        if self.tree.topLevelItemCount():
            self.tree.setCurrentItem(self.tree.topLevelItem(0))

    # -------------------------------------------------------------- ouverture
    def _output_dir(self) -> Path | None:
        if self.pipeline is not None:
            return self.pipeline.output_dir
        root = Path(self.path_edit.text().strip().strip('"'))
        return root / PDF_OUTPUT_DIR if root.is_dir() else None

    def _open_output_folder(self) -> None:
        target = self._output_dir()
        if target and target.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def _open_selected_pdf(self, item: QTreeWidgetItem, _column: int = 0) -> None:
        index = item.data(0, Qt.UserRole)
        if index is None or index >= len(self.results):
            return
        pdf = self.results[int(index)].pdf_path
        if pdf.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(pdf)))

    def closeEvent(self, event):  # noqa: N802 (API Qt)
        for worker in (self.analyze_worker, self.generate_worker):
            if worker is not None and worker.isRunning():
                worker.stop()
                worker.wait(3000)
        super().closeEvent(event)
