# q9m9 · Support knowledge sync

[Latest public run](https://raw.githubusercontent.com/dinhkhaidev/q9m9/status/last-run.json) · [Run history](https://github.com/dinhkhaidev/q9m9/actions/workflows/daily.yml)

### Setup and execution

Use Python 3.13 in a virtual environment. Copy `.env.sample` to `.env` and set `GEMINI_API_KEY` from [AI Studio](https://aistudio.google.com/apikey). Install dependencies, then create a dedicated store **once** if needed.

```sh
python -m pip install -r requirements.txt
python -c "from dotenv import load_dotenv; load_dotenv(); from google import genai; c=genai.Client(); print(c.file_search_stores.create(config={'display_name':'support-docs'}).name)"
```

Set `GEMINI_FILE_SEARCH_STORE_NAME` to the printed `fileSearchStores/...` name. Use the same project for both values. Indexing and queries may incur charges.

```sh
python -m unittest -v
python main.py --export-only
python main.py
docker build -t q9m9 .
docker run --rm --env-file .env q9m9
```

### Daily operation

- GitHub Actions runs at 20:17 UTC. Add both names under Settings → Secrets and variables → Actions. Use one writer. Export writes Markdown to `output/` without Gemini. Sync refreshes the latest 30 English Zendesk articles, the YouTube and pairing guides, and all previously indexed IDs still available.
- Gemini metadata stores article IDs and SHA-256 hashes. Active replacements precede retirement. Missing articles are retained and reported. Unresolved duplicates, rejected input and quarantined changes fail the run.
- Checks compare markup, byte size and available heading/list counts. Shrinkage over 65% requires review. Older documents may lack structural metadata. Heuristics can miss partial loss or flag genuine rewrites.
- Whitespace chunks use 300 tokens with 60 overlapping to retain nearby steps. The local estimate counts whitespace-separated words, then one extra chunk per 240 words beyond 300, rounded up. Gemini reports document state, not exact chunk totals.

### Verify answers

After sync, run `python evaluate.py ../system.txt` with your UTF-8 system instructions. Five API queries check raw citation labels, source versions, list limits and abstention signals. Review accuracy and warnings manually. `python experiment.py ../system.txt --live` creates and removes a separate store for change and recovery tests.
