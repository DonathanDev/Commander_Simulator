"""Offline Scryfall bulk import and card-specific ruling review.

This adapter consumes user-provided oracle_cards and rulings JSON arrays.
It never executes oracle text, downloads artwork, or promotes card coverage.
No network request is made while building a cache or running simulations.
"""
from collections import defaultdict
from dataclasses import dataclass, asdict
from datetime import date
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile

from .cards import CardCatalog, CardDefinition, Coverage
from .deck import parse_deck

CARD_TYPES = frozenset({"Artifact", "Battle", "Creature", "Enchantment", "Instant",
                        "Kindred", "Land", "Planeswalker", "Sorcery", "Tribal",
                        "Conspiracy", "Plane", "Phenomenon", "Scheme", "Vanguard", "Dungeon"})
SUPERTYPES = frozenset({"Basic", "Legendary", "Ongoing", "Snow", "World"})

def _digest(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def _read_array(path: Path) -> list:
    with path.open(encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError(f"{path.name} must contain a Scryfall bulk JSON array")
    return data

def _name(value: str) -> str:
    return " ".join(value.split()).casefold()

@dataclass(frozen=True)
class Ruling:
    oracle_id: str
    source: str
    published_at: str
    comment: str

    def __post_init__(self):
        if not all(isinstance(x, str) and x.strip()
                   for x in (self.oracle_id, self.source, self.published_at, self.comment)):
            raise ValueError("Ruling requires Oracle ID, source, date and comment")
        date.fromisoformat(self.published_at)

def _types(line: str) -> tuple[str, ...]:
    return tuple(t for t in line.split(" — ", 1)[0].split() if t in CARD_TYPES)

def _supertypes(line: str) -> tuple[str, ...]:
    return tuple(t for t in line.split(" — ", 1)[0].split() if t in SUPERTYPES)

def _subtypes(line: str) -> tuple[str, ...]:
    suffix = line.partition(" — ")[2]
    if not suffix:
        return ()
    if "Plane" in _types(line):
        # A plane's subtype is its entire location, including spaces.
        return (suffix,)
    # Time Lord is a single creature subtype, unlike the adjoining
    # words in an ordinary list such as Human Wizard.
    words = suffix.split()
    result = []
    i = 0
    while i < len(words):
        if words[i:i+2] == ["Time", "Lord"]:
            result.append("Time Lord")
            i += 2
        else:
            result.append(words[i])
            i += 1
    return tuple(result)

def _face(card: dict) -> dict:
    keys = ("name", "mana_cost", "type_line", "oracle_text",
            "power", "toughness", "loyalty", "defense", "colors", "color_indicator")
    return {key: card[key] for key in keys if key in card}

def _record(card: dict, rulings: list[Ruling]) -> dict:
    keys = ("oracle_id", "id", "name", "layout", "mana_cost", "cmc", "type_line",
            "oracle_text", "color_identity", "colors", "keywords", "legalities",
            "rulings_uri", "scryfall_uri", "power", "toughness", "loyalty", "defense")
    record = {key: card[key] for key in keys if key in card}
    record["card_faces"] = [_face(face) for face in card.get("card_faces", [])]
    record["coverage"] = Coverage.METADATA_ONLY.value
    record["rulings"] = [asdict(r) for r in sorted(set(rulings),
                        key=lambda r: (r.published_at, r.source, r.comment))]
    return record

def build_cache(cards_path: Path, rulings_path: Path, names: tuple[str, ...],
                *, cards_revision: str = "", rulings_revision: str = "") -> dict:
    """Join requested logical names to every matching ruling by Oracle ID.

    Name collisions are reported, not guessed. Full multiface names are
    preserved; no implicit face-name substitution. Unknown requested names
    remain visible in the cache.
    """
    targets = {_name(n): n for n in sorted(set(names))}
    matched = defaultdict(dict)
    for card in _read_array(cards_path):
        if not isinstance(card, dict) or not isinstance(card.get("name"), str):
            raise ValueError("Malformed card record")
        k = _name(card["name"])
        if k not in targets:
            continue
        oracle_id = card.get("oracle_id")
        if not isinstance(oracle_id, str) or not oracle_id:
            raise ValueError(f"Missing Oracle ID for {card['name']}")
        existing = matched[k].get(oracle_id)
        # If an all-printings export is accidentally supplied, select a
        # deterministic representative of the same Oracle ID.
        if existing is None or str(card.get("id", "")) < str(existing.get("id", "")):
            matched[k][oracle_id] = card
    selected = {k: next(iter(v.values())) for k, v in matched.items() if len(v) == 1}
    wanted = {card["oracle_id"] for card in selected.values()}
    grouped = defaultdict(list)
    for raw in _read_array(rulings_path):
        if not isinstance(raw, dict) or not isinstance(raw.get("oracle_id"), str):
            raise ValueError("Malformed ruling record")
        if raw["oracle_id"] in wanted:
            grouped[raw["oracle_id"]].append(Ruling(raw["oracle_id"], raw["source"],
                                                  raw["published_at"], raw["comment"]))
    hashes = {"oracle_cards_sha256": _digest(cards_path), "rulings_sha256": _digest(rulings_path)}
    revision = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
    return {"schema_version": 1, "provider": "scryfall",
            "source_revision": revision,
            "sources": {**hashes, "oracle_cards_revision": cards_revision,
                        "rulings_revision": rulings_revision,
                        "oracle_cards_file": cards_path.name, "rulings_file": rulings_path.name},
            "cards": [_record(c, grouped[c["oracle_id"]]) for _, c in sorted(selected.items())],
            "missing": sorted(targets[k] for k in targets if k not in matched),
            "ambiguous": {targets[k]: sorted(v) for k, v in sorted(matched.items()) if len(v) > 1}}

def write_cache(cache: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         delete=False) as f:
            temp = Path(f.name)
            json.dump(cache, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)

class EvidenceCatalog:
    def __init__(self, cache: dict):
        if cache.get("schema_version") != 1 or cache.get("provider") != "scryfall":
            raise ValueError("Unsupported evidence cache")
        self.cache = cache
        self._records = {_name(c["name"]): c for c in cache["cards"]}
        if len(self._records) != len(cache["cards"]):
            raise ValueError("Duplicate logical names in cache")

    @classmethod
    def from_file(cls, path: Path) -> "EvidenceCatalog":
        return cls(json.loads(path.read_text(encoding="utf-8")))

    def metadata_catalog(self) -> CardCatalog:
        cards = []
        for record in self._records.values():
            # For multiface records, preserve the full name but use the
            # front face for this deliberately limited metadata adapter.
            # All faces are available unmodified in the evidence cache.
            face = record["card_faces"][0] if record["card_faces"] else record
            type_line = face.get("type_line", "")
            types = _types(type_line)
            if not types:
                raise ValueError(f"Unsupported metadata type: {record['name']}")
            cards.append(CardDefinition(record["oracle_id"], record["name"],
                         face.get("mana_cost") or None, types,
                         tuple(record.get("color_identity", [])), (),
                         self.cache["source_revision"], Coverage.METADATA_ONLY,
                         colors=tuple(face.get("colors", [])),
                         subtypes=_subtypes(type_line), supertypes=_supertypes(type_line),
                         power=face.get("power"), toughness=face.get("toughness"),
                         layout=record.get("layout", "normal")))
        return CardCatalog(tuple(cards), review_provider=self.review)

    def review(self, names: tuple[str, ...], question: str = "") -> dict:
        """Return evidence for a human/model review; no rules adjudication."""
        records, missing = [], []
        for name in dict.fromkeys(names):
            record = self._records.get(_name(name))
            if record is None:
                missing.append(name)
            else:
                records.append(record)
        return {"schema_version": 1, "status": "review_required",
                "question": question, "source_revision": self.cache["source_revision"],
                "cards": records, "missing": missing,
                "ambiguous_imports": self.cache.get("ambiguous", {}),
                "limitations": [
                    "Rulings are reference data, not executable effects.",
                    "An empty ruling list means no matching entry in this imported snapshot, not a rule guarantee.",
                    "Card-specific rulings do not replace the comprehensive rules or tested interaction behavior.",
                    "No automatic model adjudication or simulation state change is performed."
                ]}

def main():
    parser = argparse.ArgumentParser(description="Offline card and ruling evidence")
    sub = parser.add_subparsers(dest="command", required=True)
    ingest = sub.add_parser("import")
    ingest.add_argument("--deck", type=Path, required=True)
    ingest.add_argument("--cards", type=Path, required=True)
    ingest.add_argument("--rulings", type=Path, required=True)
    ingest.add_argument("--output", type=Path, required=True)
    ingest.add_argument("--cards-revision", default="")
    ingest.add_argument("--rulings-revision", default="")
    review = sub.add_parser("review")
    review.add_argument("--cache", type=Path, required=True)
    review.add_argument("--question", default="")
    review.add_argument("names", nargs="+")
    args = parser.parse_args()
    try:
        if args.command == "import":
            deck = parse_deck(args.deck.read_text(encoding="utf-8"))
            cache = build_cache(args.cards, args.rulings,
                                deck.main + deck.commanders + deck.candidates,
                                cards_revision=args.cards_revision,
                                rulings_revision=args.rulings_revision)
            write_cache(cache, args.output)
            print(json.dumps({"card_count": len(cache["cards"]),
                              "ruling_count": sum(len(c["rulings"]) for c in cache["cards"]),
                              "missing": cache["missing"], "ambiguous": cache["ambiguous"],
                              "revision": cache["source_revision"]}, indent=2))
        else:
            print(json.dumps(EvidenceCatalog.from_file(args.cache).review(
                tuple(args.names), args.question), ensure_ascii=False, indent=2))
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.error(str(exc))

if __name__ == "__main__":
    main()
