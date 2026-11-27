"""Découverte des images, tri naturel et détection des doublons."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

IMAGE_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".jpe",
    ".jfif",
    ".png",
    ".bmp",
    ".dib",
    ".tif",
    ".tiff",
    ".gif",
    ".webp",
}

PDF_OUTPUT_DIR = "PDF_Generated"
REPORT_NAME = "Rapport_Traitement.pdf"


def natural_key(value: str) -> list:
    """Clé de tri « naturelle » : image_2 avant image_10."""
    return [int(part) if part.isdigit() else part.casefold() for part in re.split(r"(\d+)", value)]


def is_image(path: Path) -> bool:
    return path.suffix.lower() in IMAGE_EXTENSIONS


def list_instruction_folders(root: Path) -> list[Path]:
    """Sous-dossiers du dossier Instruction (hors dossier de sortie et cachés)."""
    if not root.is_dir():
        return []
    folders = [
        p
        for p in root.iterdir()
        if p.is_dir()
        and p.name.casefold() != PDF_OUTPUT_DIR.casefold()
        and not p.name.startswith(".")
        and p.name.casefold() != "__pycache__"
    ]
    return sorted(folders, key=lambda p: natural_key(p.name))


def list_folder_files(folder: Path) -> tuple[list[Path], list[Path]]:
    """Retourne (images, autres fichiers) triés naturellement."""
    images: list[Path] = []
    others: list[Path] = []
    try:
        entries = sorted(folder.iterdir(), key=lambda p: natural_key(p.name))
    except OSError:
        return [], []
    for entry in entries:
        if not entry.is_file():
            continue
        if is_image(entry):
            images.append(entry)
        else:
            others.append(entry)
    return images, others


def file_fingerprint(path: Path) -> str:
    stat = path.stat()
    raw = f"{path.resolve()}|{stat.st_size}|{int(stat.st_mtime)}"
    return hashlib.sha1(raw.encode("utf-8", "surrogatepass")).hexdigest()


def content_hash(path: Path) -> str:
    digest = hashlib.sha1()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def find_duplicates(paths: list[Path]) -> tuple[list[Path], list[str]]:
    """Écarte les fichiers identiques (même contenu). Retourne (gardés, écartés)."""
    seen: dict[str, Path] = {}
    kept: list[Path] = []
    dropped: list[str] = []
    for path in paths:
        try:
            key = content_hash(path)
        except OSError:
            kept.append(path)
            continue
        if key in seen:
            dropped.append(f"{path.name} (identique à {seen[key].name})")
        else:
            seen[key] = path
            kept.append(path)
    return kept, dropped
