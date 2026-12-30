# q9m9 · Support knowledge sync

A one-shot worker converts public English OptiSigns articles to Markdown and maintains a Gemini File Search store.

[Latest run JSON](https://raw.githubusercontent.com/dinhkhaidev/q9m9/status/last-run.json) · [Workflow runs](https://github.com/dinhkhaidev/q9m9/actions/workflows/daily.yml)

### Run locally

Use Python 3.13 in a virtual environment. Copy `.env.sample` to `.env` and set `GEMINI_API_KEY` and `GEMINI_FILE_SEARCH_STORE_NAME` (full `fileSearchStores/…` name). Use a dedicated empty store. Indexing and queries can incur charges.

```sh
python -m pip install -r requirements.txt
python -m unittest -v
python main.py --export-only
python main.py
docker build -t q9m9 .
docker run --rm --env-file .env q9m9
```

### How it works

- Export checks every Zendesk page, then writes the 30 most recently updated articles plus YouTube and pairing guides to `output/<id>.md`. Sync also refreshes previously indexed IDs. Missing articles are retained for review.
- Gemini document metadata persists IDs and Markdown hashes. The worker checks active state and metadata before retiring old versions. It resumes pending imports and reconciles visible duplicates. A crash before an upload becomes visible can cause temporary duplicates. Use one writer.
- Whitespace chunks of 300 words overlap by 60 to preserve adjacent steps. Logs estimate newly indexed chunks locally. The SDK reports document state without exact chunk counts.
- GitHub Actions runs daily at 20:17 UTC. Add both variables under Settings ? Secrets and variables ? Actions ? New repository secret. Manual exports report `exported`. Only completed syncs report `success`. Failures exit nonzero.

### Check retrieval

Run `python evaluate.py ../system.txt` with private UTF-8 instructions after sync. Five Gemini calls print original answers and grounding excerpts. Filename-based citations are resolved separately against version-matched Markdown. Review factual support and abstention manually. Offline tests simulate the provider. For a billable V1/V2 test, run `python experiment.py ../system.txt --live`. It creates and deletes an isolated store.
