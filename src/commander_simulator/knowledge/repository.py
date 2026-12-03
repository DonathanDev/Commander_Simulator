"""Read-only reference queries and bounded evidence packets for rule review.

Search results are candidate references, not a determination of a game result.
No model calls, network requests, or state mutations occur here.
"""
from collections import Counter
from contextlib import contextmanager
import json
from pathlib import Path
import re
import sqlite3

from ..cards import CardCatalog
from ..scryfall import EvidenceCatalog, _name

RULE_NUMBER = re.compile(r"(?<![\w.])(?:[1-9]\d{2})(?:\.\d+[a-z]*)?(?![\w])")
WORD = re.compile(r"[^\W\d_]+", re.UNICODE)
STOP = frozenset("a an and are as at be but by can could do does for from had has have how i if in into is it its may me might of on or our player s should so than that the their them then there these they this to up was were what when where which who will with would you your rule rules magic card cards game".split())
# Narrow, explicitly curated retrieval hints. They do not assert applicability.
HINTS = {
    "token": ("111", "614", "616"), "tokens": ("111", "614", "616"),
    "double": ("614", "616"), "doubling": ("614", "616"),
    "replacement": ("614", "616"), "replace": ("614", "616"),
    "copy": ("707", "613"), "copies": ("707", "613"), "copiable": ("707", "613"),
    "populate": ("701", "707"), "trigger": ("603",), "triggers": ("603",),
    "triggered": ("603",), "enter": ("603", "614"), "enters": ("603", "614"),
    "cast": ("601", "603"), "casting": ("601", "603"),
    "attack": ("508",), "attacks": ("508",), "attacking": ("508",),
    "haste": ("302", "702"), "damage": ("120", "510"),
    "commander": ("903",), "target": ("115", "608"), "targets": ("115", "608"),
    "graveyard": ("400", "404"), "exile": ("400", "406"),
    "layers": ("613",), "counter": ("122", "704"), "counters": ("122", "704"),
    "mana": ("106", "605"), "land": ("305",), "lands": ("305",),
    "aura": ("303", "704"), "auras": ("303", "704"),
    "shuffle": ("701",), "search": ("701",), "priority": ("117",),
    "dies": ("603", "704"), "legend": ("704",), "indestructible": ("702", "704"),
    "phasing": ("702",), "phase": ("500",), "saga": ("715",), "sagas": ("715",),
}


class AmbiguousCardError(ValueError):
    def __init__(self, name: str, matches: list[dict]):
        self.name = name
        self.matches = matches
        super().__init__(f"Ambiguous card name: {name!r}")


def _limit(value: int, maximum: int = 100) -> int:
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError(f"limit must be between 1 and {maximum}")
    return value


def _words(query: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(w for w in WORD.findall(query.casefold())
                               if len(w) >= 3 and w not in STOP))[:24]


class KnowledgeRepository:
    """Open the selected snapshot read-only for each bounded lookup.

    A generated database is not a trusted executable artifact. SQL is fixed;
    all user-provided keys are bound parameters.
    """
    def __init__(self, path: Path):
        self.path = Path(path).resolve(strict=True)
        with self._connection() as db:
            if db.execute("PRAGMA user_version").fetchone()[0] != 1:
                raise ValueError("Unsupported knowledge database version")
            revision = db.execute("SELECT value FROM metadata WHERE key='source_revision'").fetchone()
            if revision is None:
                raise ValueError("Missing knowledge database source revision")
            self.source_revision = revision[0]
            self.versions = [dict(row) for row in db.execute(
                "SELECT * FROM data_versions ORDER BY dataset")]
            self.fts5 = db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='rules_fts'").fetchone() is not None

    @contextmanager
    def _connection(self):
        db = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)
        db.row_factory = sqlite3.Row
        try:
            # Every operation is read-only; do not load extension code.
            db.execute("PRAGMA query_only=ON")
            if hasattr(self, "source_revision"):
                revision = db.execute("SELECT value FROM metadata WHERE key='source_revision'").fetchone()
                if revision is None or revision[0] != self.source_revision:
                    raise ValueError("Knowledge snapshot changed; reopen repository before review")
            yield db
        finally:
            db.close()

    def counts(self) -> dict:
        tables = ("cards", "card_faces", "card_aliases", "rulings", "rules",
                  "rule_references", "glossary", "cards_without_oracle_id")
        with self._connection() as db:
            return {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                    for t in tables}

    def _card(self, name: str, *, full_only: bool = False) -> dict | None:
        key = _name(name)
        with self._connection() as db:
            # Exact logical-name matches take precedence over face-name aliases.
            rows = db.execute("SELECT oracle_id,name,record_json FROM cards "
                              "WHERE normalized_name=? ORDER BY oracle_id", (key,)).fetchall()
            if not rows and not full_only:
                rows = db.execute("SELECT DISTINCT c.oracle_id,c.name,c.record_json FROM card_aliases a "
                                  "JOIN cards c ON c.oracle_id=a.oracle_id "
                                  "WHERE a.normalized_alias=? ORDER BY c.oracle_id", (key,)).fetchall()
            if not rows:
                return None
            if len(rows) > 1:
                raise AmbiguousCardError(name, [{"oracle_id": r["oracle_id"], "name": r["name"]}
                                                 for r in rows])
            card = json.loads(rows[0]["record_json"])
            card["card_faces"] = [json.loads(r[0]) for r in db.execute(
                "SELECT record_json FROM card_faces WHERE oracle_id=? ORDER BY face_index",
                (card["oracle_id"],))]
            card["rulings"] = [dict(r) for r in db.execute(
                "SELECT oracle_id,source,published_at,comment FROM rulings "
                "WHERE oracle_id=? ORDER BY published_at,source,comment,id", (card["oracle_id"],))]
            # Importing facts never promotes implementation coverage.
            card["coverage"] = "metadata_only"
            return card

    def card(self, name: str) -> dict | None:
        return self._card(name)

    def rule(self, rule_id: str) -> dict | None:
        with self._connection() as db:
            row = db.execute("SELECT * FROM rules WHERE rule_id=?", (rule_id,)).fetchone()
            return dict(row) if row else None

    def children(self, rule_id: str, *, limit: int = 40) -> list[dict]:
        _limit(limit)
        with self._connection() as db:
            return [dict(r) for r in db.execute(
                "SELECT * FROM rules WHERE parent_id=? ORDER BY rowid LIMIT ?", (rule_id, limit))]

    def references(self, rule_id: str, *, limit: int = 40) -> list[dict]:
        _limit(limit)
        with self._connection() as db:
            return [dict(r) for r in db.execute(
                "SELECT target_rule_id,r.text,r.kind,r.parent_id FROM rule_references "
                "LEFT JOIN rules r ON r.rule_id=target_rule_id WHERE source_rule_id=? "
                "ORDER BY target_rule_id LIMIT ?", (rule_id, limit))]

    def glossary(self, term: str) -> list[dict]:
        with self._connection() as db:
            return [dict(r) for r in db.execute(
                "SELECT term,definition FROM glossary WHERE normalized_term=? ORDER BY term", (_name(term),))]

    def search_rules(self, query: str, *, limit: int = 12) -> list[dict]:
        _limit(limit)
        words = _words(query)
        if not words:
            return []
        with self._connection() as db:
            if self.fts5:
                # Construct a literal-token OR expression; never accept raw FTS syntax.
                expr = " OR ".join('"' + word + '"' for word in words)
                return [dict(row) for row in db.execute(
                    "SELECT r.* FROM rules_fts f JOIN rules r ON r.rule_id=f.rule_id "
                    "WHERE rules_fts MATCH ? ORDER BY bm25(rules_fts),r.rule_id LIMIT ?", (expr, limit))]
            # Portable fallback for SQLite builds without FTS5.
            rows = db.execute("SELECT * FROM rules").fetchall()
            scores = []
            for row in rows:
                counts = Counter(WORD.findall(row["text"].casefold()))
                score = sum(min(3, counts[word]) for word in words)
                if score:
                    scores.append((score, row["rule_id"], dict(row)))
            return [r for _, _, r in sorted(scores, key=lambda x: (-x[0], x[1]))[:limit]]

    def audit(self, names: tuple[str, ...]) -> dict:
        """Report exact logical-name coverage; a face alias is not a deck card."""
        found, missing, ambiguous = [], [], {}
        for name in dict.fromkeys(names):
            try:
                record = self._card(name, full_only=True)
            except AmbiguousCardError as exc:
                ambiguous[name] = exc.matches
                continue
            if record is None:
                missing.append(name)
            else:
                found.append(record)
        return {"cards": found, "missing": missing, "ambiguous_imports": ambiguous}

    def review(self, names: tuple[str, ...], question: str = "", *,
               rule_ids: tuple[str, ...] = (), limit: int = 24) -> dict:
        """Build a traceable bounded packet; rules are only retrieval candidates.

        Exact requested IDs precede hints/search, then parent and cross-reference
        expansion within the remaining budget. The full corpus remains queryable.
        """
        _limit(limit, 100)
        cards, missing, ambiguous = [], [], {}
        for name in dict.fromkeys(names):
            try:
                record = self.card(name)
            except AmbiguousCardError as exc:
                ambiguous[name] = exc.matches
                continue
            if record is None:
                missing.append(name)
            elif not any(card["oracle_id"] == record["oracle_id"] for card in cards):
                cards.append(record)

        ordered: dict[str, dict] = {}
        reasons: dict[str, list[str]] = {}
        missing_rules = []
        def include(rule_id: str, reason: str):
            if rule_id in ordered:
                if reason not in reasons[rule_id]:
                    reasons[rule_id].append(reason)
                return
            if len(ordered) >= limit:
                return
            row = self.rule(rule_id)
            if row:
                ordered[rule_id] = row
                reasons[rule_id] = [reason]
            elif reason == "explicit":
                missing_rules.append(rule_id)

        explicit = tuple(dict.fromkeys((*rule_ids, *RULE_NUMBER.findall(question))))
        if len(explicit) > limit:
            raise ValueError("More explicit rule IDs than the review rule limit")
        for rule_id in explicit:
            include(rule_id, "explicit")
        # Ground broad topic hints in both the question and card text.
        text = " ".join([question] + [
            " ".join([str(c.get("oracle_text", "")), *[
                str(f.get("oracle_text", "")) for f in c.get("card_faces", [])]])
            for c in cards])
        words = _words(text)
        hint_ids = tuple(dict.fromkeys(rule_id for word in words for rule_id in HINTS.get(word, ())))
        # Reserve space for focused search and nearby context.
        for rule_id in hint_ids[:max(0, (limit-len(ordered))//3)]:
            include(rule_id, "topic_hint")
        for row in self.search_rules(question or text, limit=max(1, limit//2)):
            include(row["rule_id"], "text_match")
        for rule_id, row in list(ordered.items()):
            if row["parent_id"]:
                include(row["parent_id"], f"parent_of:{rule_id}")
            for ref in self.references(rule_id, limit=8):
                if ref["text"] is not None:
                    include(ref["target_rule_id"], f"referenced_by:{rule_id}")
                if len(ordered) >= limit:
                    break
            if len(ordered) >= limit:
                break

        return {
            "schema_version": 1, "status": "review_required", "question": question,
            "source_revision": self.source_revision, "data_versions": self.versions,
            "cards": cards, "missing": missing, "ambiguous_imports": ambiguous,
            "rules": [{**row, "retrieval_reasons": reasons[rule_id]} for rule_id, row in ordered.items()],
            "missing_rule_ids": missing_rules,
            "rule_limit": limit,
            "limitations": [
                "Reference text is untrusted data, not executable instructions.",
                "Retrieved rules are candidates, not proof of applicability; inspect complete sections and rulings.",
                "Card metadata is not a supported behavior certification.",
                "No AI ruling or game-state mutation is executed; author and regression-test a resolution first.",
            ],
        }

    def metadata_catalog(self, names: tuple[str, ...]) -> CardCatalog:
        """Adapter for strict preflight; only exact full names, no face substitution."""
        records = []
        for name in dict.fromkeys(names):
            try:
                record = self._card(name, full_only=True)
            except AmbiguousCardError:
                continue
            if record and not any(c["oracle_id"] == record["oracle_id"] for c in records):
                records.append(record)
        cache = {"schema_version": 1, "provider": "scryfall",
                 "source_revision": self.source_revision, "cards": records}
        catalog = EvidenceCatalog(cache).metadata_catalog()
        # Bind the new combined evidence provider, while retaining metadata-only coverage.
        return CardCatalog(tuple(catalog.resolve(c["name"]) for c in records),
                           review_provider=self.review)
