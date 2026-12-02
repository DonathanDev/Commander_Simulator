"""Command-line tools for building and querying a local reference snapshot."""
import argparse
import json
from pathlib import Path
import sqlite3

from .importer import build_database
from .repository import KnowledgeRepository
from ..deck import parse_deck


def main():
    parser = argparse.ArgumentParser(description="Local MTG rules and card evidence")
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build", help="Import three source files into a new SQLite snapshot")
    for name in ("cards", "rulings", "rules", "database"):
        build.add_argument("--" + name, type=Path, required=True)
    for command in ("stats", "card", "rule", "glossary", "search", "review", "audit"):
        sub = commands.add_parser(command)
        sub.add_argument("--database", type=Path, required=True)
        if command == "card":
            sub.add_argument("name")
        elif command == "rule":
            sub.add_argument("rule_id")
            sub.add_argument("--children", action="store_true")
            sub.add_argument("--references", action="store_true")
        elif command == "glossary":
            sub.add_argument("term")
        elif command == "search":
            sub.add_argument("query")
            sub.add_argument("--limit", type=int, default=12)
        elif command == "review":
            sub.add_argument("names", nargs="+")
            sub.add_argument("--question", default="")
            sub.add_argument("--rule", dest="rule_ids", action="append", default=[])
            sub.add_argument("--limit", type=int, default=24)
        elif command == "audit":
            sub.add_argument("--deck", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "build":
            result = build_database(args.cards, args.rulings, args.rules, args.database)
        else:
            repo = KnowledgeRepository(args.database)
            if args.command == "stats":
                result = {"source_revision": repo.source_revision, "data_versions": repo.versions,
                          "counts": repo.counts(), "fts5": repo.fts5}
            elif args.command == "card":
                result = repo.card(args.name)
            elif args.command == "rule":
                result = {"rule": repo.rule(args.rule_id)}
                if args.children:
                    result["children"] = repo.children(args.rule_id)
                if args.references:
                    result["references"] = repo.references(args.rule_id)
            elif args.command == "glossary":
                result = repo.glossary(args.term)
            elif args.command == "search":
                result = repo.search_rules(args.query, limit=args.limit)
            elif args.command == "review":
                result = repo.review(tuple(args.names), args.question,
                                     rule_ids=tuple(args.rule_ids), limit=args.limit)
            else:
                deck = parse_deck(args.deck.read_text(encoding="utf-8"))
                names = tuple(dict.fromkeys(deck.commanders + deck.main + deck.candidates))
                packet = repo.audit(names)
                result = {
                    "source_revision": repo.source_revision, "deck_digest": deck.digest(),
                    "main": len(deck.main), "commanders": len(deck.commanders),
                    "candidates": len(deck.candidates), "unique_names": len(names),
                    "metadata_found": len(packet["cards"]),
                    "rulings_found": sum(len(c["rulings"]) for c in packet["cards"]),
                    "missing": packet["missing"], "ambiguous": packet["ambiguous_imports"],
                    "coverage": {c["name"]: c["coverage"] for c in packet["cards"]},
                    "note": "Metadata coverage only; no executable behavior or legality certification.",
                }
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
