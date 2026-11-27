"""Reconstitution de l'ordre logique des pages d'une instruction.

Priorité absolue au contenu des images :

1. numéros de page imprimés (« 3 », « Page 3/6 ») — indice le plus fiable ;
2. structure du document : annexes numérotées, fiches, page de garde ;
3. numéros de sous-sections (« 3.2 ») et continuité des phrases ;
4. en dernier recours seulement, l'ordre des noms de fichiers (signalé).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .analysis import Signals
from .images import natural_key
from .models import PageItem


@dataclass
class OrderOutcome:
    items: list[PageItem]
    confidence: str
    ambiguous: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _link_score(previous: Signals, following: Signals) -> int:
    """Force du lien « cette page vient juste après la précédente »."""
    score = 0
    if previous.open_end and following.open_start:
        score += 8
    elif previous.open_end:
        score += 2
    elif following.open_start:
        score += 1
    if previous.step_number and following.step_number == previous.step_number + 1:
        score += 3
    if (
        previous.section_last is not None
        and following.section_first is not None
        and following.section_first >= previous.section_last
    ):
        score += 2
    if following.is_cover:
        score -= 8
    if previous.is_signature:
        score -= 8
    return score


def _chain_order(items: list[PageItem]) -> tuple[list[PageItem], int]:
    """Meilleure suite possible au sens des liens de continuité."""
    if len(items) <= 1:
        return list(items), 0

    count = len(items)
    best_path: list[int] = []
    best_score = float("-inf")

    for start in range(count):
        path = [start]
        remaining = set(range(count)) - {start}
        score = 0
        while remaining:
            last = path[-1]
            nxt = max(
                remaining,
                key=lambda index: (_link_score(items[last].signals, items[index].signals), -index),
            )
            score += _link_score(items[last].signals, items[nxt].signals)
            path.append(nxt)
            remaining.remove(nxt)
        if items[path[0]].signals.is_cover:
            score += 5
        if items[path[-1]].signals.is_signature:
            score += 5
        if score > best_score:
            best_score, best_path = score, path

    return [items[index] for index in best_path], int(best_score)


def _placement_score(ordered: list[PageItem], position: int, item: PageItem) -> int:
    """Pertinence d'une insertion à ``position`` dans la séquence courante."""
    previous = ordered[position - 1] if position > 0 else None
    following = ordered[position] if position < len(ordered) else None
    score = 0

    previous_number = previous.signals.page_number if previous else None
    following_number = following.signals.page_number if following else None

    if previous_number and following_number and following_number - previous_number == 2:
        score += 8  # comble exactement un trou de numérotation
    if previous_number and previous_number < (item.signals.page_number or 0) < (following_number or 10**6):
        score += 3

    if previous and previous.signals.open_end and item.signals.open_start:
        score += 5
    if item.signals.open_end and following and following.signals.open_start:
        score += 5

    if item.signals.section_first is not None:
        if previous and previous.signals.section_last is not None:
            if previous.signals.section_last <= item.signals.section_first:
                score += 2
        if following and following.signals.section_first is not None:
            if item.signals.section_first <= following.signals.section_first:
                score += 2

    if item.signals.annex_no is not None:
        if previous and previous.signals.annex_no == item.signals.annex_no:
            score += 4
        if following and following.signals.annex_no == item.signals.annex_no:
            score += 4
        if following is None:
            score += 1

    if item.signals.is_cover and position == 0:
        score += 9
    if following and following.signals.is_cover and not item.signals.is_cover:
        score -= 8
    if position == 0 and not item.signals.is_cover and following_number:
        score -= 4
    if item.signals.is_signature and position == len(ordered):
        score += 4
    return score


def _describe(signals: Signals) -> str:
    if signals.page_number:
        extra = f" / {signals.page_total}" if signals.page_total else ""
        return f"Numéro de page {signals.page_number}{extra} lu dans l'image"
    if signals.is_cover:
        return "Page de garde (en-tête officiel détecté)"
    if signals.annex_no is not None:
        suite = " (suite)" if signals.annex_suite else ""
        return f"Annexe {signals.annex_no}{suite} identifiée dans l'image"
    if signals.fiche_no is not None:
        return f"Fiche n° {signals.fiche_no} identifiée dans l'image"
    if signals.section_first is not None:
        return f"Sous-section {signals.section_first:.2f} repérée dans l'image"
    if signals.is_signature:
        return "Page de clôture / signature"
    return ""


def _fill_numbered_gaps(
    anchors: list[PageItem],
    leftovers: list[PageItem],
    ambiguous: list[str],
) -> list[PageItem]:
    """Place les pages sans numéro uniquement dans les trous de numérotation.

    Une page non numérotée qui ne comble pas un trou est ajoutée à la fin :
    elle ne doit jamais s'intercaler entre deux pages numérotées connues.
    """
    numbers = [item.signals.page_number or 0 for item in anchors]
    gaps: list[dict] = []
    for position in range(len(anchors) + 1):
        left = numbers[position - 1] if position > 0 else 0
        right = numbers[position] if position < len(anchors) else None
        capacity = max((right - left - 1), 0) if right is not None else 0
        gaps.append({"position": position, "capacity": capacity, "assigned": []})

    covers = [item for item in leftovers if item.signals.is_cover]
    rest = [item for item in leftovers if not item.signals.is_cover]
    rest, _ = _chain_order(rest) if len(rest) > 1 else (rest, 0)

    for item in covers:
        first = anchors[0] if anchors else None
        if first is None or (first.signals.page_number or 0) > 1:
            gaps[0]["assigned"].append(item)
            item.reason = "Page de garde (en-tête officiel détecté)"
        else:
            item.warning = "Page de garde placée en tête (une page 1 numérotée existe)"
            gaps[0]["assigned"].append(item)
            ambiguous.append(item.name)

    extra: list[PageItem] = []
    for item in rest:
        candidates = [gap for gap in gaps if len(gap["assigned"]) < gap["capacity"]]
        if not candidates:
            extra.append(item)
            continue

        def affinity(gap: dict) -> tuple[int, int]:
            position = gap["position"]
            previous = anchors[position - 1] if position > 0 else None
            following = anchors[position] if position < len(anchors) else None
            score = 0
            if previous and previous.signals.open_end and item.signals.open_start:
                score += 3
            if item.signals.open_end and following and following.signals.open_start:
                score += 3
            if item.signals.annex_no is not None and following and following.signals.annex_no == item.signals.annex_no:
                score += 4
            return (score, -gap["capacity"])

        best = max(candidates, key=affinity)
        best["assigned"].append(item)
        item.reason = "Insérée dans le trou de numérotation correspondant"

    for item in extra:
        item.reason = item.reason or (
            _describe(item.signals)
            if item.signals.annex_no is not None or item.signals.fiche_no is not None
            else "Ajoutée en fin de document (aucun numéro de page)"
        )
        item.warning = "Ordre à vérifier : aucun numéro de page"
        ambiguous.append(item.name)

    for gap in gaps:
        if len(gap["assigned"]) > 1:
            for item in gap["assigned"]:
                item.warning = "Position exacte à vérifier dans le trou de numérotation"
                ambiguous.append(item.name)

    ordered: list[PageItem] = []
    for gap in gaps:
        ordered.extend(gap["assigned"])
        if gap["position"] < len(anchors):
            ordered.append(anchors[gap["position"]])
    ordered.extend(extra)
    return ordered


def _order_by_pages(
    items: list[PageItem],
    credible: list[PageItem],
    ambiguous: list[str],
    notes: list[str],
) -> tuple[list[PageItem], str]:
    anchors = sorted(credible, key=lambda item: (item.signals.page_number, natural_key(item.name)))
    leftovers = [item for item in items if item not in credible]
    leftovers.sort(key=lambda item: (0 if item.signals.is_cover else 1, natural_key(item.name)))

    ordered = _fill_numbered_gaps(anchors, leftovers, ambiguous)

    for item in ordered:
        described = _describe(item.signals)
        if described:
            item.reason = item.reason or described

    numbers = sorted(item.signals.page_number for item in credible)
    all_numbered = len(credible) == len(items)
    consecutive = all(b == a + 1 for a, b in zip(numbers, numbers[1:]))

    if all_numbered:
        confidence = "élevée"
        if numbers and numbers[0] != 1:
            notes.append("Numérotation incomplète : la page 1 est probablement absente du dossier.")
        if not consecutive:
            notes.append("La séquence des numéros de page présente des trous.")
    elif len(credible) / len(items) >= 0.6 and len(ambiguous) <= 2:
        confidence = "moyenne"
    else:
        confidence = "moyenne" if len(credible) / len(items) >= 0.4 else "faible"
        notes.append(
            f"{len(credible)} image(s) sur {len(items)} portent un numéro de page ; "
            "les autres ont été intercalées d'après leur contenu."
        )

    ignored = [item for item in items if item.signals.page_number and item not in credible]
    if ignored:
        notes.append(
            "Numéros de page incohérents ignorés : "
            + ", ".join(f"{item.name} ({item.signals.page_number})" for item in ignored)
        )
    return ordered, confidence


def _order_by_structure(
    items: list[PageItem],
    ambiguous: list[str],
    notes: list[str],
) -> tuple[list[PageItem], str]:
    """Ordre fondé sur la structure : lettre, annexes numérotées, fiches."""
    cover_pages = [item for item in items if item.signals.is_cover]
    cover = cover_pages[0] if cover_pages else None
    anchors = [cover] if cover else []

    annex_groups: dict[int, list[PageItem]] = {}
    fiche_groups: dict[int, list[PageItem]] = {}
    section_pages: dict[int, list[PageItem]] = {}
    letter: list[PageItem] = []

    for item in items:
        if item in anchors:
            continue
        signals = item.signals
        if signals.annex_no is not None:
            annex_groups.setdefault(int(signals.annex_no), []).append(item)
        elif signals.fiche_no is not None:
            fiche_groups.setdefault(int(signals.fiche_no), []).append(item)
        elif signals.section_first is not None:
            section_pages.setdefault(int(signals.section_first), []).append(item)
        else:
            letter.append(item)

    letter_sorted, letter_score = _chain_order(letter)
    for item in letter_sorted:
        item.reason = item.reason or _describe(item.signals) or "Corps de l'instruction"
    ordered: list[PageItem] = list(anchors) + letter_sorted

    orphan_sections: dict[int, list[PageItem]] = dict(section_pages)
    annex_count = 0
    for number in sorted(annex_groups):
        header_pages, _ = _chain_order(annex_groups[number])
        attached = orphan_sections.pop(number, [])
        attached.sort(key=lambda item: (item.signals.section_first or 0.0, natural_key(item.name)))
        group = header_pages + attached

        for index, item in enumerate(group):
            if item in header_pages:
                item.reason = f"Annexe {number}" + (" (suite)" if item.signals.annex_suite else "")
            else:
                item.reason = f"Suite de l'annexe {number}"
            if len(group) > 1 and index > 0:
                item.warning = item.warning or "Ordre à l'intérieur de l'annexe à vérifier"
                ambiguous.append(item.name)
        ordered.extend(group)
        annex_count += len(group)

    for major in sorted(orphan_sections):
        group = sorted(
            orphan_sections[major],
            key=lambda item: (item.signals.section_first or 0.0, natural_key(item.name)),
        )
        for item in group:
            item.reason = item.reason or _describe(item.signals)
            item.warning = item.warning or "Section sans annexe identifiée"
            ambiguous.append(item.name)
        ordered.extend(group)

    for number in sorted(fiche_groups):
        group, _ = _chain_order(fiche_groups[number])
        for index, item in enumerate(group):
            item.reason = f"Fiche n° {number}"
            if index > 0:
                item.warning = item.warning or "Ordre à l'intérieur de la fiche à vérifier"
                ambiguous.append(item.name)
        ordered.extend(group)

    unmarked = [item for item in letter_sorted if not _describe(item.signals)]
    for item in unmarked:
        item.warning = item.warning or "Ordre estimé par continuité du texte"
        ambiguous.append(item.name)

    has_annex = bool(annex_groups)
    has_fiche = bool(fiche_groups)
    if has_annex or has_fiche:
        notes.append(
            "Ordre reconstitué à partir de la structure du document "
            f"({annex_count} page(s) d'annexe"
            + (f", {sum(len(g) for g in fiche_groups.values())} fiche(s)" if has_fiche else "")
            + ")."
        )

    confidence = "moyenne" if (letter_score > 0 or has_annex or has_fiche) else "faible"
    if len(unmarked) > len(items) / 2:
        confidence = "faible"
    return ordered, confidence


def deduce_order(entries: list[tuple[Path, Signals]]) -> OrderOutcome:
    """Ordonne les images d'un sous-dossier."""
    items = [PageItem(path=path, signals=signals) for path, signals in entries]
    items.sort(key=lambda item: natural_key(item.name))

    ambiguous: list[str] = []
    notes: list[str] = []

    if not items:
        return OrderOutcome([], "faible", [], ["Aucune image"])

    if len(items) == 1:
        item = items[0]
        item.order = 1
        item.reason = _describe(item.signals) or "Unique image du sous-dossier"
        confidence = "élevée" if item.signals.letters else "moyenne"
        return OrderOutcome(items, confidence, [], [])

    numbered = [item for item in items if item.signals.page_number]
    limit = len(items) + 3
    totals = {item.signals.page_total for item in numbered if item.signals.page_total}
    if totals:
        limit = max(limit, max(totals))
    credible = [item for item in numbered if 1 <= (item.signals.page_number or 0) <= limit]
    numbers = [item.signals.page_number for item in credible]
    unique_numbers = len(set(numbers)) == len(numbers)

    structural = any(
        item.signals.annex_no is not None or item.signals.fiche_no is not None for item in items
    )

    if len(credible) >= 2 and unique_numbers and len(credible) >= 0.34 * len(items):
        ordered, confidence = _order_by_pages(items, credible, ambiguous, notes)
    elif structural:
        ordered, confidence = _order_by_structure(items, ambiguous, notes)
    elif any(item.signals.page_number for item in items) and unique_numbers:
        ordered, confidence = _order_by_pages(items, credible, ambiguous, notes)
    else:
        ordered, score = _chain_order(items)
        average = score / max(len(items), 1)

        for index, item in enumerate(ordered):
            signals = item.signals
            described = _describe(signals)
            if described:
                item.reason = described
            elif index > 0 and ordered[index - 1].signals.open_end and signals.open_start:
                item.reason = "Suite directe du texte de la page précédente"
            elif index < len(ordered) - 1 and signals.open_end and ordered[index + 1].signals.open_start:
                item.reason = "Texte se poursuivant sur la page suivante"
            elif signals.letters == 0:
                item.reason = "Ordre des noms de fichiers (aucun texte détecté)"
                item.warning = "Aucun texte détecté par l'OCR"
            else:
                item.reason = "Ordre des noms de fichiers (aucun indice visuel)"
                item.warning = "Aucun indice d'ordre dans l'image"

        if average >= 4:
            confidence = "moyenne"
            ambiguous.extend(item.name for item in ordered if item.warning)
        else:
            confidence = "faible"
            ambiguous = [item.name for item in ordered]
            notes.append(
                "Aucun indice d'ordre exploitable : l'ordre des noms de fichiers a été conservé."
            )

    seen: set[str] = set()
    for index, item in enumerate(ordered, start=1):
        item.order = index
        if not item.reason:
            item.reason = _describe(item.signals) or "Ordre déduit"
        if item.warning:
            ambiguous.append(item.name)

    unique_ambiguous = []
    for name in ambiguous:
        if name not in seen:
            seen.add(name)
            unique_ambiguous.append(name)

    return OrderOutcome(ordered, confidence, unique_ambiguous, notes)
