"""OCR 100 % hors ligne.

Deux moteurs sont disponibles, dans cet ordre de préférence :

* ``tesseract``  : moteur libre (Open Source) si Tesseract est installé ;
* ``windows-ocr``: moteur intégré à Windows 10/11 (aucune installation,
  fonctionne hors connexion, reconnaissance fra-FR / ar-SA).

Les résultats sont mis en cache sur le disque : une nouvelle exécution ne
réanalyse pas les images déjà traitées.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

OCR_CACHE_VERSION = "v3"


@dataclass
class OcrWord:
    text: str
    x: float
    y: float
    w: float
    h: float

    def to_dict(self) -> dict:
        return {
            "t": self.text,
            "x": round(self.x, 1),
            "y": round(self.y, 1),
            "w": round(self.w, 1),
            "h": round(self.h, 1),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "OcrWord":
        return cls(data.get("t", ""), data.get("x", 0.0), data.get("y", 0.0), data.get("w", 0.0), data.get("h", 0.0))


@dataclass
class OcrLine:
    text: str
    words: list[OcrWord]
    x: float = 0.0
    y: float = 0.0
    w: float = 0.0
    h: float = 0.0

    @property
    def y_center(self) -> float:
        return self.y + self.h / 2.0

    @property
    def x_center(self) -> float:
        return self.x + self.w / 2.0

    @classmethod
    def build(cls, words: list[OcrWord]) -> "OcrLine":
        words = [w for w in words if w.text.strip()]
        text = " ".join(w.text.strip() for w in words).strip()
        if not words:
            return cls("", [])
        x0 = min(w.x for w in words)
        y0 = min(w.y for w in words)
        x1 = max(w.x + w.w for w in words)
        y1 = max(w.y + w.h for w in words)
        return cls(text, words, x0, y0, max(x1 - x0, 1.0), max(y1 - y0, 1.0))

    def to_dict(self) -> dict:
        return {"text": self.text, "words": [w.to_dict() for w in self.words]}

    @classmethod
    def from_dict(cls, data: dict) -> "OcrLine":
        words = [OcrWord.from_dict(w) for w in data.get("words", [])]
        line = cls.build(words)
        line.text = data.get("text", line.text)
        return line


@dataclass
class OcrResult:
    lines: list[OcrLine]
    width: int
    height: int
    engine: str = ""
    rotated: int = 0
    angle: float | None = None
    error: str = ""

    @property
    def text(self) -> str:
        return "\n".join(line.text for line in self.lines if line.text)

    @property
    def letters(self) -> int:
        return sum(1 for char in self.text if char.isalpha())

    @property
    def word_count(self) -> int:
        return sum(len(line.words) for line in self.lines)

    def to_dict(self) -> dict:
        return {
            "engine": self.engine,
            "width": self.width,
            "height": self.height,
            "rotated": self.rotated,
            "angle": self.angle,
            "error": self.error,
            "lines": [line.to_dict() for line in self.lines],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "OcrResult":
        return cls(
            lines=[OcrLine.from_dict(item) for item in data.get("lines", [])],
            width=int(data.get("width", 0)),
            height=int(data.get("height", 0)),
            engine=data.get("engine", ""),
            rotated=int(data.get("rotated", 0) or 0),
            angle=data.get("angle"),
            error=data.get("error", ""),
        )


def _rescale(lines: list[OcrLine], width: int, height: int) -> tuple[list[OcrLine], int, int]:
    """Recadre les coordonnées sur la taille réelle de l'image si nécessaire."""
    if not lines or width <= 0 or height <= 0:
        return lines, width, height
    max_x = max(line.x + line.w for line in lines)
    max_y = max(line.y + line.h for line in lines)
    if max_x <= width * 1.02 and max_y <= height * 1.02:
        return lines, width, height
    sx = width / max_x if max_x > 0 else 1.0
    sy = height / max_y if max_y > 0 else 1.0
    for line in lines:
        for word in line.words:
            word.x *= sx
            word.y *= sy
            word.w *= sx
            word.h *= sy
        line.x *= sx
        line.y *= sy
        line.w *= sx
        line.h *= sy
    return lines, width, height


class _Engine:
    key = "none"
    label = "aucun"

    def available(self) -> bool:  # pragma: no cover - dépend du système
        return False

    def recognize(self, path: Path) -> OcrResult:  # pragma: no cover
        raise NotImplementedError


class NullOcrEngine(_Engine):
    key = "none"
    label = "aucun moteur OCR"

    def recognize(self, path: Path) -> OcrResult:
        return OcrResult([], 0, 0, self.key, error="Aucun moteur OCR disponible")


class WindowsOcrEngine(_Engine):
    """Moteur OCR intégré à Windows (Windows.Media.Ocr), hors ligne."""

    key = "windows-ocr"
    label = "OCR Windows (hors ligne)"

    def __init__(self, languages: tuple[str, ...] = ("fr-FR", "ar-SA")):
        self.languages = languages
        self._installed: list[str] | None = None

    def available(self) -> bool:
        try:
            import winocr  # noqa: F401
        except Exception:
            return False
        return True

    def _passes(self) -> list[str]:
        """Langues réellement installées pour l'OCR Windows."""
        if self._installed is not None:
            return self._installed

        tags: list[str] = []
        try:
            import winocr

            entries = getattr(winocr.OcrEngine, "available_recognizer_languages", None) or []
            for language in entries:
                tag = getattr(language, "language_tag", None) or getattr(language, "LanguageTag", None)
                if tag:
                    tags.append(str(tag))
        except Exception:
            tags = []

        self._installed = tags or list(self.languages)
        return self._installed

    def _raw(self, image, language: str) -> dict | None:
        try:
            import winocr

            data = winocr.recognize_pil_sync(image, language)
        except Exception:
            return None
        return data if isinstance(data, dict) else None

    @staticmethod
    def _convert(data: dict | None) -> tuple[list[OcrLine], float | None]:
        if not data:
            return [], None
        lines: list[OcrLine] = []
        for raw_line in data.get("lines", []):
            words: list[OcrWord] = []
            for raw_word in raw_line.get("words", []):
                rect = raw_word.get("bounding_rect") or {}
                text = (raw_word.get("text") or "").strip()
                if not text:
                    continue
                words.append(
                    OcrWord(
                        text,
                        float(rect.get("x", 0) or 0),
                        float(rect.get("y", 0) or 0),
                        float(rect.get("width", 0) or 0),
                        float(rect.get("height", 0) or 0),
                    )
                )
            if words:
                lines.append(OcrLine.build(words))
        angle = data.get("text_angle")
        return lines, angle

    def _best_pass(self, image) -> tuple[list[OcrLine], int, int, str]:
        """Interroge les langues disponibles et garde le meilleur résultat."""
        available = self._passes()
        primary = next((lang for lang in available if lang.lower().startswith("fr")), None)
        arabic = next((lang for lang in available if lang.lower().startswith("ar")), None)

        width, height = image.size
        best_lines: list[OcrLine] = []
        best_lang = ""

        candidates = [primary] if primary else []
        for lang in candidates:
            lines, _ = self._convert(self._raw(image, lang))
            best_lang = lang
            if sum(len(line.text) for line in lines) > 0:
                best_lines = lines
                break

        letters = sum(1 for line in best_lines for char in line.text if char.isalpha())
        # Document en arabe (ou page très pauvre) : second passage en arabe.
        if arabic and arabic != best_lang and letters < 60:
            ar_lines, _ = self._convert(self._raw(image, arabic))
            ar_letters = sum(1 for line in ar_lines for char in line.text if char.isalpha())
            if ar_letters > letters * 1.2:
                best_lines, best_lang = ar_lines, arabic
            elif ar_letters and letters:
                best_lines = self._merge(best_lines, ar_lines)

        return best_lines, width, height, best_lang

    @staticmethod
    def _merge(primary: list[OcrLine], secondary: list[OcrLine]) -> list[OcrLine]:
        """Fusionne deux passages en écartant les lignes qui se recouvrent."""
        merged = list(primary)
        for line in secondary:
            duplicate = False
            for existing in primary:
                if abs(existing.y_center - line.y_center) < max(8.0, existing.h * 0.6):
                    if abs(existing.x_center - line.x_center) < max(40.0, existing.w * 0.5):
                        duplicate = True
                        break
            if not duplicate:
                merged.append(line)
        merged.sort(key=lambda item: (item.y_center, item.x_center))
        return merged

    def recognize(self, path: Path) -> OcrResult:
        from PIL import Image, ImageOps

        with Image.open(path) as raw:
            image = ImageOps.exif_transpose(raw)
            if image is None:
                image = raw.copy()
            if image.mode not in ("RGB", "L"):
                image = image.convert("RGB")

            lines, width, height, lang = self._best_pass(image)
            rotated = 0
            letters = sum(1 for line in lines for char in line.text if char.isalpha())
            if letters < 30:
                for angle in (90, 270):
                    candidate = image.rotate(angle, expand=True)
                    cand_lines, cand_w, cand_h, cand_lang = self._best_pass(candidate)
                    cand_letters = sum(1 for line in cand_lines for char in line.text if char.isalpha())
                    if cand_letters > letters:
                        lines, width, height, lang = cand_lines, cand_w, cand_h, cand_lang
                        rotated, letters = angle, cand_letters

        lines, width, height = _rescale(lines, width, height)
        return OcrResult(lines=lines, width=width, height=height, engine=self.key, rotated=rotated)


class TesseractOcrEngine(_Engine):
    """Tesseract (Open Source) via son exécutable, en mode TSV."""

    key = "tesseract"
    label = "Tesseract (Open Source)"

    def __init__(self, languages: str = "fra+ara+eng"):
        self.languages = languages
        self._exe: str | None = None

    @staticmethod
    def _candidates() -> list[str]:
        found: list[str] = []
        env = os.environ.get("TESSERACT_CMD")
        if env:
            found.append(env)
        which = shutil.which("tesseract")
        if which:
            found.append(which)
        for base in (
            os.environ.get("ProgramFiles", r"C:\Program Files"),
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
            os.environ.get("LOCALAPPDATA", ""),
        ):
            if base:
                found.append(str(Path(base) / "Tesseract-OCR" / "tesseract.exe"))
                found.append(str(Path(base) / "Programs" / "Tesseract-OCR" / "tesseract.exe"))
        return found

    def exe(self) -> str | None:
        if self._exe and Path(self._exe).exists():
            return self._exe
        for candidate in self._candidates():
            if candidate and Path(candidate).exists():
                self._exe = candidate
                return candidate
        return None

    def available(self) -> bool:
        return self.exe() is not None

    def recognize(self, path: Path) -> OcrResult:
        from PIL import Image, ImageOps

        exe = self.exe()
        if not exe:
            return OcrResult([], 0, 0, self.key, error="Tesseract introuvable")

        with Image.open(path) as raw:
            image = ImageOps.exif_transpose(raw) or raw
            width, height = image.size

        command = [
            exe,
            str(path),
            "stdout",
            "-l",
            self.languages,
            "--oem",
            "1",
            "--psm",
            "3",
            "tsv",
        ]
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                timeout=180,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception as exc:  # pragma: no cover
            return OcrResult([], width, height, self.key, error=str(exc))

        if completed.returncode != 0:
            message = completed.stderr.decode("utf-8", "replace").strip()[:300]
            return OcrResult([], width, height, self.key, error=message or "Erreur Tesseract")

        text = completed.stdout.decode("utf-8", "replace")
        grouped: dict[tuple[str, str, str, str], list[OcrWord]] = {}
        for row in text.splitlines()[1:]:
            columns = row.split("\t")
            if len(columns) < 12:
                continue
            if columns[0] != "5":
                continue
            word = columns[11].strip()
            if not word:
                continue
            try:
                x, y, w, h = (float(columns[i]) for i in (6, 7, 8, 9))
            except ValueError:
                continue
            key = (columns[1], columns[2], columns[3], columns[4])
            grouped.setdefault(key, []).append(OcrWord(word, x, y, w, h))

        lines = [OcrLine.build(words) for words in grouped.values()]
        lines.sort(key=lambda item: (round(item.y_center), item.x))
        lines, width, height = _rescale(lines, width, height)
        return OcrResult(lines=lines, width=width, height=height, engine=self.key)


class OcrService:
    """Sélection du moteur + cache disque des résultats."""

    def __init__(self, cache_dir: Path, preference: str = "auto"):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.engine = self._select(preference)
        self.name = self.engine.key
        self.label = self.engine.label

    @staticmethod
    def _select(preference: str) -> _Engine:
        preference = (preference or "auto").lower()
        tesseract = TesseractOcrEngine()
        windows = WindowsOcrEngine()
        if preference == "tesseract":
            return tesseract if tesseract.available() else windows if windows.available() else NullOcrEngine()
        if preference == "windows-ocr":
            return windows if windows.available() else tesseract if tesseract.available() else NullOcrEngine()
        if tesseract.available():
            return tesseract
        if windows.available():
            return windows
        return NullOcrEngine()

    def _cache_file(self, path: Path) -> Path:
        stat = path.stat()
        raw = f"{OCR_CACHE_VERSION}|{self.name}|{path.resolve()}|{stat.st_size}|{int(stat.st_mtime)}"
        key = hashlib.sha1(raw.encode("utf-8", "surrogatepass")).hexdigest()
        return self.cache_dir / f"{key}.json"

    def recognize(self, path: Path) -> OcrResult:
        try:
            cache_file = self._cache_file(path)
        except OSError:
            cache_file = None

        if cache_file and cache_file.exists():
            try:
                return OcrResult.from_dict(json.loads(cache_file.read_text(encoding="utf-8")))
            except Exception:
                pass

        try:
            result = self.engine.recognize(path)
        except Exception as exc:  # pragma: no cover - protection anti-crash
            result = OcrResult([], 0, 0, self.name, error=f"{type(exc).__name__}: {exc}")

        if cache_file and not result.error:
            try:
                cache_file.write_text(json.dumps(result.to_dict(), ensure_ascii=False), encoding="utf-8")
            except Exception:
                pass
        return result
