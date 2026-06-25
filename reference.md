# Novel Translate — Reference

## File layout

```
novel-translate/
├── SKILL.md
├── reference.md            # this file
└── scripts/
    ├── .env                # API config (chmod 600, gitignored)
    ├── crawl.py            # site-agnostic crawler
    ├── translate.py        # OpenAI-compatible translator
    └── translate.log       # append-only run log
```

## `.env` keys

| Key | Required | Default | Purpose |
|-----|----------|---------|---------|
| `NOVEL_TRANSLATE_API_URL` | yes | `https://api.deepseek.com/v1` | OpenAI-compatible base URL |
| `NOVEL_TRANSLATE_API_KEY` | yes | — | Bearer token |
| `NOVEL_TRANSLATE_MODEL` | yes | `deepseek-v4-pro` | Model name |
| `NOVEL_TRANSLATE_TARGET_LANG` | no | `zh-CN` | Target language code/name |
| `NOVEL_TRANSLATE_CHUNK_CHARS` | no | `2800` | Max source chars per API call |
| `NOVEL_TRANSLATE_DELAY_SECONDS` | no | `0.5` | Delay between API calls |
| `NOVEL_TRANSLATE_MAX_OUTPUT_TOKENS` | no | `4096` | `max_tokens` per call |
| `NOVEL_TRANSLATE_THINKING` | no | `disabled` | DeepSeek V4 thinking toggle: `disabled` (faster/cheaper, recommended for translation) or `enabled` (CoT, costs more). Ignored by non-DeepSeek endpoints. |

## CLI — `crawl.py`

```
python3 scripts/crawl.py --url URL [--start N] [--end M] --out DIR [--delay S]
```

- Auto-detects site from URL host.
- `--start` defaults to the chapter number in the URL path (e.g. `/s/13800268/51/` → 51); falls back to 1.
- `--end` defaults to the last chapter detected from the chapter index/select on the page.
- Writes `ch{N:03d}.txt` per chapter with a 4-line header:
  ```
  ============================================================
  <label>
  <title>
  ============================================================
  <body>
  ```
- Also writes `full_text.txt` (all chapters concatenated).
- Resume: existing files with size > 100 bytes are skipped.

## CLI — `translate.py`

```
python3 scripts/translate.py --source DIR --out DIR [--start N] [--end M]
```

- Reads `.env` from its own directory.
- For each chapter: translate the 4-line header's label+title, then translate the body in chunks.
- Progress: `<out>/progress.json` (list of completed chapter numbers).
- After every chapter, rebuilds `<out>/full_text_<lang>.txt`.
- Chapter-level retry: 3 attempts with backoff. API-level retry: 4 attempts with backoff on 429/503/network errors.
- Safe to run in background with `nohup`.

## Site adapters

### fanfiction.net
- Cloudflare challenge → use `cloudscraper.create_scraper()`.
- Chapter count: `select#chap_select option` count.
- Chapter body: `div#storytext`.
- Chapter label: the matching `<option>` text (e.g. "51. Volume 2 Chapter 26").
- Page title: `<title>` text before the comma.

### archiveofourown.org
- If "Entire Work" view is reachable (`?view_full_work=true`), fetch it once, then split on `h3.heading` per chapter — far fewer requests.
- Otherwise fetch each chapter URL `/works/<id>/chapters/<cid>`.
- Body: `div.userstuff`.
- Chapter index: `#chapter_index select option` or the work's chapter navigation.

### royalroad.com
- Body: `div.chapter-content`.
- Next: `a[href*="/chapter/"]` containing "Next".
- Chapter list: the table of contents on the fiction page.

### wattpad.com
- Story metadata JSON is embedded in the page (`window.__PRELOADED_STATE__` or similar). Extract part list and fetch each part URL.
- Body: the part page's story text container.

### Generic fallback
- Choose the element with the most `<p>` children among `<article>`, `<div>`, `<section>` as the body.
- Next chapter: `link[rel="next"]`, or an `<a>` whose text matches `next|next chapter|下一章|次の章|下一页|次へ`.
- Stop when no next link is found or the next URL equals the current URL.

## Token / cost estimation

Quick formula (English source → Chinese target, rough):
- Input tokens ≈ source_chars / 4 + (chunks × system_prompt_tokens).
- Output tokens ≈ (source_chars × 0.85) / 1.6  (CJK ~1.6 chars/token).
- Reasoning models (e.g. `deepseek-v4-pro` thinking mode) add ~100–200 reasoning tokens per chunk — counted as output tokens on DeepSeek.

Multiply by the provider's per-million-token rates for cost. For 1M English source chars → ~0.9M input + ~0.5M output tokens.

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| `403` / Cloudflare "Just a moment" | Use `cloudscraper`; already handled for fanfiction.net. For other sites, try `cloudscraper` first; if still blocked, report to user. |
| `429 Too Many Requests` | Increase `NOVEL_TRANSLATE_DELAY_SECONDS`; the scripts auto-backoff but sustained rate limits need a slower pace. |
| Crawler gets only 1 chapter | Site likely uses JS to render the next link. Try the site's "Entire Work" / print-friendly URL, or fall back to manual chapter list from the user. |
| Translator returns English title unchanged / echoes the system prompt | Set `NOVEL_TRANSLATE_THINKING=disabled` (default). Thinking mode on DeepSeek V4 may return reasoning in `reasoning_content` and leave `content` empty or polluted. The script rejects empty `content` and retries. |
| `progress.json` says done but file is missing/empty | The translator also checks `dst.exists() and dst.stat().st_size > 200`; rerun and it will redo the chapter. |
| Process killed mid-run | Rerun the same command — resume is supported on both scripts. |

## Privacy

- `scripts/.env` should be `chmod 600` and never committed. If the skill directory is ever versioned, add `scripts/.env` and `scripts/translate.log` to `.gitignore`.
- Never echo the API key in chat, logs, or error messages.
