# q9m9 · Support knowledge sync

[Public log](https://raw.githubusercontent.com/dinhkhaidev/q9m9/status/last-run.json) · [Run history](https://github.com/dinhkhaidev/q9m9/actions/workflows/daily.yml) · [YouTube guide](https://support.optisigns.com/hc/en-us/articles/360051014713-How-to-Use-YouTube-with-OptiSigns) · [Full-size answer](preview.png)

**Setup** — In a Python 3.13 virtual environment run `python -m pip install -r requirements.txt`. Use `python main.py --export-only` for Markdown without credentials. Test with `python -m unittest -v`.

Copy `.env.sample` to `.env` and set `GEMINI_API_KEY` from [AI Studio](https://aistudio.google.com/apikey). Use a dedicated File Search store in that project or create one once with

```sh
python -c "from dotenv import load_dotenv; load_dotenv(); from google import genai; print(genai.Client().file_search_stores.create(config={'display_name':'support-docs'}).name)"
```

Set `GEMINI_FILE_SEARCH_STORE_NAME` to the full `fileSearchStores/...` name. Run `python main.py` or use `docker build -t q9m9 .` then `docker run --rm --env-file .env q9m9`. API charges may apply.

**Daily sync** — Set both secrets in GitHub Actions (20:17 UTC). Sync checks the latest 30 English articles, YouTube and pairing guides when available, and prior IDs. SHA-256 skips unchanged files.

**Chunks** — 300 whitespace tokens overlap by 60 to retain nearby steps. Gemini confirms files only. Logs estimate new and verified chunks separately, adding one per 240 words or fraction after 300.

**AI Studio Build** — Use both server secrets, `gemini-3.5-flash-lite`, the supplied instruction verbatim, the question alone and only File Search on that store.

<img src="preview.png" width="440" alt="How do I add a YouTube video? AI Studio Preview with the cited guide and File Search evidence">
