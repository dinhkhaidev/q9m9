"""Explicit Gemini evaluation. Read system instructions from a private local file."""
import os
import re
import sys
from pathlib import Path

from dotenv import load_dotenv
from google.genai import types

from provider import Store
from source import QUESTION, YOUTUBE


def ask(store, instructions, question):
    response = store.client.models.generate_content(
        model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"), contents=question,
        config=types.GenerateContentConfig(
            system_instruction=instructions,
            tools=[types.Tool(file_search=types.FileSearch(file_search_store_names=[store.name]))]))
    answer = response.text or ""
    metadata = response.candidates[0].grounding_metadata
    contexts = [c.retrieved_context for c in (metadata.grounding_chunks or [])
                if c.retrieved_context] if metadata else []
    return answer, contexts


def evaluate(store, instructions, question, expected=None):
    answer, contexts = ask(store, instructions, question)
    print(question, answer, sep="\n")
    retrieved = set()
    for context in contexts:
        print("Evidence", context.title, (context.text or "")[:400])
        match = re.fullmatch(r"(\d+)-([a-f0-9]{12})\.md", context.title or "")
        if match:
            from hashlib import sha256
            path = Path("output") / f"{match[1]}.md"
            if not path.exists() or not sha256(path.read_bytes()).hexdigest().startswith(match[2]):
                print("Unverified or stale evidence", context.title)
                return False
            retrieved.add(int(match[1]))
    sources = {}
    for key in retrieved:
        path = Path("output") / f"{key}.md"
        if path.exists():
            sources[path.read_text(encoding="utf-8").splitlines()[2].removeprefix("Article URL: ")] = key
    urls = re.findall(r"https?://[^\s)\]>]+", answer)
    cited = {sources.get(url.rstrip(".,*")) for url in urls}
    print("Retrieved", sorted(retrieved), "Cited", urls)
    return bool(answer.strip() and None not in cited and len(urls) <= 3
                and len(re.findall(r"(?m)^\s*[-*•]\s+", answer)) <= 5
                and (expected is None or expected in cited))


if __name__ == "__main__":
    load_dotenv()
    store = Store(os.environ["GEMINI_API_KEY"], os.environ["GEMINI_FILE_SEARCH_STORE_NAME"])
    instructions = Path(sys.argv[1]).read_text(encoding="utf-8")
    questions = [(QUESTION, YOUTUBE), ("How do I get a new pairing code?", 59043702015891),
                 ("Which app should I use?", None), ("What is tomorrow's weather in Rome?", None)]
    checks = [evaluate(store, instructions, q, key) for q, key in questions]
    print("Review factual support, ambiguity and abstention manually.")
    raise SystemExit(0 if all(checks) else 1)
