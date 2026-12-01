"""Immutable text imports and count checks (not comprehensive legality)."""
from dataclasses import dataclass
import hashlib
import json
import re

@dataclass(frozen=True)
class Deck:
    main: tuple[str, ...]
    commanders: tuple[str, ...]
    candidates: tuple[str, ...]

    def validate(self) -> None:
        if len(self.commanders) != 1:
            raise ValueError("M0 supports exactly one explicitly identified commander")
        if len(self.main) != 99:
            raise ValueError(f"Expected 99 main cards, got {len(self.main)}")
        if self.commanders[0] in self.main:
            raise ValueError("Commander is also in the main deck")

    def digest(self) -> str:
        payload = json.dumps([self.main, self.commanders, self.candidates],
                             ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(payload.encode()).hexdigest()

    def swap(self, remove: str, add: str) -> "Deck":
        if remove not in self.main or add not in self.candidates:
            raise ValueError("Swap requires a main card and a candidate")
        main = list(self.main)
        main[main.index(remove)] = add
        candidates = list(self.candidates)
        candidates[candidates.index(add)] = remove
        result = Deck(tuple(main), self.commanders, tuple(candidates))
        result.validate()
        return result

def parse_deck(text: str) -> Deck:
    sections = {"main": [], "commanders": [], "candidates": []}
    headers = {"mainboard": "main", "main deck": "main", "deck": "main",
               "commander": "commanders", "commanders": "commanders",
               "sideboard": "candidates", "maybeboard": "candidates"}
    section = "main"
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        header = line.rstrip(":").casefold()
        if header in headers:
            section = headers[header]
            continue
        match = re.fullmatch(r"(\d+)\s+(.+)", line)
        if not match:
            raise ValueError(f"Line {number}: expected quantity and card name")
        quantity, name = int(match[1]), match[2].strip()
        name = re.sub(r"\s+\([A-Za-z0-9]+\)\s+[A-Za-z0-9★-]+(?:\s+\*[^*]+\*)?\s*$", "", name)
        if not 1 <= quantity <= 100 or not name:
            raise ValueError(f"Line {number}: invalid quantity/name")
        sections[section].extend([name] * quantity)
    deck = Deck(*(tuple(sections[key]) for key in ("main", "commanders", "candidates")))
    deck.validate()
    return deck
