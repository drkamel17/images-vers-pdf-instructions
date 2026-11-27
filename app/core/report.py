"""Rapport de traitement au format PDF (rendu Qt, entièrement hors ligne)."""

from __future__ import annotations

import html
import os
from datetime import datetime
from pathlib import Path

from .models import FolderResult

FONT_CANDIDATES = (
    ("Segoe UI", "segoeui.ttf"),
    ("Arial", "arial.ttf"),
    ("Tahoma", "tahoma.ttf"),
    ("Calibri", "calibri.ttf"),
)


def _ensure_qt_app():
    from PySide6.QtGui import QGuiApplication

    app = QGuiApplication.instance()
    if app is None:
        app = QGuiApplication([])
    return app


def _register_font() -> str:
    """Choisit une police disponible et l'enregistre si besoin (mode hors écran)."""
    from PySide6.QtGui import QFontDatabase

    families = set(QFontDatabase.families())
    for family, filename in FONT_CANDIDATES:
        if family in families:
            return family

    windows_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    for family, filename in FONT_CANDIDATES:
        candidate = windows_dir / filename
        if not candidate.exists():
            continue
        font_id = QFontDatabase.addApplicationFont(str(candidate))
        if font_id >= 0:
            loaded = QFontDatabase.applicationFontFamilies(font_id)
            if loaded:
                return loaded[0]
    return "Sans Serif"


def _status_label(result: FolderResult) -> str:
    return {
        "généré": "PDF généré",
        "ignoré": "PDF existant conservé",
        "erreur": "Erreur",
        "en attente": "Non généré",
    }.get(result.status, result.status)


def _confidence_color(confidence: str) -> str:
    return {
        "élevée": "#1b7f3b",
        "moyenne": "#b26a00",
        "faible": "#b3261e",
    }.get(confidence, "#444444")


def build_report_html(root: Path, results: list[FolderResult], engine_label: str) -> str:
    total_folders = len(results)
    total_images = sum(result.image_count for result in results)
    generated = sum(1 for result in results if result.status == "généré")
    skipped = sum(1 for result in results if result.status == "ignoré")
    errors = [result for result in results if result.errors]
    to_check = [result for result in results if result.confidence != "élevée" or result.ambiguous]

    def stat_box(label: str, value: str, color: str) -> str:
        return (
            f'<td width="20%" align="center" bgcolor="#f4f6fa" '
            f'style="border:1px solid #d7dce4; padding:8px;">'
            f'<font size="5" color="{color}"><b>{html.escape(value)}</b></font><br>'
            f'<font size="2" color="#4a5568">{html.escape(label)}</font></td>'
        )

    parts: list[str] = []
    parts.append(
        "<html><body>"
        '<h1 style="font-family:Segoe UI; color:#12365c; margin-bottom:2px;">Rapport de traitement</h1>'
        f'<p style="color:#4a5568; margin-top:0;">Conversion des instructions en documents PDF<br>'
        f"Dossier analysé : <b>{html.escape(str(root))}</b><br>"
        f"Date : {datetime.now().strftime('%d/%m/%Y à %H:%M')}<br>"
        f"Moteur OCR : {html.escape(engine_label)}</p>"
        '<table width="100%" cellspacing="6" cellpadding="0"><tr>'
        + stat_box("Sous-dossiers traités", str(total_folders), "#12365c")
        + stat_box("Images analysées", str(total_images), "#12365c")
        + stat_box("PDF générés", str(generated), "#1b7f3b")
        + stat_box("PDF existants", str(skipped), "#4a5568")
        + stat_box("À vérifier", str(len(to_check)), "#b26a00" if to_check else "#1b7f3b")
        + "</tr></table>"
    )

    parts.append('<h2 style="color:#12365c; margin-bottom:4px;">Détail par sous-dossier</h2>')
    parts.append(
        '<table width="100%" cellspacing="0" cellpadding="5" style="border:1px solid #d7dce4;">'
        '<tr bgcolor="#12365c">'
        '<th align="left" width="42%"><font color="#ffffff">Sous-dossier</font></th>'
        '<th width="8%"><font color="#ffffff">Images</font></th>'
        '<th width="14%"><font color="#ffffff">Fiabilité</font></th>'
        '<th width="20%"><font color="#ffffff">Document PDF</font></th>'
        '<th width="16%"><font color="#ffffff">Statut</font></th>'
        "</tr>"
    )
    for index, result in enumerate(results):
        background = "#ffffff" if index % 2 == 0 else "#f7f9fc"
        pdf_name = result.pdf_path.name if result.status in ("généré", "ignoré") else "—"
        parts.append(
            f'<tr bgcolor="{background}">'
            f'<td style="border-bottom:1px solid #e3e7ee;">{html.escape(result.name)}</td>'
            f'<td align="center" style="border-bottom:1px solid #e3e7ee;">{result.image_count}</td>'
            f'<td align="center" style="border-bottom:1px solid #e3e7ee;">'
            f'<font color="{_confidence_color(result.confidence)}">{html.escape(result.confidence_label)}</font></td>'
            f'<td style="border-bottom:1px solid #e3e7ee;">{html.escape(pdf_name)}</td>'
            f'<td style="border-bottom:1px solid #e3e7ee;">{html.escape(_status_label(result))}</td>'
            "</tr>"
        )
    parts.append("</table>")

    parts.append('<h2 style="color:#12365c; margin-bottom:4px;">Ordre à vérifier</h2>')
    if not to_check:
        parts.append('<p style="color:#1b7f3b;">Aucune ambiguïté : toutes les pages ont été ordonnées '
                     "à partir d'indices lus dans les images.</p>")
    else:
        parts.append(
            '<p style="color:#4a5568;">Ces sous-dossiers contiennent des images dont l\'ordre '
            "logique n'a pas pu être établi avec certitude. L'ordre proposé reste modifiable "
            "dans l'application avant génération.</p><ul>"
        )
        for result in to_check:
            details = ", ".join(result.ambiguous) if result.ambiguous else "séquence de pages incomplète"
            parts.append(
                f"<li><b>{html.escape(result.name)}</b> — fiabilité : "
                f'<font color="{_confidence_color(result.confidence)}">'
                f"{html.escape(result.confidence_label)}</font><br>"
                f'<font size="2" color="#4a5568">Images concernées : {html.escape(details)}</font></li>'
            )
        parts.append("</ul>")

    if errors:
        parts.append('<h2 style="color:#b3261e; margin-bottom:4px;">Erreurs rencontrées</h2><ul>')
        for result in errors:
            for message in result.errors:
                parts.append(f"<li><b>{html.escape(result.name)}</b> : {html.escape(message)}</li>")
        parts.append("</ul>")
    else:
        parts.append('<h2 style="color:#12365c; margin-bottom:4px;">Erreurs rencontrées</h2>')
        parts.append('<p style="color:#1b7f3b;">Aucune erreur.</p>')

    duplicates = [result for result in results if result.duplicate_files]
    skipped_files = [result for result in results if result.skipped_files]
    if duplicates or skipped_files:
        parts.append('<h2 style="color:#12365c; margin-bottom:4px;">Fichiers ignorés</h2><ul>')
        for result in duplicates:
            parts.append(
                f"<li><b>{html.escape(result.name)}</b> — doublons écartés : "
                f"{html.escape(', '.join(result.duplicate_files))}</li>"
            )
        for result in skipped_files:
            parts.append(
                f"<li><b>{html.escape(result.name)}</b> — fichiers non image : "
                f"{html.escape(', '.join(result.skipped_files))}</li>"
            )
        parts.append("</ul>")

    parts.append(
        '<p style="color:#7a869a;" size="1"><font size="1">'
        "Les images d'origine n'ont été ni modifiées ni déplacées. "
        "Seuls des PDF ont été écrits dans le dossier PDF_Generated."
        "</font></p></body></html>"
    )
    return "".join(parts)


def build_report_pdf(output: Path, root: Path, results: list[FolderResult], engine_label: str) -> Path:
    _ensure_qt_app()

    from PySide6.QtCore import QMarginsF, QSizeF
    from PySide6.QtGui import QFont, QPageLayout, QPageSize, QPdfWriter, QTextDocument

    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)

    family = _register_font()
    document = QTextDocument()
    document.setDefaultFont(QFont(family, 9))
    document.setHtml(build_report_html(root, results, engine_label))

    writer = QPdfWriter(str(output))
    writer.setPageSize(QPageSize(QPageSize.A4))
    writer.setPageMargins(QMarginsF(14, 14, 14, 14), QPageLayout.Millimeter)
    writer.setResolution(150)
    writer.setTitle("Rapport de traitement")

    rect = writer.pageLayout().paintRectPixels(writer.resolution())
    document.setPageSize(QSizeF(rect.size()))
    document.print_(writer)
    return output
