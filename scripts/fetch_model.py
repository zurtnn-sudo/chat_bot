"""Resumable GGUF model downloader.

Downloads a large .gguf from Hugging Face with HTTP Range resume + an internal
retry loop, so a dropped connection just continues where it left off instead of
restarting. Safe to re-run: it resumes any existing partial file.

Usage (from repo root):
    py scripts/fetch_model.py
    py scripts/fetch_model.py --url <hf-resolve-url> --out models/<name>.gguf
"""
from __future__ import annotations

import argparse
import sys
import time
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

DEFAULT_URL = (
    "https://huggingface.co/bartowski/Qwen2.5-7B-Instruct-GGUF/"
    "resolve/main/Qwen2.5-7B-Instruct-Q5_K_M.gguf"
)
DEFAULT_OUT = REPO_ROOT / "models" / "qwen2.5-7b-instruct-q5_k_m.gguf"

CHUNK = 1024 * 256  # 256 KiB


def _human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f}{unit}"
        n /= 1024
    return f"{n:.1f}GB"


def _total_size(url: str) -> int | None:
    req = urllib.request.Request(url, method="HEAD")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            cl = r.headers.get("Content-Length")
            return int(cl) if cl else None
    except Exception:
        return None


def download(url: str, out: Path, max_retries: int = 1000) -> bool:
    out.parent.mkdir(parents=True, exist_ok=True)
    total = _total_size(url)
    if total:
        print(f"Total size: {_human(total)}")

    attempt = 0
    while True:
        have = out.stat().st_size if out.exists() else 0
        if total and have >= total:
            print(f"\nDone: {out} ({_human(have)})")
            return True

        headers = {"Range": f"bytes={have}-"} if have else {}
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=120) as resp, open(out, "ab") as f:
                start = time.time()
                downloaded_this_run = 0
                last_print = 0.0
                while True:
                    chunk = resp.read(CHUNK)
                    if not chunk:
                        break
                    f.write(chunk)
                    have += len(chunk)
                    downloaded_this_run += len(chunk)
                    now = time.time()
                    if now - last_print >= 1.0:
                        speed = downloaded_this_run / max(0.1, now - start)
                        pct = f" ({have / total * 100:.1f}%)" if total else ""
                        sys.stdout.write(
                            f"\r{_human(have)}{pct} @ {_human(speed)}/s   "
                        )
                        sys.stdout.flush()
                        last_print = now
            # stream ended; loop checks completeness
            if total and have >= total:
                print(f"\nDone: {out} ({_human(have)})")
                return True
            print("\n[stream ended early; resuming...]")
        except KeyboardInterrupt:
            print("\nInterrupted. Re-run to resume.")
            return False
        except Exception as e:
            attempt += 1
            if attempt > max_retries:
                print(f"\nGiving up after {max_retries} retries: {e}")
                return False
            wait = min(30, 2 ** min(attempt, 5))
            print(f"\n[retry {attempt}] {e} — waiting {wait}s, will resume at {_human(have)}")
            time.sleep(wait)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--url", default=DEFAULT_URL)
    p.add_argument("--out", default=str(DEFAULT_OUT))
    args = p.parse_args()
    ok = download(args.url, Path(args.out))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
