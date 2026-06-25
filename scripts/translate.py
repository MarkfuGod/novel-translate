#!/usr/bin/env python3
"""Translate crawled novel chapters via an OpenAI-compatible chat API."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

ENV_PATH = Path(__file__).resolve().parent / ".env"
if ENV_PATH.exists():
    for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())

API_URL = os.environ.get("NOVEL_TRANSLATE_API_URL", "https://api.deepseek.com/v1")
API_KEY = os.environ.get("NOVEL_TRANSLATE_API_KEY", "")
MODEL = os.environ.get("NOVEL_TRANSLATE_MODEL", "deepseek-v4-pro")
TARGET_LANG = os.environ.get("NOVEL_TRANSLATE_TARGET_LANG", "zh-CN")
CHUNK_CHARS = int(os.environ.get("NOVEL_TRANSLATE_CHUNK_CHARS", "2800"))
DELAY = float(os.environ.get("NOVEL_TRANSLATE_DELAY_SECONDS", "0.5"))
MAX_TOKENS = int(os.environ.get("NOVEL_TRANSLATE_MAX_OUTPUT_TOKENS", "4096"))
# "enabled" or "disabled". DeepSeek V4 defaults to enabled; for translation we
# default to disabled (faster, cheaper, no CoT pollution in output).
THINKING = os.environ.get("NOVEL_TRANSLATE_THINKING", "disabled")
MAX_RETRIES = 4

LOG_PATH = Path(__file__).resolve().parent / "translate.log"


def log(msg: str) -> None:
    line = f"[{datetime.now().strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


LANG_NAME = {
    "zh-CN": "中文（简体）", "zh-TW": "中文（繁體）", "zh": "中文",
    "ja": "日本語", "ko": "한국어", "en": "English",
    "fr": "français", "de": "Deutsch", "es": "español", "ru": "русский",
}
TARGET_LANG_NAME = LANG_NAME.get(TARGET_LANG, TARGET_LANG)

SYSTEM_PROMPT = (
    f"你是一位专业的小说翻译。将用户提供的段落翻译成流畅、准确的{TARGET_LANG_NAME}。\n\n"
    "要求：\n"
    "1. 人名、地名、专有名词使用该语言圈常见译法\n"
    "2. 保留 [技能名]、[系统提示] 等方括号格式，方括号内文字也翻译\n"
    "3. 保留段落结构，段落之间用空行分隔\n"
    "4. 不要添加译者注释、说明、原文或任何前后缀\n"
    "5. 只输出翻译后的正文"
)

TITLE_SYSTEM_PROMPT = (
    f"Translate the English novel chapter title into {TARGET_LANG_NAME}. "
    "Output ONLY the translation, nothing else. No preamble, no quotes, no explanation. "
    "Keep the volume/chapter number format."
)


def _clean_title(text: str) -> str:
    """Strip preamble/quotes the model may add before the actual title."""
    text = text.strip().strip('"“”').strip()
    # drop lines that are clearly instructions echoed back
    lines = [l.strip().strip('"“”').strip() for l in text.splitlines() if l.strip()]
    lines = [l for l in lines if not re.match(r"^(translate|将|我们需要|用户要求|output|given)", l, re.I)]
    return lines[-1] if lines else text


def translate_title(label: str, title: str) -> tuple[str, str]:
    # Translate label and title separately to avoid the model merging them.
    zh_label = _clean_title(api_chat(TITLE_SYSTEM_PROMPT, label, max_tokens=128))
    time.sleep(DELAY)
    zh_title = _clean_title(api_chat(TITLE_SYSTEM_PROMPT, title, max_tokens=128))
    return zh_label, zh_title


def api_chat(system: str, user: str, max_tokens: int = MAX_TOKENS) -> str:
    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "max_tokens": max_tokens,
        "temperature": 0.3,
    }
    # DeepSeek V4 thinking toggle. Harmless on endpoints that ignore unknown
    # fields; set NOVEL_TRANSLATE_THINKING=enabled if you want CoT.
    if THINKING in ("enabled", "disabled"):
        payload["thinking"] = {"type": THINKING}
    data = json.dumps(payload).encode("utf-8")
    url = f"{API_URL.rstrip('/')}/chat/completions"
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {API_KEY}"}

    for attempt in range(MAX_RETRIES):
        try:
            req = urllib.request.Request(url, data=data, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=180) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            msg = body["choices"][0]["message"]
            text = (msg.get("content") or "").strip()
            if not text:
                raise RuntimeError("Empty content in API response")
            return text
        except urllib.error.HTTPError as e:
            err = e.read().decode("utf-8", errors="replace")
            if e.code in (429, 503) and attempt < MAX_RETRIES - 1:
                wait = DELAY * (attempt + 3) * 2
                log(f"  rate-limited ({e.code}), waiting {wait:.0f}s")
                time.sleep(wait)
                continue
            raise RuntimeError(f"HTTP {e.code}: {err[:300]}")
        except Exception as e:
            if attempt < MAX_RETRIES - 1:
                wait = DELAY * (attempt + 2)
                log(f"  retry {attempt + 1}: {e}, waiting {wait:.0f}s")
                time.sleep(wait)
            else:
                raise


def parse_chapter(path: Path) -> tuple[str, str, str]:
    raw = path.read_text(encoding="utf-8")
    m = re.match(r"(={3,}\n.*?\n.*?\n={3,}\n\n)(.*)", raw, re.DOTALL)
    if m:
        lines = [l.strip() for l in m.group(1).split("\n") if l.strip() and not l.strip().startswith("=")]
        label = lines[0] if lines else path.stem
        title = lines[1] if len(lines) > 1 else label
        return label, title, m.group(2).strip()
    return path.stem, path.stem, raw.strip()


def chunk_text(text: str, max_chars: int) -> list[str]:
    paragraphs = [p.strip() for p in re.split(r"\n\n+", text) if p.strip()]
    chunks, current, size = [], [], 0
    for para in paragraphs:
        if size + len(para) + 2 > max_chars and current:
            chunks.append("\n\n".join(current))
            current, size = [para], len(para)
        else:
            current.append(para)
            size += len(para) + 2
    if current:
        chunks.append("\n\n".join(current))
    return chunks


def translate_body(text: str) -> str:
    chunks = chunk_text(text, CHUNK_CHARS)
    out = []
    for i, chunk in enumerate(chunks):
        if len(chunks) > 1:
            log(f"    chunk {i + 1}/{len(chunks)} ({len(chunk)} chars)")
        out.append(api_chat(SYSTEM_PROMPT, chunk))
        time.sleep(DELAY)
    return "\n\n".join(out)


def translate_chapter(src: Path, dst: Path) -> None:
    label, title, body = parse_chapter(src)
    log(f"  title: {label}")
    zh_label, zh_title = translate_title(label, title)
    time.sleep(DELAY)
    log(f"  body: {len(body)} chars")
    zh_body = translate_body(body)
    if zh_title == title or re.match(r"^[A-Za-z]", zh_title):
        zh_title = api_chat(TITLE_SYSTEM_PROMPT, title, max_tokens=128).strip()
        time.sleep(DELAY)
    header = f"{'=' * 60}\n{zh_label}\n{zh_title}\n{'=' * 60}\n\n"
    dst.write_text(header + zh_body + "\n", encoding="utf-8")


def build_combined(out_dir: Path, start: int, end: int) -> None:
    parts = []
    for n in range(start, end + 1):
        p = out_dir / f"ch{n:03d}.txt"
        if p.exists():
            parts.append(p.read_text(encoding="utf-8"))
    if parts:
        (out_dir / f"full_text_{TARGET_LANG}.txt").write_text("\n\n".join(parts), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description="Translate crawled novel chapters.")
    ap.add_argument("--source", required=True, help="Raw chapters directory")
    ap.add_argument("--out", required=True, help="Translated output directory")
    ap.add_argument("--start", type=int, default=None)
    ap.add_argument("--end", type=int, default=None)
    args = ap.parse_args()

    if not API_KEY:
        sys.exit("NOVEL_TRANSLATE_API_KEY not set in scripts/.env")
    src_dir = Path(args.source)
    if not src_dir.is_dir():
        sys.exit(f"Source dir not found: {src_dir}")
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    # determine range from files present
    files = sorted(src_dir.glob("ch*.txt"))
    nums = [int(re.search(r"ch(\d+)\.txt", f.name).group(1)) for f in files]
    start = args.start if args.start is not None else (min(nums) if nums else 1)
    end = args.end if args.end is not None else (max(nums) if nums else 1)

    progress_file = out_dir / "progress.json"
    done = set(json.loads(progress_file.read_text())) if progress_file.exists() else set()

    log(f"=== translate start === model={MODEL} lang={TARGET_LANG}")
    log(f"source={src_dir}  out={out_dir}")
    log(f"range {start}–{end}, already done {len(done)}")

    for ch in range(start, end + 1):
        dst = out_dir / f"ch{ch:03d}.txt"
        if ch in done and dst.exists() and dst.stat().st_size > 200:
            continue
        src = src_dir / f"ch{ch:03d}.txt"
        if not src.exists():
            log(f"[{ch}/{end}] missing source, skip")
            continue
        log(f"[{ch}/{end}] translating...")
        for attempt in range(3):
            try:
                translate_chapter(src, dst)
                done.add(ch)
                progress_file.write_text(json.dumps(sorted(done)), encoding="utf-8")
                build_combined(out_dir, start, end)
                log(f"  -> saved {dst.name} ({len(done)} done)")
                break
            except Exception as e:
                log(f"  FAILED ch{ch} attempt {attempt + 1}/3: {e}")
                if attempt < 2:
                    wait = 30 * (attempt + 1)
                    log(f"  waiting {wait}s before retry")
                    time.sleep(wait)
                else:
                    log(f"  giving up on ch{ch}")
                    progress_file.write_text(json.dumps(sorted(done)), encoding="utf-8")
                    build_combined(out_dir, start, end)
                    sys.exit(1)

    build_combined(out_dir, start, end)
    log(f"=== done: {len(done)} chapters -> {out_dir} ===")


if __name__ == "__main__":
    main()
