"""Reconcile a dedicated store. Only retire versions after a searchable replacement."""
from math import ceil

from provider import CHUNK, OVERLAP


def estimate_chunks(text):
    tokens = len(text.split())
    return 1 + max(0, ceil((tokens - CHUNK) / (CHUNK - OVERLAP)))


def synchronize(store, known, docs, stats):
    stats.update(added=0, updated=0, skipped=0, uploaded=0, indexed=0,
                 estimated_new_chunks=0, detached=0, active_verified=0)
    for doc in docs:
        stats["current_article"] = doc.id
        previous = known.get(doc.id, [])
        matches = [f for f in previous if f["attributes"]["sha256"] == doc.digest]
        ready = next((f for f in matches if f["status"] == "completed"), None)
        candidate = ready or next((f for f in matches if f["status"] == "in_progress"), None)
        removed = set()
        if not candidate:
            for failed in matches:
                if failed["status"] not in ("failed", "cancelled"):
                    raise RuntimeError("unexpected indexing status")
                store.detach(failed)
                removed.add(failed["id"])
                stats["detached"] += 1
            candidate = store.upload(doc, stats)
        if not ready:
            store.wait(candidate)
            stats["indexed"] += 1
            stats["estimated_new_chunks"] += estimate_chunks(doc.text)
        obsolete = [f for f in previous if f["id"] != candidate["id"]
                    and f["id"] not in removed]
        store.verify(doc, candidate["id"])
        stats["active_verified"] += 1
        for old in obsolete:
            store.detach(old)
            stats["detached"] += 1
        changed = any(f["status"] == "completed" for f in obsolete)
        action = "updated" if changed else "skipped" if ready else "added"
        stats[action] += 1
    stats.pop("current_article", None)
