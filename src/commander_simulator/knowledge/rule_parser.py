"""Parse a local Wizards Comprehensive Rules TXT document.

The returned data is storage-agnostic: no network, persistence, or rule
interpretation. Rule identifiers are canonical (no terminating punctuation)
and are distinct from their physical line numbers.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from pathlib import Path


_HEADER = re.compile(
    r"^(?P<id>[1-9]\d{2}\.\d+[a-z]*|[1-9]\d{2}(?=\.)|[1-9](?=\.))(?:\.)?(?=\s|$)"
    r"\s*(?P<text>.*)$"
)
_DATE = re.compile(
    r"^These rules are effective as of\s+([A-Za-z]+\s+\d{1,2},\s+\d{4})\."
    r"\s*$",
    re.IGNORECASE | re.MULTILINE,
)
_DETAIL = re.compile(r"(?<![\w.])([1-9]\d{2}\.\d+[a-z]*)(?![\w]|\.\d)")
_RANGE = re.compile(
    r"(?<![\w.])(?P<start>[1-9]\d{2}\.\d+[a-z]*)\s*[\u2013\u2014-]\s*"
    r"(?P<end>[1-9]\d{2}\.\d+[a-z]*|\d+[a-z]*|[a-z]+)(?!\w)"
)
_EXPLICIT = re.compile(
    r"\b(?:rules?|sections?)\s+"
    r"((?:[1-9]\d{2}(?:\.\d+[a-z]*)?|[1-9])"
    r"(?:\s*(?:,\s*(?:and\s+|or\s+)?|and\s+|or\s+)"
    r"(?:[1-9]\d{2}(?:\.\d+[a-z]*)?|[1-9]))*)(?!\w)",
    re.IGNORECASE,
)
_ID = re.compile(r"(?<![\w.])([1-9]\d{2}(?:\.\d+[a-z]*)?|[1-9])(?!\w|\.\d)")
_SUBRULE_SUFFIX = re.compile(r"[a-z]+$")


def _parent_and_kind(rule_id: str) -> tuple[str | None, str]:
    if len(rule_id) == 1:
        return None, "chapter"
    if "." not in rule_id:
        return rule_id[0], "section"
    if _SUBRULE_SUFFIX.search(rule_id):
        return _SUBRULE_SUFFIX.sub("", rule_id), "subrule"
    return rule_id.split(".", 1)[0], "rule"


def _effective_date(text: str) -> str:
    matches = _DATE.findall(text)
    if not matches:
        # Permit fixtures and future documents which supply ISO dates.
        iso = re.search(
            r"^These rules are effective as of\s+(\d{4}-\d{2}-\d{2})\.?\s*$",
            text, re.IGNORECASE | re.MULTILINE,
        )
        if iso:
            return date.fromisoformat(iso.group(1)).isoformat()
        raise ValueError("Comprehensive Rules effective date not found")
    dates = {datetime.strptime(value, "%B %d, %Y").date().isoformat() for value in matches}
    if len(dates) != 1:
        raise ValueError("Conflicting Comprehensive Rules effective dates")
    return dates.pop()


def _body_bounds(lines: list[str]) -> tuple[int, int, int]:
    """Return actual rules start, glossary start, and credits/EOF positions."""
    # The official TXT repeats all major headers in its table of contents.
    # Look for an exact repetition of its first heading, rather than simply
    # dropping the first occurrence of every ID (which masks malformed data).
    toc = next((i for i, line in enumerate(lines) if line.strip() == "Contents"), None)
    search_from = toc + 1 if toc is not None else 0
    headings = [
        i for i in range(search_from, len(lines)) if _HEADER.match(lines[i].strip())
    ]
    if not headings:
        raise ValueError("No numbered Comprehensive Rules content")
    start = headings[0]
    if toc is not None:
        repeated = next((i for i in headings[1:] if lines[i].strip() == lines[start].strip()), None)
        if repeated is not None:
            start = repeated
        else:
            # Older/reduced exports may have an abbreviated Contents list.
            # Locate the numbered part immediately preceding the first rule.
            first_detail = next((i for i in headings
                                 if "." in _HEADER.match(lines[i].strip()).group("id")), None)
            if first_detail is not None:
                chapter_heading = next(
                    (i for i in reversed(headings)
                     if i < first_detail and len(_HEADER.match(lines[i].strip()).group("id")) == 1),
                    None,
                )
                if chapter_heading is not None:
                    start = chapter_heading
    glossary = next((i for i in range(start + 1, len(lines)) if lines[i].strip() == "Glossary"), len(lines))
    credits = next((i for i in range(glossary + 1, len(lines)) if lines[i].strip() == "Credits"), len(lines))
    return start, glossary, credits


def _parse_rules(lines: list[str]) -> list[dict]:
    rules: list[dict] = []
    seen: set[str] = set()
    current_id: str | None = None
    content: list[str] = []

    def finish() -> None:
        if current_id is None:
            return
        parent, kind = _parent_and_kind(current_id)
        rules.append({
            "rule_id": current_id,
            "text": "\n".join(content).strip(),
            "parent_id": parent,
            "kind": kind,
        })

    for line in lines:
        match = _HEADER.match(line.strip())
        if match:
            finish()
            current_id = match.group("id")
            if current_id in seen:
                raise ValueError(f"Duplicate rule identifier in body: {current_id}")
            seen.add(current_id)
            content = [match.group("text")]
        elif current_id is not None:
            # Preserve multiline examples, numbered lists within definitions,
            # and paragraph boundaries, but trim the edges of each physical line.
            content.append(line.strip())
    finish()
    if not rules:
        raise ValueError("No Comprehensive Rules body entries")
    return rules


def _range_end(start: str, end: str) -> str:
    if "." in end:
        return end
    if end.isalpha():
        return _SUBRULE_SUFFIX.sub("", start) + end
    # 119.7–8 means 119.7 through 119.8, not a reference to chapter 8.
    return start.split(".", 1)[0] + "." + end


def _range_members(start: str, end: str, ordered_ids: list[str], positions: dict[str, int]) -> list[str]:
    if start not in positions or end not in positions:
        return [item for item in (start, end) if item in positions]
    start_parent, start_kind = _parent_and_kind(start)
    end_parent, end_kind = _parent_and_kind(end)
    left, right = positions[start], positions[end]
    if start_parent != end_parent or start_kind != end_kind or left > right:
        return [start, end]
    return [
        rule_id for rule_id in ordered_ids[left:right + 1]
        if _parent_and_kind(rule_id) == (start_parent, start_kind)
    ]


def _references(rules: list[dict]) -> list[tuple[str, str]]:
    ordered_ids = [rule["rule_id"] for rule in rules]
    positions = {rule_id: i for i, rule_id in enumerate(ordered_ids)}
    pairs: list[tuple[str, str]] = []
    for rule in rules:
        source = rule["rule_id"]
        text = rule["text"]
        matches = {match.group(1) for match in _DETAIL.finditer(text)}
        for match in _EXPLICIT.finditer(text):
            # Mask abbreviations in ranges so the endpoint of 119.7–8 does
            # not falsely become a reference to chapter 8.
            matches.update(fragment.group(1) for fragment in _ID.finditer(match.group(1)))
        for match in _RANGE.finditer(text):
            start = match.group("start")
            end = _range_end(start, match.group("end"))
            matches.update(_range_members(start, end, ordered_ids, positions))
        # Exclude invalid identifiers and self-links. The source text retains
        # unresolved references (e.g. genuine source-document typos).
        targets = sorted((item for item in matches if item in positions and item != source),
                         key=positions.__getitem__)
        pairs.extend((source, target) for target in targets)
    return pairs


def _parse_glossary(lines: list[str]) -> list[dict]:
    glossary: list[dict] = []
    block: list[str] = []
    seen: set[str] = set()

    def finish() -> None:
        if not block:
            return
        if len(block) < 2:
            raise ValueError(f"Glossary entry without definition: {block[0]!r}")
        term = block[0]
        if term in seen:
            raise ValueError(f"Duplicate glossary term: {term!r}")
        seen.add(term)
        glossary.append({"term": term, "definition": "\n".join(block[1:])})

    for raw in lines:
        line = raw.strip()
        if line:
            block.append(line)
        elif block:
            finish()
            block.clear()
    finish()
    return glossary


def parse_rulebook(path: str | Path) -> dict:
    """Parse a CR TXT snapshot and return rules, exact references, and glossary.

    Supports UTF-8 with or without a BOM, CRLF/LF, and official blank-separated
    glossary entries. Chapter and section headings are retained for navigation.
    References point only to identifiers present in this same snapshot.
    """
    text = Path(path).read_text(encoding="utf-8-sig")
    lines = text.splitlines()
    start, glossary_start, credits = _body_bounds(lines)
    rules = _parse_rules(lines[start:glossary_start])
    glossary = _parse_glossary(lines[glossary_start + 1:credits])
    return {
        "effective_date": _effective_date(text),
        "rules": rules,
        "references": _references(rules),
        "glossary": glossary,
    }
