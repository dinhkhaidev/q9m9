"""Explicit Gemini evaluation. Read system instructions from a private local file."""
from hashlib import sha256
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


def check_citations(answer, contexts, folder=Path("output")):
    """Resolve filename-derived links only when the exact retrieved version matches."""
    sources, aliases = {}, {}
    for context in contexts:
        match = re.fullmatch(r"(\d+)-([a-f0-9]{12})\.md", context.title or "")
        if not match:
            raise ValueError("unknown evidence title")
        path = folder / f"{match[1]}.md"
        if not path.exists() or not sha256(path.read_bytes()).hexdigest().startswith(match[2]):
            raise ValueError("stale or missing local evidence")
        article = path.read_text(encoding="utf-8")
        url = article.splitlines()[2].removeprefix("Article URL: ")
        sources[url] = int(match[1])
        aliases[url.rsplit("/", 1)[0] + "/" + context.title[:-3]] = url

    cited = set()
    def resolve(match):
        raw = match.group().rstrip(".,*")
        url = aliases.get(raw, raw)
        if url in sources:
            cited.add(sources[url])
        elif not any(raw in (context.text or "") for context in contexts) or "/articles/" in raw:
            raise ValueError("unverified link")
        return url + match.group()[len(raw):]

    checked = re.sub(r"https?://[^\s)\]>]+", resolve, answer)
    if len(cited) > 3 or len(re.findall(r"(?m)^\s*[-*?]\s+", checked)) > 5:
        raise ValueError("answer exceeds limits")
    return checked, cited


def evaluate(store, instructions, question, expected=None):
    answer, contexts = ask(store, instructions, question)
    print(question, answer, sep="\n")
    for context in contexts:
        print("Evidence", context.title, (context.text or "")[:400])
    try:
        checked, cited = check_citations(answer, contexts)
    except ValueError as exc:
        print("Citation check failed", exc)
        return False
    if checked != answer:
        print("Canonicalized from verified Markdown", checked)
    print("Cited article IDs", sorted(cited))
    return bool(answer.strip() and (expected is None or expected in cited))


if __name__ == "__main__":
    load_dotenv()
    store = Store(os.environ["GEMINI_API_KEY"], os.environ["GEMINI_FILE_SEARCH_STORE_NAME"])
    instructions = Path(sys.argv[1]).read_text(encoding="utf-8")
    questions = [(QUESTION, YOUTUBE), ("How do I get a new pairing code?", 59043702015891),
                 ("Does a Grafana dashboard reachable only from my network need a token?", 55447693635731),
                 ("Which app should I use?", None), ("What is tomorrow's weather in Rome?", None)]
    checks = [evaluate(store, instructions, q, key) for q, key in questions]
    print("Review factual support, ambiguity and abstention manually.")
    raise SystemExit(0 if all(checks) else 1)
