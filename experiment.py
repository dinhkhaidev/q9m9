"""Opt-in billable experiment. Only the newly created disposable store receives fixtures."""
import argparse
import json
import os
from pathlib import Path
from unittest.mock import patch

from dotenv import load_dotenv
from google import genai

from evaluate import ask
from provider import Store
from source import ORIGIN, normalize
from sync import synchronize


def fixture(key, label, setting, extra=""):
    return normalize(dict(
        id=key, title=f"Controlled {label} procedure", draft=False, locale="en-us",
        updated_at="2026-12-01T00:00:00Z", html_url=f"{ORIGIN}/hc/en-us/articles/{key}",
        body=f"""<h2>Configuring the {label}</h2>
        <p>In the OptiSigns training workspace, open the dedicated {label} settings.
        Set the verification label to <strong>{setting}</strong>. Press Save and refresh
        the screen. Confirm the new verification label appears on the display before
        leaving the settings page.</p>{extra}"""))


def snapshot(store):
    return {k: sorted((f["status"], f["attributes"]["sha256"][:12])
                      for f in versions) for k, versions in store.inventory().items()}


def experiment(key, name, instructions):
    first = fixture(900001, "Zephyr panel", "COBALT-413",
                    "<p>Keep the display powered throughout the configuration process.</p>")
    second = fixture(900001, "Zephyr panel", "AMBER-782")
    extra = "".join(f"<h2>Screen {i}</h2><p>Check the network and confirm the "
                    "status indicator before continuing.</p>" for i in range(12))
    other = fixture(900002, "Orchid widget", "GREEN-390", extra)

    def run(label, docs, expected):
        store = Store(key, name)
        stats = {}
        before = snapshot(store)
        synchronize(store, store.inventory(), docs, stats)
        print(json.dumps(dict(step=label, before=before, after=snapshot(store), **stats)), flush=True)
        for metric, value in expected.items():
            if stats[metric] != value:
                raise RuntimeError(f"{label} unexpected {metric}")

    def probe(doc, expected, obsolete):
        answer, contexts = ask(Store(key, name), instructions,
                               "What verification label should I set on the Zephyr panel?")
        evidence = " ".join(c.text or "" for c in contexts)
        print(json.dumps(dict(answer=answer, titles=[c.title for c in contexts],
                              grounded=expected in evidence, stale=obsolete in evidence)), flush=True)
        if (expected not in answer or expected not in evidence or obsolete in answer + evidence
                or not any(doc.digest[:12] in (c.title or "") for c in contexts)):
            raise RuntimeError("freshness or grounding check failed")

    run("initial", [first], dict(added=1, uploaded=1))
    probe(first, "COBALT-413", "AMBER-782")
    run("replay", [first], dict(skipped=1, uploaded=0))
    run("add", [first, other], dict(added=1, skipped=1, uploaded=1))
    store = Store(key, name)
    before = snapshot(store)
    stats = {}
    synchronize(store, store.inventory(), [first], stats)
    if stats["unavailable_ids"] != [other.id] or snapshot(store) != before:
        raise RuntimeError("unavailable document was not retained")
    print(json.dumps(dict(step="temporarily unavailable", **stats)))
    cut = fixture(900002, "Orchid widget", "GREEN-390")
    stats = {}
    try:
        synchronize(store, store.inventory(), [first, cut], stats)
    except RuntimeError:
        if (stats.get("quarantined") != 1 or stats["uploaded"] or stats["detached"]
                or snapshot(store) != before):
            raise
    else:
        raise RuntimeError("truncated update accepted")
    print(json.dumps(dict(step="quarantine", **stats)))
    with patch.object(store, "detach", side_effect=InterruptedError("controlled stop")):
        try:
            synchronize(store, store.inventory(), [second, other], {})
        except InterruptedError as exc:
            if str(exc) != "controlled stop":
                raise
        else:
            raise RuntimeError("interruption not observed")
    after = snapshot(store)
    print(json.dumps(dict(step="interrupted before retirement", before=before, after=after)))
    if not all(("completed", d.digest[:12]) in after[first.id] for d in (first, second)):
        raise RuntimeError("replacement or retained version missing")
    run("recover", [second, other], dict(updated=1, uploaded=0, detached=1))
    probe(second, "AMBER-782", "COBALT-413")
    run("final replay", [second, other], dict(skipped=2, uploaded=0))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("instructions", type=Path)
    parser.add_argument("--live", action="store_true", required=True)
    args = parser.parse_args()
    load_dotenv()
    instructions = args.instructions.read_text(encoding="utf-8")
    key = os.environ["GEMINI_API_KEY"]
    client = genai.Client(api_key=key)
    stores = client.file_search_stores
    temp = stores.create(config={"display_name": "isolated-freshness-check", "embedding_model": "models/gemini-embedding-001"})
    if not temp.name or temp.name == os.environ.get("GEMINI_FILE_SEARCH_STORE_NAME"):
        raise RuntimeError("cannot establish store isolation")
    try:
        experiment(key, temp.name, instructions)
    finally:
        stores.delete(name=temp.name, config={"force": True})
