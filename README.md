# novel-translate

A Cursor Agent Skill that crawls web novels from fiction sites and translates them into your native language via an OpenAI-compatible API. Built for non-native readers who find a novel on a foreign-language fiction site and want a clean, readable translation saved locally.

## What it does

1. **Crawls** chapters from a story URL (fanfiction.net, AO3, Royal Road, Wattpad, or any generic chapter page with a "Next" link).
2. **Translates** each chapter via an OpenAI-compatible `/chat/completions` endpoint (DeepSeek, OpenAI, OpenRouter, Together, etc.) into your target language (default: Simplified Chinese).
3. **Saves** per-chapter files plus a combined `full_text_<lang>.txt`, with resume support so you can stop and continue anytime.

## Install

This is a Cursor Agent Skill. Drop the `novel-translate/` directory into `~/.cursor/skills/` (personal) or `.cursor/skills/` (project).

Configure the API in `scripts/.env`:

```dotenv
NOVEL_TRANSLATE_API_URL=https://api.deepseek.com/v1
NOVEL_TRANSLATE_API_KEY=sk-...
NOVEL_TRANSLATE_MODEL=deepseek-v4-pro
NOVEL_TRANSLATE_TARGET_LANG=zh-CN
NOVEL_TRANSLATE_THINKING=disabled
```

`chmod 600 scripts/.env` — the file is gitignored and must never be committed.

## Usage

### Crawl

```bash
python3 scripts/crawl.py --url "https://www.fanfiction.net/s/13800268/51/" \
  --start 51 --end 398 --out ./raw/
```

`--start` defaults to the chapter number in the URL. `--end` defaults to the last chapter (auto-detected). Existing files are skipped on rerun.

### Translate

```bash
python3 scripts/translate.py --source ./raw/ --out ./translated/ --start 51 --end 398
```

Progress is tracked in `translated/progress.json`; rerun the same command to resume. A combined `translated/full_text_zh-CN.txt` is rebuilt after every chapter.

For long runs, background it:

```bash
nohup python3 -u scripts/translate.py --source ./raw/ --out ./translated/ \
  >> scripts/translate.log 2>&1 &
```

## Supported sites

| Site | Adapter | Notes |
|------|---------|-------|
| fanfiction.net | built-in | Cloudflare handled via `cloudscraper` |
| archiveofourown.org | built-in | Prefers "Entire Work" view to minimize requests |
| royalroad.com | built-in | `.chapter-content` + chapter link crawl |
| wattpad.com | built-in | Parses embedded story JSON |
| any other | generic fallback | Picks the `<div>`/`<article>` with the most `<p>`; follows `rel="next"` / "Next Chapter" |

## Notes

- **No login, no paywall bypass.** If a site requires auth to read, the crawler stops and reports the blocker.
- **DeepSeek V4 thinking mode** defaults to `disabled` for translation — CoT pollutes output and wastes tokens. Set `NOVEL_TRANSLATE_THINKING=enabled` only if you know you want it.
- **Resume is safe** on both scripts. Never re-crawls or re-translates finished chapters.
- **Privacy.** API keys live only in `scripts/.env` (gitignored, chmod 600). Never printed in logs or chat.

## Files

```
novel-translate/
├── SKILL.md          # Agent trigger + workflow
├── reference.md      # CLI reference, site adapters, troubleshooting
├── README.md
└── scripts/
    ├── .env          # API config (gitignored)
    ├── .gitignore
    ├── crawl.py      # Site-agnostic crawler
    └── translate.py  # OpenAI-compatible translator
```

## License

MIT
