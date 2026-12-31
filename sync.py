"""Reconcile a dedicated store after checking active state and identity."""
import time
from math import ceil

from provider import CHUNK, OVERLAP
from source import Document


def estimate_chunks(text):
    tokens = len(text.split())
    return 1 + max(0, ceil((tokens - CHUNK) / (CHUNK - OVERLAP)))


def inspect_inventory(known, selected, stats):
    missing = known.keys() - selected
    duplicates = sorted(k for k, files in known.items() if len(files) > 1)
    stats.update(unavailable_ids=sorted(missing), unavailable_retained=len(missing),
                 duplicate_ids=duplicates,
                 unresolved_ids=sorted(k for k in missing if len(known[k]) != 1
                                       or known[k][0]["status"] != "completed"))


def replacement_risk(doc, previous, folder=None):
    """Use Gemini byte counts even on a fresh runner. Trust local text only by hash."""
    for old in previous:
        attrs = old["attributes"]
        if old["status"] != "completed" or attrs["sha256"] == doc.digest:
            continue
        size = old.get("size")
        prior = attrs
        if folder is not None:
            path = folder / f"{doc.id}.md"
            if path.is_file():
                saved = Document(doc.id, path.read_text(encoding="utf-8"))
                if saved.digest == attrs["sha256"]:
                    prior = saved.structure
                    size = len(saved.text.encode())
        if not size:
            return "missing_baseline"
        ratio = len(doc.text.encode()) / size
        shape = doc.structure
        lost = [k for k in shape if int(prior.get(k, 0)) >= 2
                and shape[k] * 2 < int(prior[k])]
        if ratio < 0.35:
            return "severe_shrink"
        if (lost and ratio < 0.75) or len(lost) == 2:
            return "structure_loss"
        if not any(shape.values()) and ratio < 0.70:
            return "flattened_or_cut"
    return None


def synchronize(store, known, docs, stats, folder=None):
    stats.update(added=0, updated=0, skipped=0, uploaded=0, indexed=0,
                 estimated_new_chunks=0, detached=0, active_verified=0)
    selected = {d.id for d in docs}
    inspect_inventory(known, selected, stats)
    stats["duplicates_before"] = stats["duplicate_ids"]
    risks = {}
    for doc in docs:
        reason = replacement_risk(doc, known.get(doc.id, []), folder)
        if reason:
            risks[doc.id] = reason
    stats.update(quarantined=len(risks), quarantine=risks)
    if risks or stats["unresolved_ids"]:
        raise RuntimeError("unsafe replacement or unresolved unavailable inventory")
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
    # A successful delete response alone cannot prove a clean inventory.
    for delay in (0, 2, 4, 8, 16):
        if delay:
            time.sleep(delay)
        current = store.inventory()
        inspect_inventory(current, selected, stats)
        inconsistent = set(stats["unresolved_ids"]) | (known.keys() - current.keys())
        for d in docs:
            versions = current.get(d.id, [])
            if (len(versions) != 1 or versions[0]["status"] != "completed"
                    or versions[0]["attributes"]["sha256"] != d.digest):
                inconsistent.add(d.id)
        stats["unresolved_ids"] = sorted(inconsistent)
        if not inconsistent:
            # Exclude retained articles whose source text was unavailable this run.
            stats["estimated_verified_chunks"] = sum(estimate_chunks(d.text) for d in docs)
            stats["inventory_verified"] = len(current)
            return
    raise RuntimeError("remote inventory did not converge")
