"""Memory store: facts about the user kept in SQLite with vector/cosine + keyword retrieval."""
from __future__ import annotations

import logging
import math
import re
from collections import Counter

from ..core.db import utc_now

logger = logging.getLogger("jarvis.brain.memory")


def _char_ngrams_and_words(text: str) -> Counter:
    lowered = re.sub(r"\s+", " ", (text or "").lower()).strip()
    tokens = re.findall(r"[a-z0-9\u0B80-\u0BFF]+", lowered)
    counts: Counter = Counter(tokens)
    for tok in tokens:
        if len(tok) >= 3:
            for i in range(len(tok) - 2):
                counts[tok[i:i + 3]] += 0.5
    return counts


def _cosine(a: Counter, b: Counter) -> float:
    if not a or not b:
        return 0.0
    dot = sum(val * b.get(key, 0.0) for key, val in a.items())
    if dot <= 0:
        return 0.0
    norm_a = math.sqrt(sum(v * v for v in a.values()))
    norm_b = math.sqrt(sum(v * v for v in b.values()))
    return dot / (norm_a * norm_b) if norm_a and norm_b else 0.0


class MemoryStore:
    def __init__(self, db) -> None:
        self.db = db

    def add(self, text: str, kind: str = "fact") -> dict:
        cur = self.db.execute(
            "INSERT INTO memories (ts, kind, text) VALUES (?, ?, ?)",
            (utc_now(), kind, str(text).strip()),
        )
        return {"id": int(cur.lastrowid), "kind": kind, "text": str(text).strip()}

    def list(self, limit: int = 50) -> list[dict]:
        rows = self.db.query("SELECT * FROM memories ORDER BY id DESC LIMIT ?", (limit,))
        return [{"id": r["id"], "kind": r["kind"], "text": r["text"], "ts": r["ts"]} for r in rows]

    def remove(self, memory_id: int) -> bool:
        cur = self.db.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
        return cur.rowcount > 0

    def clear(self) -> int:
        cur = self.db.execute("DELETE FROM memories")
        return cur.rowcount

    def relevant(self, query: str, limit: int = 12) -> list[dict]:
        """Hybrid cosine n-gram similarity + keyword overlap retrieval."""
        if not query:
            return []
        q_vec = _char_ngrams_and_words(query)
        words = {w for w in re.findall(r"[a-z0-9\u0B80-\u0BFF]+", query.lower()) if len(w) > 2}
        scored: list[tuple[float, dict]] = []
        for entry in self.list(limit=300):
            text = entry["text"].lower()
            e_vec = _char_ngrams_and_words(text)
            sim = _cosine(q_vec, e_vec)
            overlap = sum(0.35 for w in words if w in text)
            score = sim + overlap
            if score > 0.08:
                scored.append((score, entry))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [entry for _score, entry in scored[:limit]]

    def prompt_block(self, limit: int = 12, query: str = "") -> str:
        entries = self.relevant(query, limit=limit) if query else []
        if not entries:
            entries = self.list(limit=limit)
        else:
            seen = {e["id"] for e in entries}
            for recent in self.list(limit=min(4, limit)):
                if recent["id"] not in seen and len(entries) < limit:
                    entries.append(recent)
                    seen.add(recent["id"])
        if not entries:
            return ""
        lines = "\n".join(f"- #{e['id']} [{e['kind']}] {e['text']}" for e in entries)
        return "\nWhat you remember about the user:\n" + lines
