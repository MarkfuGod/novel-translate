---
name: novel-translate
description: Crawl novels from web fiction sites (fanfiction.net, AO3, Royal Road, Wattpad, and generic HTML chapter pages) and translate the text into the user's native language via an OpenAI-compatible API (e.g. DeepSeek, OpenAI, OpenRouter). Use when the user shares a novel/fanfic URL and asks to translate it for reading, mentions 翻译小说/看小说/翻译fanfiction/AO3, or wants to batch-translate web novel chapters into Chinese (or another target language).
---

# Novel Translate

Crawl web novels chapter-by-chapter, then translate via an OpenAI-compatible chat API. Designed for non-native readers who find a novel on a foreign-language fiction site and want a clean, readable translation saved locally.

## When to Use

Trigger on any of:
- A URL from a fiction site (`fanfiction.net`, `archiveofourown.org`, `royalroad.com`, `wattpad.com`, `syosetu.com`, or a generic chapter page) plus a request to translate / 翻译 / 看中文版 / make it readable.
- User says "translate this novel", "crawl and translate", "把这本小说翻译成中文", "翻译fanfic", etc.
- User has already crawled raw chapters and now wants them translated.

## Workflow

### Step 1 — Confirm scope with the user

Quickly confirm (only if not already specified):
- **Source URL**: a chapter URL or story landing page. Determine the start chapter from the URL path (e.g. `/s/13800268/51/...` → start at chapter 51).
- **Range**: "from this chapter to the end", or an explicit range. Default: from the given chapter to the last chapter.
- **Target language**: default Chinese (zh-CN). Confirm if user wants another.
- **Output location**: default `<workspace>/<story-title>_<start>-end_<lang>/`.

Do not over-ask. If the URL already encodes the start chapter and the user said "to the end", proceed.

### Step 2 — Load API config from `.env`

Read `.env` from the skill directory (`scripts/.env`). Required keys:

```
NOVEL_TRANSLATE_API_URL=https://api.deepseek.com/v1
NOVEL_TRANSLATE_API_KEY=sk-...
NOVEL_TRANSLATE_MODEL=deepseek-v4-pro
```

If `.env` is missing or `NOVEL_TRANSLATE_API_KEY` is empty, ask the user for the URL / key / model and write them into `scripts/.env` (chmod 600) before continuing. Any OpenAI-compatible `/chat/completions` endpoint works.

Optional overrides the user may set:
```
NOVEL_TRANSLATE_TARGET_LANG=zh-CN        # target language
NOVEL_TRANSLATE_CHUNK_CHARS=2800         # max source chars per API call
NOVEL_TRANSLATE_DELAY_SECONDS=0.5        # polite delay between calls
NOVEL_TRANSLATE_MAX_OUTPUT_TOKENS=4096
NOVEL_TRANSLATE_THINKING=disabled        # DeepSeek V4: disabled (default, recommended) or enabled
```

If the model is a DeepSeek V4 model, **keep `NOVEL_TRANSLATE_THINKING=disabled`** for translation. Thinking mode returns CoT in a separate `reasoning_content` field and can leave `content` empty or polluted, which breaks the title output and wastes tokens. Translation does not benefit from CoT.

### Step 3 — Crawl raw chapters

Run the crawler script:

```bash
python3 scripts/crawl.py --url "<story-or-chapter-url>" --start <N> [--end <M>] --out "<output-raw-dir>"
```

- `--start` defaults to the chapter number parsed from the URL.
- `--end` defaults to the last chapter (auto-detected).
- The crawler writes `ch001.txt`, `ch002.txt`, … per chapter plus `full_text.txt`, and supports resume (skips existing files).
- Site adapters: `fanfiction.net` (handles Cloudflare via `cloudscraper`), `archiveofoureo.org`, `royalroad.com`, `wattpad.com`, and a generic fallback that extracts the longest `<article>`/`<div>` text block and follows `rel="next"` / "Next Chapter" links.

If `cloudscraper` is not installed, the script will `pip install cloudscraper beautifulsoup4 lxml` automatically (user-mode pip).

If a site is behind a hard paywall or JS challenge the crawler cannot pass, stop and report the blocker to the user — do not improvise logins.

### Step 4 — Translate

Run the translator script:

```bash
python3 scripts/translate.py --source "<output-raw-dir>" --out "<output-translated-dir>" [--start <N>] [--end <M>]
```

- Reads API config from `scripts/.env`.
- Per chapter: translate title, then translate body in ≤ `CHUNK_CHARS` chunks, preserving paragraph breaks.
- Resume safe: progress tracked in `<out>/progress.json`; rerun to continue.
- Builds `full_text_<lang>.txt` after every chapter so partial progress is always readable.
- Logs to `scripts/translate.log`.

Run the translator in the background for long jobs:

```bash
nohup python3 -u scripts/translate.py --source "<raw>" --out "<translated>" >> scripts/translate.log 2>&1 &
```

Then poll the log / `progress.json` / file count, not the shell.

### Step 5 — Report to the user

Report:
- Raw chapter count and translated chapter count.
- Output directory paths (per-chapter files + combined `full_text_<lang>.txt`).
- Rough token / cost estimate if the user asks (see `reference.md`).
- How to resume: just rerun the same `translate.py` command; completed chapters are skipped.

## Output format

Each translated chapter file:

```
============================================================
<chapter label in target language>
<chapter title in target language>
============================================================

<translated body, paragraphs separated by blank lines>
```

## Key constraints

- **No login, no paywall bypass.** If a site requires auth to read, stop and tell the user.
- **Be polite.** Default 1.5s delay while crawling, 0.5s between translate API calls. Tune via env if the user asks for speed.
- **Resume always.** Both scripts must be safe to rerun; never re-translate or re-crawl finished chapters.
- **Preserve structure.** Keep paragraph breaks, `[Skill Name]`-style brackets, italic/emphasis markers. Do not add translator notes or keep the English source unless the user asks.
- **Privacy.** API keys live only in `scripts/.env` (chmod 600). Never print the key in chat or logs.

## Site-specific notes

- **fanfiction.net**: Cloudflare-protected. Crawler uses `cloudscraper`. Chapter count from `<select id="chap_select">`; body from `#storytext`.
- **AO3 (`archiveofourown.org`)**: Chapter index from `#chapter_index` / "Entire Work" mode. Body from `.userstuff`. If "Entire Work" is available, prefer it and split on `<h3 class="heading">` per chapter.
- **Royal Road**: Body from `.chapter-content`. Next link from `a[href*="/chapter/"]` with "Next" text.
- **Wattpad**: Part list from the story JSON embedded in the page; fetch each part URL.
- **Generic fallback**: Pick the `<div>`/`<article>` with the most `<p>` children as the chapter body; follow `link[rel="next"]` or an `<a>` whose text matches `next|下一章|次の章|下一页`.

For detailed adapters and troubleshooting, see [reference.md](reference.md).
