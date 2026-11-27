"""Génération des PDF : une image = une page, sans perte inutile de qualité.

Les JPEG et PNG sont embarqués tels quels (aucune réencodage). Les autres
formats (BMP, TIFF, WEBP, GIF…) sont convertis sans perte en PNG dans un
dossier temporaire : les fichiers d'origine ne sont jamais modifiés.
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import img2pdf
from PIL import Image, ImageOps

DIRECT_FORMATS = {".jpg", ".jpeg", ".jpe", ".jfif", ".png"}
DEFAULT_DPI = 300


@dataclass
class PdfResult:
    output: Path
    pages: int
    size: int
    converted: list[str] = field(default_factory=list)


def _prepare_sources(paths: list[Path], temp_dir: Path) -> tuple[list[str], list[str]]:
    """Prépare la liste des fichiers réellement embarquables."""
    prepared: list[str] = []
    converted: list[str] = []
    counter = 0

    for path in paths:
        suffix = path.suffix.lower()
        if suffix in DIRECT_FORMATS:
            try:
                with Image.open(path) as image:
                    image.verify()
                prepared.append(str(path))
                continue
            except Exception:
                pass  # conversion de secours ci-dessous

        with Image.open(path) as image:
            frames = getattr(image, "n_frames", 1) or 1
            for index in range(frames):
                if frames > 1:
                    image.seek(index)
                try:
                    frame = ImageOps.exif_transpose(image)
                except Exception:
                    frame = None
                if frame is None:
                    frame = image.copy()
                if frame.mode not in ("RGB", "L", "RGBA"):
                    frame = frame.convert("RGB")
                counter += 1
                target = temp_dir / f"page_{counter:04d}.png"
                frame.save(target, format="PNG", dpi=(DEFAULT_DPI, DEFAULT_DPI))
                prepared.append(str(target))
                converted.append(path.name)

    return prepared, converted


def build_pdf(pages: list[Path], output: Path, dpi: int = DEFAULT_DPI) -> PdfResult:
    """Assemble les images en un PDF, dans l'ordre fourni."""
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="instruction_pdf_") as temp_name:
        temp_dir = Path(temp_name)
        prepared, converted = _prepare_sources(pages, temp_dir)
        if not prepared:
            raise RuntimeError("Aucune page exploitable pour ce sous-dossier")

        layout = img2pdf.get_fixed_dpi_layout_fun((dpi, dpi))
        temporary = output.with_name(output.name + ".part")
        try:
            with open(temporary, "wb") as handle:
                img2pdf.convert(prepared, layout_fun=layout, outputstream=handle)
            os.replace(temporary, output)
        except Exception:
            try:
                temporary.unlink()
            except OSError:
                pass
            raise

    page_count = 0
    try:
        import pymupdf

        with pymupdf.open(output) as document:
            page_count = document.page_count
    except Exception:
        page_count = len(prepared)

    return PdfResult(
        output=output,
        pages=page_count,
        size=output.stat().st_size,
        converted=sorted(set(converted)),
    )
