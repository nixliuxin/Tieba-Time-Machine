"""
Back up all threads from a Tieba forum.

Usage:
  python -u backup_forum.py <forum_name> <output_dir>

Examples:
  python -u backup_forum.py my-forum ./output/my-forum

BDUSS is read from tieba_auth.json next to this script, or from the file named
by the TIEBA_AUTH_FILE environment variable.
On first run, all thread IDs are collected via API pagination and saved to _all_tids.json.
Subsequent runs detect _all_tids.json and resume from the last checkpoint.
"""

import argparse
import asyncio
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))

import aiotieba as tb

from backup_lib import (
    init_archiver,
    setup_logging,
    acquire_lock,
    release_lock,
    batch_download,
    read_bduss,
    verify_bduss,
    write_json_atomic,
    log,
)

META_FILE = "_meta.json"


def load_meta(output_dir: str) -> dict | None:
    path = os.path.join(output_dir, META_FILE)
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return None


def save_meta(output_dir: str, forum_name: str):
    path = os.path.join(output_dir, META_FILE)
    existing = {}
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            existing = json.load(f)
    existing.setdefault("forum", forum_name)
    existing.setdefault("type", "forum")
    existing.setdefault("created_at", time.strftime("%Y-%m-%d %H:%M:%S"))
    write_json_atomic(path, existing, ensure_ascii=False, indent=2)


def load_tids(output_dir: str) -> list[int] | None:
    cache_file = os.path.join(output_dir, "_all_tids.json")
    if not os.path.exists(cache_file):
        return None
    with open(cache_file, "r", encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, list) and len(data) > 0:
        if isinstance(data[0], dict):
            return [item["tid"] for item in data]
        return data
    if isinstance(data, dict) and "all_tids" in data:
        return data["all_tids"]
    return None


async def _fetch_page(client, forum_name: str, pn: int, max_retries: int = 4) -> list | None:
    """Fetch a single page with retry and backoff. Returns thread list or None."""
    backoff = 5
    for attempt in range(1, max_retries + 1):
        try:
            threads = await client.get_threads(forum_name, pn=pn)
            return list(threads) if threads else []
        except Exception as e:
            err = str(e)
            if "429" in err:
                wait = backoff * attempt
                log(f"  [429] Page {pn}, waiting {wait}s (attempt {attempt}/{max_retries})")
                await asyncio.sleep(wait)
            else:
                log(f"  [ERROR] Page {pn} attempt {attempt}/{max_retries}: {err[:120]}")
                await asyncio.sleep(2 * attempt)
    return None


async def _find_max_page(client, forum_name: str) -> int:
    """Binary search for the last non-empty page."""
    lo, hi, best = 1, 5000, 1
    while lo <= hi:
        mid = (lo + hi) // 2
        threads = await _fetch_page(client, forum_name, mid)
        if threads:
            best = mid
            lo = mid + 1
        else:
            hi = mid - 1
        await asyncio.sleep(0.3)
    return best


async def collect_forum_tids(bduss: str, forum_name: str) -> list[dict]:
    """Paginate from the oldest page to the newest, tolerating empty gaps."""
    log(f"Collecting all threads from [{forum_name}吧] ...")
    all_items = []
    seen_tids = set()

    MAX_EMPTY_STREAK = 50

    async with tb.Client(bduss) as client:
        max_page = await _find_max_page(client, forum_name)
        log(f"  Last page with content: {max_page}")

        empty_streak = 0
        pn = max_page
        last_report = time.time()
        while pn >= 1:
            threads = await _fetch_page(client, forum_name, pn)

            if threads is None:
                empty_streak += 1
                if empty_streak >= MAX_EMPTY_STREAK:
                    log(f"  {MAX_EMPTY_STREAK} consecutive failures at page {pn}, stopping")
                    break
                pn -= 1
                continue

            new_count = 0
            for t in threads:
                if t.tid not in seen_tids:
                    seen_tids.add(t.tid)
                    all_items.append({
                        "tid": t.tid,
                        "title": t.title,
                        "author_id": t.author_id,
                        "reply_num": t.reply_num,
                        "create_time": int(t.create_time) if hasattr(t, 'create_time') else 0,
                        "last_time": int(getattr(t, "last_time", 0) or 0),
                    })
                    new_count += 1

            if new_count == 0:
                empty_streak += 1
            else:
                empty_streak = 0

            # Every 50 pages, plus at least every 10 seconds so small forums and
            # slow pages still show movement.
            if pn % 50 == 0 or pn == max_page or time.time() - last_report >= 10:
                log(f"  Page {pn}/{max_page}, collected {len(all_items)} threads so far ...")
                last_report = time.time()

            pn -= 1

    all_items.sort(key=lambda x: x["create_time"])
    log(f"  Collection complete: {len(all_items)} threads")
    return all_items


async def main_async(forum_name: str, output_dir: str, concurrency: int = 10, collect_only: bool = False):
    os.makedirs(output_dir, exist_ok=True)
    setup_logging(output_dir, prefix="forum")

    # Check metadata consistency
    meta = load_meta(output_dir)
    if meta and meta.get("forum") != forum_name:
        log(f"[WARNING] Directory is bound to [{meta['forum']}吧], but you specified [{forum_name}吧]")
        log(f"To switch forums, use a new directory or delete {output_dir}\\{META_FILE}")
        sys.exit(1)

    bduss = read_bduss()
    init_archiver(output_dir, bduss=bduss)
    await verify_bduss()
    log(f"[OK] Target: {forum_name}吧 → {output_dir}")

    tids = load_tids(output_dir)

    if tids is None:
        items = await collect_forum_tids(bduss, forum_name)
        if not items:
            log("[ERROR] No threads collected, please verify the forum name")
            sys.exit(1)

        tids = [item["tid"] for item in items]

        cache_file = os.path.join(output_dir, "_all_tids.json")
        write_json_atomic(cache_file, items, ensure_ascii=False, indent=2)
        log(f"[OK] Thread list saved ({len(tids)} threads)")

    save_meta(output_dir, forum_name)

    if collect_only:
        log(f"[OK] Thread list ready ({len(tids)} threads), stopping before download (--collect-only)")
        return

    log(f"[OK] {len(tids)} threads to process")

    lock_file = acquire_lock(output_dir)
    try:
        await batch_download(tids, output_dir, max_concurrency=concurrency)
    finally:
        release_lock(lock_file)


def _default_output_dir(forum_name: str) -> str:
    """Generate default output dir: Ba_<forum_name>_<YYMMDD>."""
    return f"Ba_{forum_name}_{time.strftime('%y%m%d')}"


def main():
    parser = argparse.ArgumentParser(description="Back up all threads from a Tieba forum")
    parser.add_argument("forum", help="Forum name (without the trailing '吧')")
    parser.add_argument("output_dir", nargs="?", default=None, help="Output directory (default: Ba_<forum>_<YYMMDD>)")
    parser.add_argument("--concurrency", type=int, default=10, help="Max concurrency (default 10, adaptive throttling)")
    parser.add_argument("--collect-only", action="store_true",
                        help="Only collect the thread list into _all_tids.json, do not download threads")
    args = parser.parse_args()

    output_dir = args.output_dir or _default_output_dir(args.forum)
    asyncio.run(main_async(args.forum, output_dir, args.concurrency, args.collect_only))


if __name__ == "__main__":
    main()
