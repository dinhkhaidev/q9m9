import argparse
import json
import os
import time
import uuid
from pathlib import Path

from dotenv import load_dotenv

from source import YOUTUBE, catalog, normalize


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument("--export-only", action="store_true")
    args = parser.parse_args()
    load_dotenv()
    started = time.monotonic()
    stats = {"run": uuid.uuid4().hex, "status": "failed"}
    try:
        articles = catalog()
        stats["fetched"] = len(articles)
        selected = set(list(articles)[:30]) | {YOUTUBE} | ({59043702015891} & articles.keys())
        if not args.export_only:
            from provider import Store
            store = Store(os.environ["GEMINI_API_KEY"],
                          os.environ["GEMINI_FILE_SEARCH_STORE_NAME"])
            known = store.inventory()
            selected.update(known.keys() & articles.keys())
            stats["unavailable_retained"] = len(known.keys() - articles.keys())
        docs = [normalize(articles[key]) for key in sorted(selected)]
        stats["validated"] = len(docs)
        out = Path("output")
        out.mkdir(exist_ok=True)
        for doc in docs:
            (out / f"{doc.id}.md").write_bytes(doc.text.encode())
        if not args.export_only:
            from sync import synchronize
            synchronize(store, known, docs, stats)
        stats["status"] = "exported" if args.export_only else "success"
        return 0
    except Exception as exc:
        stats["error"] = type(exc).__name__
        if isinstance(exc, (ValueError, KeyError, RuntimeError)) and type(exc).__module__ == "builtins":
            stats["reason"] = str(exc)[:160]
        return 1
    finally:
        stats["seconds"] = round(time.monotonic() - started, 2)
        print(json.dumps(stats), flush=True)


if __name__ == "__main__":
    raise SystemExit(run())
