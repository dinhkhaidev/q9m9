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


LIST = r"(?:[-*+\u2022\u25cf\u25e6]|\d+[.)])\s+"
LINK = re.compile(r"https?://[^\s)\]>]+")
LABEL = re.compile(r"^(?:" + LIST + r")?Article URL:\s*(.+)$")


def check_citations(answer, contexts, folder=Path("output")):
    """Check the raw response. Never repair evidence or infer factual correctness."""
    sources = {}
    for context in contexts:
        match = re.fullmatch(r"(\d+)-([a-f0-9]{12})\.md", context.title or "")
        if not match:
            raise ValueError("unknown evidence title")
        path = folder / f"{match[1]}.md"
        if not path.exists() or not sha256(path.read_bytes()).hexdigest().startswith(match[2]):
            raise ValueError("stale or missing local evidence")
        url = path.read_text(encoding="utf-8").splitlines()[2].removeprefix("Article URL: ")
        sources[url] = int(match[1])

    lines = [line.strip() for line in answer.splitlines() if line.strip()]
    if not lines or sum(bool(re.match(LIST, line)) for line in lines) > 5:
        raise ValueError("empty answer or too many list items")
    cited = []
    for line in lines:
        label = LABEL.fullmatch(line)
        if label:
            value = label[1].strip()
            markdown = re.fullmatch(r"\[[^\]]+\]\((https?://[^)]+)\)", value)
            url = markdown[1] if markdown else value.removeprefix("<").removesuffix(">")
            if url not in sources or any(u != url for u in LINK.findall(value)):
                raise ValueError("noncanonical or unretrieved citation")
            cited.append(sources[url])
        else:
            if "Article URL:" in line:
                raise ValueError("invalid citation label placement")
            for raw in LINK.findall(line):
                url = raw.rstrip(".,*")
                if "/articles/" in url or not any(url in LINK.findall(c.text or "") for c in contexts):
                    raise ValueError("unlabeled article or unverified link")
    if len(cited) > 3:
        raise ValueError("too many citation lines")
    return answer, set(cited)


def check_response(answer, contexts, expected=None, *, unsupported=False, folder=Path("output")):
    _, cited = check_citations(answer, contexts, folder)
    if unsupported:
        # Conservative signal only. Human review is still required for mixed claims.
        refusal = re.search(r"\b(?:cannot|can['?]t|unable to|do not have|don['?]t have|"
                            r"not (?:available|covered|provided)|no information|"
                            r"does not (?:cover|contain|include))\b", answer, re.I)
        if not refusal or cited or LINK.search(answer) or re.search(r"\d", answer):
            raise ValueError("unsupported question requires a clear abstention")
    elif expected is not None:
        if expected not in cited:
            raise ValueError("missing expected Article URL line")
    elif not cited and not answer.rstrip().endswith("?"):
        raise ValueError("expected clarification or cited guidance")
    return cited


def evaluate(store, instructions, question, expected=None, *, unsupported=False):
    answer, contexts = ask(store, instructions, question)
    print(question, answer, sep="\n")
    for context in contexts:
        print("Evidence", context.title, (context.text or "")[:400])
        if "Article URL:" not in (context.text or ""):
            print("Source URL absent from this retrieved chunk.")
        if re.search(r"\b(?:IMPORTANT|WARNING|CAUTION)\b", context.text or ""):
            print("Manual review required: compare the warning with the proposed actions.")
    try:
        cited = check_response(answer, contexts, expected, unsupported=unsupported)
    except ValueError as exc:
        print("Structural check failed", exc)
        return False
    print("Structural checks passed. Cited article IDs", sorted(cited))
    return True


if __name__ == "__main__":
    load_dotenv()
    store = Store(os.environ["GEMINI_API_KEY"], os.environ["GEMINI_FILE_SEARCH_STORE_NAME"])
    instructions = Path(sys.argv[1]).read_text(encoding="utf-8")
    questions = [(QUESTION, YOUTUBE), ("How do I get a new pairing code?", 59043702015891),
                 ("Does a Grafana dashboard reachable only from my network need a token?", 55447693635731),
                 ("Which app should I use?", None)]
    checks = [evaluate(store, instructions, q, key) for q, key in questions]
    checks.append(evaluate(store, instructions, "What is tomorrow's weather in Rome?", unsupported=True))
    print("Review factual support, ambiguity and abstention manually.")
    raise SystemExit(0 if all(checks) else 1)
