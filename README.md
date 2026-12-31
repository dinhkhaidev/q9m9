# q9m9 - Support knowledge sync

[Latest public log](https://raw.githubusercontent.com/dinhkhaidev/q9m9/status/last-run.json) · [Run history](https://github.com/dinhkhaidev/q9m9/actions/workflows/daily.yml)

### Run locally

Use Python 3.13 in a virtual environment. Export to `output/` works without credentials.

```sh
python -m pip install -r requirements.txt
python -m unittest -v
python main.py --export-only
```

Copy `.env.sample` to `.env`. Set `GEMINI_API_KEY` from [AI Studio](https://aistudio.google.com/apikey). Use a dedicated Gemini File Search store or create one once with

```sh
python -c "from dotenv import load_dotenv; load_dotenv(); from google import genai; print(genai.Client().file_search_stores.create(config={'display_name':'support-docs'}).name)"
```

Set `GEMINI_FILE_SEARCH_STORE_NAME` to the full `fileSearchStores/...` name in the same project. Run one sync using either option. API charges may apply.

```sh
python main.py
# Or use Docker
docker build -t q9m9 .
docker run --rm --env-file .env q9m9
```

### Daily sync

- Set both secrets in GitHub Actions. One writer runs at 20:17 UTC. Export selects the 30 latest English articles by update time, breaking ties by higher ID, plus YouTube and pairing guides when available. Relative links resolve against the article URL.
- Sync also refreshes previously indexed IDs. Gemini stores SHA-256 hashes across runs. Replacements must be active before retirement. Missing sources are retained and reported. Suspicious changes stop sync for review.
- Chunks overlap by 60 of 300 whitespace tokens to keep nearby steps together. Gemini reports file state only. Logs estimate one chunk plus one per additional 240 words or fraction beyond 300.

### Verify the assistant

In AI Studio Build, use both server secrets. Call `generateContent` with `gemini-3.5-flash-lite`, the supplied system instruction verbatim, the question alone and only File Search on that store. Display the response and retrieved titles. Run `python evaluate.py ../system.txt` after sync with the same UTF-8 instruction.

[How do I add a YouTube video?](https://support.optisigns.com/hc/en-us/articles/360051014713-How-to-Use-YouTube-with-OptiSigns) · [Full-size preview](preview.png)

<img src="preview.png" width="440" alt="AI Studio Preview showing five YouTube setup steps, a linked guide and the retrieved Markdown document">
