"""A read-only index of a catalogue seed: the kind and the name of every top-level document.

The kind is the seed collection's name without its plural `s` (`participants` gives
"participant", `serviceofferings` "serviceoffering", `infrastructureservices`
"infrastructureservice"). Only the documents of the collections are indexed, not the ids
nested inside them (for example a participant's `associatedOrganisation._id`).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from evalkit.record_sources import CATALOG_SEED_FILE

DEFAULT_SEED = CATALOG_SEED_FILE


@dataclass(frozen=True)
class _Entry:
    kind: str
    name: str | None


class SeedIndex:
    def __init__(self, entries: dict[str, _Entry]) -> None:
        self._entries = entries

    @classmethod
    def from_file(cls, path: Path = DEFAULT_SEED) -> SeedIndex:
        data = json.loads(path.read_text(encoding="utf-8"))
        entries: dict[str, _Entry] = {}
        for collection, docs in data.items():
            if not isinstance(docs, list):   # e.g. `defaultParticipant`, an id, not a collection
                continue
            kind = collection.removesuffix("s")
            for doc in docs:
                id = doc["_id"]
                if id in entries:
                    raise ValueError(f"{path}: id {id} is in {entries[id].kind} and {kind}")
                name = doc.get("name") or doc.get("legalName")
                entries[id] = _Entry(kind, name if isinstance(name, str) else None)
        return cls(entries)

    def kind_of(self, id: str) -> str | None:
        entry = self._entries.get(id)
        return entry.kind if entry else None

    def name_of(self, id: str) -> str | None:
        entry = self._entries.get(id)
        return entry.name if entry else None

    def __contains__(self, id: object) -> bool:
        return id in self._entries
