"""Build an offline facts database from local Scryfall and rulebook snapshots.

Only a temporary SQLite file is modified until every dataset has parsed and
the database passes a consistency check. Artwork and unrelated printing data
are omitted. Importing facts never grants executable behavior coverage.
"""
from __future__ import annotations

from datetime import date, datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile

from ..scryfall import _name, _record
from .rule_parser import parse_rulebook


SCHEMA_VERSION = 1
_MAX_RECORD_CHARS = 16 * 1024 * 1024
_CHUNK_CHARS = 64 * 1024

_SCHEMA = """
CREATE TABLE cards (
    oracle_id TEXT PRIMARY KEY, name TEXT NOT NULL,
    normalized_name TEXT NOT NULL, record_json TEXT NOT NULL
);
CREATE TABLE card_faces (
    oracle_id TEXT NOT NULL REFERENCES cards(oracle_id),
    face_index INTEGER NOT NULL, name TEXT NOT NULL,
    normalized_name TEXT NOT NULL, record_json TEXT NOT NULL,
    PRIMARY KEY (oracle_id, face_index)
);
CREATE TABLE card_aliases (
    alias TEXT NOT NULL, normalized_alias TEXT NOT NULL,
    oracle_id TEXT NOT NULL REFERENCES cards(oracle_id), kind TEXT NOT NULL,
    PRIMARY KEY (normalized_alias, oracle_id, kind)
);
CREATE TABLE cards_without_oracle_id (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, record_json TEXT NOT NULL
);
CREATE TABLE rulings (
    id INTEGER PRIMARY KEY, oracle_id TEXT, source TEXT NOT NULL,
    published_at TEXT NOT NULL, comment TEXT NOT NULL, record_json TEXT NOT NULL
);
CREATE TABLE rules (
    rule_id TEXT PRIMARY KEY, text TEXT NOT NULL, parent_id TEXT, kind TEXT NOT NULL
);
CREATE TABLE rule_references (
    source_rule_id TEXT NOT NULL, target_rule_id TEXT NOT NULL,
    PRIMARY KEY (source_rule_id, target_rule_id)
);
CREATE TABLE glossary (
    term TEXT PRIMARY KEY, normalized_term TEXT NOT NULL, definition TEXT NOT NULL
);
CREATE TABLE data_versions (
    dataset TEXT PRIMARY KEY, filename TEXT NOT NULL, sha256 TEXT NOT NULL,
    effective_date TEXT, record_count INTEGER NOT NULL
);
CREATE TABLE metadata (
    key TEXT PRIMARY KEY, value TEXT NOT NULL
);
"""

_INDEXES = """
CREATE INDEX cards_by_name ON cards(normalized_name);
CREATE INDEX faces_by_name ON card_faces(normalized_name);
CREATE INDEX rulings_by_oracle ON rulings(oracle_id,published_at,source,id);
CREATE INDEX rules_by_parent ON rules(parent_id);
CREATE INDEX references_by_target ON rule_references(target_rule_id);
CREATE INDEX glossary_by_name ON glossary(normalized_term);
"""


def _dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _snapshot_date(path: Path) -> str | None:
    # Scryfall bulk filenames carry a timestamp; absence is not inferred from
    # the printing release dates or local file modification time.
    match = re.search(r"-([0-9]{8})(?:[0-9]{6})?$", path.stem)
    if match:
        try:
            return datetime.strptime(match.group(1), "%Y%m%d").date().isoformat()
        except ValueError:
            pass
    return None


def _array_records(handle):
    """Stream a JSON array with a bounded record buffer, not json.load()."""
    decoder = json.JSONDecoder()
    buffer = ""
    offset = 0
    eof = False

    def refill():
        nonlocal buffer, offset, eof
        if offset:
            buffer = buffer[offset:]
            offset = 0
        chunk = handle.read(_CHUNK_CHARS)
        if not chunk:
            eof = True
        buffer += chunk

    def peek():
        nonlocal offset
        while True:
            while offset < len(buffer) and buffer[offset] in " \r\n\t":
                offset += 1
            if offset < len(buffer):
                return buffer[offset]
            if eof:
                return ""
            refill()

    if peek() != "[":
        raise ValueError("Expected JSON array")
    offset += 1
    if peek() == "]":
        offset += 1
    else:
        while True:
            # A value in this dataset must be an object. Reject other JSON
            # values upfront (which also avoids partial number decoding).
            if peek() != "{":
                raise ValueError("Expected JSON object in array")
            # Drop whitespace and prior records before extending this one.
            buffer = buffer[offset:]
            offset = 0
            while True:
                try:
                    value, end = decoder.raw_decode(buffer, offset)
                    break
                except json.JSONDecodeError as exc:
                    if eof or len(buffer) - offset > _MAX_RECORD_CHARS:
                        raise ValueError("Malformed or oversized JSON array record") from exc
                    refill()
            offset = end
            yield value
            separator = peek()
            if separator == "]":
                offset += 1
                break
            if separator != ",":
                raise ValueError("Expected comma or closing bracket in JSON array")
            offset += 1
    if peek():
        raise ValueError("Unexpected trailing content after JSON array")


def iter_json_records(path: str | Path):
    """Read NDJSON/JSONL or a legacy JSON array; each item is a JSON object."""
    path = Path(path)
    with path.open(encoding="utf-8-sig") as handle:
        while True:
            first = handle.read(1)
            if not first or not first.isspace():
                break
        if not first:
            raise ValueError(f"{path.name}: empty JSON dataset")
        handle.seek(0)
        if first == "[":
            try:
                yield from _array_records(handle)
            except ValueError as exc:
                raise ValueError(f"{path.name}: {exc}") from exc
        else:
            for line_number, line in enumerate(handle, 1):
                if not line.strip():
                    continue
                try:
                    value = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"{path.name}:{line_number}: malformed JSONL") from exc
                if not isinstance(value, dict):
                    raise ValueError(f"{path.name}:{line_number}: expected JSON object")
                yield value


iter_records = iter_json_records


def _required_text(row: dict, key: str, *, allow_blank: bool = False) -> str:
    value = row.get(key)
    if not isinstance(value, str) or (not allow_blank and not value.strip()):
        raise ValueError(f"Invalid or missing {key}")
    return value


def _oracle_id(row: dict) -> str | None:
    value = row.get("oracle_id")
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if not isinstance(value, str):
        raise ValueError("Invalid oracle_id")
    return value


def _card_records(db, path, summary):
    for ordinal, raw in enumerate(iter_json_records(path), 1):
        try:
            name = _required_text(raw, "name")
            oracle_id = _oracle_id(raw)
            faces = raw.get("card_faces", [])
            if not isinstance(faces, list) or any(not isinstance(face, dict) for face in faces):
                raise ValueError("Invalid card_faces")
            for face in faces:
                _required_text(face, "name")
            record = _record(raw, [])
            encoded = _dump(record)
            summary["cards_read"] += 1
            if oracle_id is None:
                # Store but exclude from Oracle-ID lookup; never substitute a
                # printing ID or guessed identifier.
                db.execute("INSERT INTO cards_without_oracle_id(name,record_json) VALUES (?,?)",
                           (name, encoded))
                summary["cards_missing_oracle_id"] += 1
                continue
            inserted = db.execute("INSERT OR IGNORE INTO cards VALUES (?,?,?,?)",
                                  (oracle_id, name, _name(name), encoded))
            if inserted.rowcount == 0:
                summary["cards_duplicate_oracle_id"] += 1
                old_json = db.execute("SELECT record_json FROM cards WHERE oracle_id=?",
                                      (oracle_id,)).fetchone()[0]
                old = json.loads(old_json)
                # Deterministic representative for accidental all-printings
                # input. JSON is a tie-break if the printing IDs are equal.
                if (str(record.get("id", "")), encoded) < (str(old.get("id", "")), old_json):
                    db.execute("UPDATE cards SET name=?,normalized_name=?,record_json=? WHERE oracle_id=?",
                               (name, _name(name), encoded, oracle_id))
        except (KeyError, ValueError, TypeError) as exc:
            raise ValueError(f"{path.name}: card record {ordinal}: {exc}") from exc

    # Populate aliases/faces only after selecting canonical representatives.
    for oracle_id, name, encoded in db.execute("SELECT oracle_id,name,record_json FROM cards ORDER BY oracle_id"):
        db.execute("INSERT INTO card_aliases VALUES (?,?,?,?)", (name, _name(name), oracle_id, "full"))
        for index, face in enumerate(json.loads(encoded)["card_faces"]):
            face_name = face["name"]
            key = _name(face_name)
            db.execute("INSERT INTO card_faces VALUES (?,?,?,?,?)",
                       (oracle_id, index, face_name, key, _dump(face)))
            db.execute("INSERT OR IGNORE INTO card_aliases VALUES (?,?,?,?)",
                       (face_name, key, oracle_id, "face"))


def _ruling_records(db, path, summary):
    for ordinal, raw in enumerate(iter_json_records(path), 1):
        try:
            oracle_id = _oracle_id(raw)
            source = _required_text(raw, "source")
            published = _required_text(raw, "published_at")
            date.fromisoformat(published)
            comment = _required_text(raw, "comment", allow_blank=True)
            summary["rulings_read"] += 1
            if not comment.strip():
                summary["blank_ruling_comments"] += 1
            # All rows are retained, including duplicate and orphan
            # observations. In particular a missing Oracle ID is SQL NULL.
            db.execute("INSERT INTO rulings(oracle_id,source,published_at,comment,record_json) VALUES (?,?,?,?,?)",
                       (oracle_id, source, published, comment, _dump(raw)))
        except (KeyError, ValueError, TypeError) as exc:
            raise ValueError(f"{path.name}: ruling record {ordinal}: {exc}") from exc


def _import_rules(db, parsed):
    db.executemany("INSERT INTO rules VALUES (?,?,?,?)", (
        (r["rule_id"], r["text"], r["parent_id"], r["kind"]) for r in parsed["rules"]
    ))
    db.executemany("INSERT OR IGNORE INTO rule_references VALUES (?,?)", parsed["references"])
    db.executemany("INSERT INTO glossary VALUES (?,?,?)", (
        (g["term"], _name(g["term"]), g["definition"]) for g in parsed["glossary"]
    ))


def _add_fts(db) -> bool:
    try:
        db.execute("CREATE VIRTUAL TABLE rules_fts USING fts5(rule_id UNINDEXED,text)")
    except sqlite3.OperationalError as exc:
        if "no such module: fts5" in str(exc).lower():
            return False
        raise
    db.execute("CREATE VIRTUAL TABLE cards_fts USING fts5(oracle_id UNINDEXED,name,oracle_text)")
    db.execute("INSERT INTO rules_fts SELECT rule_id,text FROM rules")

    def records():
        for oracle_id, name, encoded in db.execute("SELECT oracle_id,name,record_json FROM cards"):
            card = json.loads(encoded)
            text = [card.get("oracle_text"), *(face.get("oracle_text") for face in card["card_faces"])]
            yield oracle_id, name, "\n".join(t for t in text if isinstance(t, str))

    db.executemany("INSERT INTO cards_fts VALUES (?,?,?)", records())
    return True


def _count(db, table):
    return db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def build_database(cards_path: str | Path, rulings_path: str | Path,
                   rules_path: str | Path, output_path: str | Path) -> dict:
    """Atomically build and replace a complete offline SQLite facts snapshot."""
    cards_path, rulings_path, rules_path, output_path = map(
        Path, (cards_path, rulings_path, rules_path, output_path)
    )
    if output_path.resolve() in {p.resolve() for p in (cards_path, rulings_path, rules_path)}:
        raise ValueError("Output database must not replace an input dataset")
    inputs = {
        "oracle_cards": (cards_path, _snapshot_date(cards_path)),
        "rulings": (rulings_path, _snapshot_date(rulings_path)),
        "comprehensive_rules": (rules_path, None),
    }
    versions = {key: {"filename": path.name, "sha256": _digest(path), "effective_date": effective}
                for key, (path, effective) in inputs.items()}
    parsed = parse_rulebook(rules_path)
    versions["comprehensive_rules"]["effective_date"] = parsed["effective_date"]
    revision = hashlib.sha256(_dump({key: v["sha256"] for key, v in versions.items()}).encode()).hexdigest()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    summary = {"cards_read": 0, "cards_missing_oracle_id": 0, "cards_duplicate_oracle_id": 0,
               "rulings_read": 0, "blank_ruling_comments": 0}
    try:
        with tempfile.NamedTemporaryFile(prefix=output_path.name + ".", suffix=".tmp",
                                         dir=output_path.parent, delete=False) as handle:
            temp = Path(handle.name)
        db = sqlite3.connect(temp)
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.executescript(_SCHEMA)
            db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            with db:
                _card_records(db, cards_path, summary)
                _ruling_records(db, rulings_path, summary)
                _import_rules(db, parsed)
                for statement in _INDEXES.split(";"):
                    if statement.strip():
                        db.execute(statement)
                fts5 = _add_fts(db)
                for key, table in (("cards", "cards"), ("card_faces", "card_faces"),
                                   ("aliases", "card_aliases"), ("rulings", "rulings"),
                                   ("rules", "rules"), ("rule_references", "rule_references"),
                                   ("glossary", "glossary")):
                    summary[key] = _count(db, table)
                summary["orphan_rulings"] = db.execute(
                    "SELECT COUNT(*) FROM rulings r LEFT JOIN cards c ON r.oracle_id=c.oracle_id "
                    "WHERE c.oracle_id IS NULL"
                ).fetchone()[0]
                for key, count in (("oracle_cards", summary["cards_read"]),
                                   ("rulings", summary["rulings_read"]),
                                   ("comprehensive_rules", summary["rules"])):
                    version = versions[key]
                    version["record_count"] = count
                    db.execute("INSERT INTO data_versions VALUES (?,?,?,?,?)",
                               (key, version["filename"], version["sha256"], version["effective_date"], count))
                summary.update(fts5=fts5, source_revision=revision, data_versions=versions)
                db.executemany("INSERT INTO metadata VALUES (?,?)",
                               (("source_revision", revision), ("schema_version", str(SCHEMA_VERSION)),
                                ("import_summary", _dump(summary))))
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("SQLite integrity check failed")
            if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ValueError("SQLite foreign key check failed")
        finally:
            db.close()
        # Verify sources remained stable during the import. Never publish a
        # database labeled with a digest for a changed source snapshot.
        if any(_digest(path) != versions[key]["sha256"] for key, (path, _) in inputs.items()):
            raise ValueError("Input dataset changed during import")
        os.replace(temp, output_path)
        return summary
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
