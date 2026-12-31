import argparse
import json
import os
import time
import uuid
from pathlib import Path

from dotenv import load_dotenv

from source import YOUTUBE, catalog, normalize, select_articles


def prepare(articles, selected, stats):
    stats.update(selected=len(selected), unselected=len(articles) - len(selected),
                 normalized=0, accepted=0, rejected=0, rejected_ids=[])
    docs = []
    for key in sorted(selected):
        try:
            doc = normalize(articles[key])
        except (ValueError, TypeError, AttributeError, KeyError):
            stats["rejected"] += 1
            stats["rejected_ids"].append(key)
            continue
        stats["normalized"] += 1
        docs.append(doc)
    stats["accepted"] = stats["validated"] = len(docs)
    if stats["rejected"]:
        raise ValueError("invalid source documents, synchronization cancelled")
    return docs


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument("--export-only", action="store_true")
    args = parser.parse_args()
    load_dotenv()
    started = time.monotonic()
    stats = {"run": uuid.uuid4().hex, "status": "failed",
             "mode": "export" if args.export_only else "sync"}
    stage = "source catalog"
    try:
        articles = catalog()
        stats["discovered"] = stats["fetched"] = len(articles)
        selected = select_articles(articles)
        stats["youtube_available"] = YOUTUBE in articles
        if not args.export_only:
            stage = "store configuration or inventory"
            from provider import Store
            store = Store(os.environ["GEMINI_API_KEY"],
                          os.environ["GEMINI_FILE_SEARCH_STORE_NAME"])
            known = store.inventory()
            selected.update(known.keys() & articles.keys())
            from sync import inspect_inventory, synchronize
            inspect_inventory(known, selected, stats)
        stage = "article validation"
        docs = prepare(articles, selected, stats)
        stage = "local output"
        out = Path("output")
        out.mkdir(exist_ok=True)
        if not args.export_only:
            stage = "store synchronization"
            synchronize(store, known, docs, stats, folder=out)
        stage = "local output"
        for doc in docs:
            (out / f"{doc.id}.md").write_bytes(doc.text.encode())
        stats["status"] = "exported" if args.export_only else "success"
        return 0
    except Exception as exc:
        stats["error"] = type(exc).__name__
        # Exceptions may include request URLs, credentials or provider payloads.
        stats["reason"] = "replacement quarantined" if stats.get("quarantined") else stage + " failed"
        return 1
    finally:
        stats["seconds"] = round(time.monotonic() - started, 2)
        print(json.dumps(stats), flush=True)


if __name__ == "__main__":
    raise SystemExit(run())
