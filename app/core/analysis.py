"""Analyse du contenu OCR : numéro de page, page de garde, annexes, étapes."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

from .ocr import OcrLine, OcrResult

ARABIC_DIGITS = "\u0660\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669"
PERSIAN_DIGITS = "\u06f0\u06f1\u06f2\u06f3\u06f4\u06f5\u06f6\u06f7\u06f8\u06f9"

# Confusions classiques de l'OCR sur les chiffres.
DIGIT_CONFUSIONS = {
    "O": "0", "Q": "0", "D": "0",
    "I": "1", "L": "1", "l": "1", "|": "1", "!": "1",
    "Z": "2",
    "S": "5", "s": "5",
    "G": "6", "b": "6",
    "B": "8",
    "g": "9", "q": "9",
}

PAGE_WORD = r"(?:PAGE|PAG|PG|P)"
PAGE_LINE_RE = re.compile(
    r"^(?:%s\s*N?[°O]?\s*[:.]?\s*)?([0-9A-Za-z|!]{1,3})\s*(?:(?:/|SUR)\s*([0-9A-Za-z|!]{1,3}))?$" % PAGE_WORD
)
PAGE_LINE_STRICT_RE = re.compile(
    r"^(?:%s\s*N?[°O]?\s*[:.]?\s*)([0-9A-Za-z|!]{1,3})\s*(?:(?:/|SUR)\s*([0-9A-Za-z|!]{1,3}))?$" % PAGE_WORD
)
BARE_NUMBER_RE = re.compile(r"^[\(\[]?\s*([0-9]{1,3})\s*[\)\]]?$")

COVER_KEYS_LATIN = (
    "REPUBLIQUE ALGERIENNE",
    "MINISTERE DE LA SANTE",
    "DIRECTION GENERALE DE LA SANTE",
    "DIRECTION GENERALE DE LA PREVENTION",
    "DIRECTION DE LA SANTE",
    "DIRECTION DE LA PREVENTION",
    "SECRETARIAT GENERAL",
)
COVER_KEYS_ARABIC = ("الجمهورية الجزائرية", "وزارة الصحة", "المديرية العامة")

DOC_KEYS_LATIN = ("INSTRUCTION N", "NOTE N", "CIRCULAIRE N", "ARRETE N", "DECISION N", "INSTRUCTION N°")
DOC_KEYS_ARABIC = ("تعليمة رقم", "ليمة رقم", "منشور رقم", "قرار رقم", "مقرر رقم")

CLOSING_KEYS_LATIN = ("LE DIRECTEUR", "DIRECTEUR GENERAL", "LE SECRETAIRE GENERAL", "AMICALEMENT")
CLOSING_KEYS_ARABIC = ("المدير العام", "الوزير", "مدير الصحة")

ANNEX_HEAD_RE = re.compile(r"^([A-Z]{4,7})\s*N?[°O]?\s*[:\-–.]?\s*(\d{1,2})\b")
ANNEX_WORD = "ANNEXE"
FICHE_HEAD_RE = re.compile(r"^([A-Z]{4,6})\s*(?:N[°O]?|NO|NUMERO)?\s*[:\-–.]?\s*(\d{1,2})\b")
FICHE_WORD = "FICHE"
ARABIC_ANNEX_RE = re.compile(r"الملحق\s*(?:رقم\s*)?([0-9\u0660-\u0669]{1,2})")

STEP_LATIN_RE = re.compile(
    r"^\s*(?:ETAPE|ETAPES|PHASE|PHASES)\s*[:\.\-N°O]*\s*(\d{1,2})\b"
)
STEP_ARABIC_RE = re.compile(r"(?:المرحلة|الخطوة|المحطة)\s*(?:رقم\s*)?([0-9\u0660-\u0669]{1,2})")

SECTION_LINE_RE = re.compile(r"^(\d{1,2})\.(\d{1,2})\b")

TERMINAL_PUNCTUATION = ".!?:;\u2026"
WHITESPACE_RE = re.compile(r"[ \t\u00a0]+")


def normalize_line(text: str) -> str:
    return WHITESPACE_RE.sub(" ", (text or "").replace("\u00ad", "")).strip()


def fold(text: str) -> str:
    """Majuscules sans accents (comparaison des mots-clés latins)."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(char for char in decomposed if not unicodedata.combining(char)).upper()


def to_int(token: str) -> int | None:
    digits: list[str] = []
    for char in token:
        if char.isdigit() and char.isascii():
            digits.append(char)
        elif char in ARABIC_DIGITS:
            digits.append(str(ARABIC_DIGITS.index(char)))
        elif char in PERSIAN_DIGITS:
            digits.append(str(PERSIAN_DIGITS.index(char)))
        else:
            return None
    if not digits:
        return None
    try:
        return int("".join(digits))
    except ValueError:
        return None


def fuzzy_int(token: str) -> int | None:
    """Lit un nombre en tolérant les confusions de l'OCR (I→1, S→5, B→8…)."""
    if not token:
        return None
    cleaned = "".join(DIGIT_CONFUSIONS.get(char, char) for char in token)
    if not cleaned.isdigit():
        return None
    try:
        value = int(cleaned)
    except ValueError:
        return None
    return value if 0 < value < 1000 else None


def similar(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


@dataclass
class Signals:
    """Indices extraits du contenu d'une image."""

    page_number: int | None = None
    page_total: int | None = None
    page_zone: str = ""
    page_confidence: int = 0
    is_cover: bool = False
    cover_score: int = 0
    is_signature: bool = False
    annex_no: int | None = None
    annex_suite: bool = False
    fiche_no: int | None = None
    section_first: float | None = None
    step_number: int | None = None
    open_end: bool = False
    open_start: bool = False
    letters: int = 0
    words: int = 0
    title: str = ""
    preview: str = ""
    engine: str = ""
    rotated: int = 0
    error: str = ""

    def to_dict(self) -> dict:
        return self.__dict__.copy()

    @classmethod
    def from_dict(cls, data: dict) -> "Signals":
        signals = cls()
        for key, value in data.items():
            if hasattr(signals, key):
                setattr(signals, key, value)
        return signals


def _content_lines(result: OcrResult) -> list[OcrLine]:
    return [line for line in result.lines if line.text and len(normalize_line(line.text)) >= 2]


def detect_page_number(result: OcrResult) -> tuple[int | None, int | None, str, int]:
    """Repère le numéro de page imprimé dans le bas de la page.

    Gère ``3``, ``Page 3``, ``Page 3/6``, ``page S / 6`` (confusions OCR).
    """
    if not result.lines or result.height <= 0:
        return None, None, "", 0

    height = float(result.height)
    width = float(max(result.width, 1))
    best: tuple[int, int, int | None, str] | None = None

    for line in result.lines:
        text = normalize_line(line.text)
        if not text or len(text) > 14:
            continue
        y_ratio = line.y_center / height
        if y_ratio < 0.85:
            continue  # numéro de page = pied de page uniquement

        folded = fold(text)
        number: int | None = None
        total: int | None = None
        weight = 4

        strict = PAGE_LINE_STRICT_RE.match(folded)
        if strict:
            number = fuzzy_int(strict.group(1))
            total = fuzzy_int(strict.group(2) or "") if strict.group(2) else None
            weight = 6
        else:
            bare = BARE_NUMBER_RE.match(folded)
            if bare and len(bare.group(1)) <= 3:
                candidate = to_int(bare.group(1))
                if candidate:
                    number = candidate
                    weight = 5
            else:
                loose = PAGE_LINE_RE.match(folded)
                if loose and len(loose.group(1)) >= 2:
                    number = fuzzy_int(loose.group(1))
                    total = fuzzy_int(loose.group(2) or "") if loose.group(2) else None
                    weight = 3

        if number is None:
            continue

        x_ratio = line.x_center / width
        if not (-0.02 <= x_ratio <= 1.05):
            continue
        if 0.25 <= x_ratio <= 0.75:
            weight += 1
        if total and 1 <= total <= 400:
            weight += 1

        if best is None or weight > best[0]:
            best = (weight, number, total, "bas de page")

    if best is None:
        return None, None, "", 0
    return best[1], best[2], best[3], best[0]


def detect_cover(result: OcrResult) -> tuple[bool, int]:
    """Page de garde : en-tête officiel dans le haut de la page."""
    if not result.lines or result.height <= 0:
        return False, 0

    height = float(result.height)
    latin_hits = 0
    arabic_hits = 0
    doc_hits = 0
    for line in result.lines:
        text = normalize_line(line.text)
        if not text:
            continue
        if line.y_center / height > 0.55:
            continue
        folded = fold(text)
        if any(key in folded for key in COVER_KEYS_LATIN):
            latin_hits += 1
        if any(key in text for key in COVER_KEYS_ARABIC):
            arabic_hits += 1
        if any(key in folded for key in DOC_KEYS_LATIN) or any(key in text for key in DOC_KEYS_ARABIC):
            doc_hits += 1

    score = min(latin_hits, 3) + min(arabic_hits, 2) + min(doc_hits, 1)
    return score >= 2, score


def detect_closing(result: OcrResult) -> bool:
    for line in result.lines:
        text = normalize_line(line.text)
        if len(text) < 4:
            continue
        folded = fold(text)
        if any(key in folded for key in CLOSING_KEYS_LATIN):
            return True
        if any(key in text for key in CLOSING_KEYS_ARABIC):
            return True
    return False


def detect_annex(result: OcrResult) -> tuple[int | None, bool]:
    """Numéro d'annexe en tête de page (« ANNEXE 2 », « ANNO(E 1 », « الملحق 3 »).

    Tolère les erreurs d'OCR courantes (ANNO(E, ANEXE, ANNEXE2…).
    """
    if not result.lines or result.height <= 0:
        return None, False

    height = float(result.height)
    for line in result.lines[:6]:
        text = normalize_line(line.text)
        if not text or line.y_center / height > 0.34:
            continue
        folded = fold(text)
        suite = "SUITE" in folded

        arabic = ARABIC_ANNEX_RE.search(text)
        if arabic:
            value = to_int(arabic.group(1))
            if value:
                return value, suite

        head = ANNEX_HEAD_RE.match(folded)
        if head and similar(head.group(1), ANNEX_WORD) >= 0.7:
            value = to_int(head.group(2))
            if value:
                return value, suite

        first_token = re.split(r"[\s:]+", folded)[0] if folded else ""
        word = re.sub(r"[^A-Z]", "", first_token)[:8]
        if len(word) >= 4 and similar(word, ANNEX_WORD) >= 0.68:
            for token in re.findall(r"\d{1,3}", folded):
                value = to_int(token)
                if value and 1 <= value <= 30:
                    return value, suite
    return None, False


def detect_fiche(result: OcrResult) -> int | None:
    if not result.lines or result.height <= 0:
        return None

    height = float(result.height)
    for line in result.lines[:6]:
        text = normalize_line(line.text)
        if not text or line.y_center / height > 0.32:
            continue
        folded = fold(text)
        head = FICHE_HEAD_RE.match(folded)
        if head and similar(head.group(1), FICHE_WORD) >= 0.72:
            value = to_int(head.group(2))
            if value:
                return value
    return None


def detect_step_number(result: OcrResult) -> int | None:
    for line in result.lines:
        text = normalize_line(line.text)
        if len(text) < 3:
            continue
        folded = fold(text)
        match = STEP_LATIN_RE.match(folded)
        if match:
            value = to_int(match.group(1))
            if value:
                return value
        match = STEP_ARABIC_RE.search(text)
        if match:
            value = to_int(match.group(1))
            if value:
                return value
    return None


def detect_sections(result: OcrResult) -> tuple[float | None, float | None]:
    """Plus petite et plus grande sous-section numérotée (« 3.1 », « 4.2 »)."""
    if not result.lines or result.height <= 0:
        return None, None

    height = float(result.height)
    values: list[float] = []
    for line in result.lines:
        text = normalize_line(line.text)
        if not text or len(text) < 8:
            continue
        if line.y_center / height > 0.92:
            continue
        match = SECTION_LINE_RE.match(text)
        if not match:
            continue
        rest = text[match.end():].strip()
        if not rest or not (rest[0].isupper() or "\u0600" <= rest[0] <= "\u06ff"):
            continue
        major, minor = int(match.group(1)), int(match.group(2))
        if 0 < major <= 30 and 0 <= minor <= 30:
            values.append(major + minor / 100.0)

    if not values:
        return None, None
    return min(values), max(values)


def _strip_page_number_line(lines: list[OcrLine], result: OcrResult) -> list[OcrLine]:
    kept: list[OcrLine] = []
    height = float(max(result.height, 1))
    for line in lines:
        text = normalize_line(line.text)
        ratio = line.y_center / height
        if len(text) <= 14 and ratio >= 0.85:
            folded = fold(text)
            if PAGE_LINE_RE.match(folded) or BARE_NUMBER_RE.match(folded):
                continue
        kept.append(line)
    return kept


def analyze(path: Path, result: OcrResult) -> Signals:
    """Construit les indices d'ordonnancement d'une image."""
    signals = Signals(engine=result.engine, rotated=result.rotated, error=result.error)
    signals.letters = result.letters
    signals.words = result.word_count

    lines = _content_lines(result)
    if not lines:
        return signals

    page_number, page_total, zone, confidence = detect_page_number(result)
    signals.page_number = page_number
    signals.page_total = page_total
    signals.page_zone = zone
    signals.page_confidence = confidence

    cover, cover_score = detect_cover(result)
    signals.cover_score = cover_score
    signals.is_cover = cover and (page_number in (None, 1))

    signals.is_signature = detect_closing(result) and not signals.is_cover
    signals.annex_no, signals.annex_suite = detect_annex(result)
    signals.fiche_no = detect_fiche(result)
    signals.step_number = detect_step_number(result)
    signals.section_first, signals.section_last = detect_sections(result)

    body = _strip_page_number_line(lines, result)
    if body:
        first = normalize_line(body[0].text)
        last = normalize_line(body[-1].text)
        if first and first[0].isalpha():
            signals.open_start = first[0].islower()
        if last:
            signals.open_end = last[-1] not in TERMINAL_PUNCTUATION and last[-1].isalnum()

    for line in lines:
        text = normalize_line(line.text)
        if len(text) >= 8:
            signals.title = text
            break

    flat = " ".join(normalize_line(line.text) for line in lines)
    signals.preview = flat[:320]
    return signals
