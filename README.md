# q9m9 - Support knowledge sync

[Latest public log](https://raw.githubusercontent.com/dinhkhaidev/q9m9/status/last-run.json) - [Run history](https://github.com/dinhkhaidev/q9m9/actions/workflows/daily.yml)

### Run locally

Use Python 3.13 in a virtual environment. Export needs no Gemini credentials.

```sh
python -m pip install -r requirements.txt
python -m unittest -v
python main.py --export-only
```

Copy `.env.sample` to `.env` and set `GEMINI_API_KEY` from [AI Studio](https://aistudio.google.com/apikey). Use a dedicated Gemini File Search store in the same project. To create one **once**, run

```sh
python -c "from dotenv import load_dotenv; load_dotenv(); from google import genai; print(genai.Client().file_search_stores.create(config={'display_name':'support-docs'}).name)"
```

Set `GEMINI_FILE_SEARCH_STORE_NAME` to the full `fileSearchStores/...` name. Run one sync with Python or Docker. Indexing and queries may incur charges.

```sh
python main.py
# Alternatively
docker build -t q9m9 .
docker run --rm --env-file .env q9m9
```

### Daily sync

GitHub Actions runs at 20:17 UTC. Set both secrets above in Actions. Use one writer per store.

- Export selects the 30 most recently updated English articles (higher ID breaks ties), plus YouTube and pairing guides when available. Relative links resolve against the article URL so they work outside Zendesk.
- Sync also refreshes previously indexed IDs. Gemini stores SHA-256 and article IDs across runs. Replacements must be active before retirement. Missing articles are retained and reported. Rejected or suspicious changes fail the run for review.
- Markdown uses 300 whitespace tokens per chunk with 60 overlapping to keep adjacent steps together. Gemini exposes document state, not exact chunk counts. Logs estimate one chunk plus one per additional 240 words or fraction beyond 300.

### Check the assistant

In AI Studio Build, use both server secrets above. Call `generateContent` with `gemini-3.5-flash-lite`, the supplied system instruction verbatim, the question alone and only File Search on that store. Show the raw answer and retrieved titles. Ask "How do I add a YouTube video?" and check the cited guide.

For five API checks, save the same instruction as UTF-8 outside the repo and run `python evaluate.py ../system.txt` after sync. Review facts and warnings manually.
