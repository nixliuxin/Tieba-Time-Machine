"""
TiebaReader backend - FastAPI local reader server.

Start:
    cd server
    uvicorn main:app --reload --port 8900

When the built frontend (frontend/dist, or $TIEBA_FRONTEND_DIR) exists, it is
served at / as well, so one process gives both the API and the reader pages.

With TIEBA_APP_MODE=1 (set by `tieba gui`) the desktop-app endpoints under
/api/app are mounted, archives come from the app's settings instead of
sources.json, and cross-origin access is switched off.
"""

import html
import json
import os
import re
import sqlite3
import sys
import tarfile
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Query, Body
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse
from pydantic import BaseModel

app = FastAPI(title="TiebaReader", version="1.0.0")

SERVER_DIR = Path(__file__).parent
SOURCES_FILE = Path(os.environ.get("TIEBA_SOURCES_FILE") or SERVER_DIR / "sources.json")
FRONTEND_DIR = Path(os.environ.get("TIEBA_FRONTEND_DIR") or SERVER_DIR.parent / "frontend" / "dist")
APP_MODE = os.environ.get("TIEBA_APP_MODE") == "1"

if APP_MODE:
    # The app's own pages are same-origin; refuse other hosts (DNS rebinding)
    # and grant no CORS, so other websites cannot use this local server.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    if str(SERVER_DIR.parent) not in sys.path:
        sys.path.insert(0, str(SERVER_DIR.parent))
    from tieba_time_machine import app_api
    app.include_router(app_api.router)
else:
    app_api = None
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

_sources: list[str] = []
_forums: dict = {}


def _load_sources() -> list[str]:
    """Load saved source paths from sources.json (app mode: the app's archive folders)."""
    if app_api is not None:
        return app_api.archive_sources()
    if SOURCES_FILE.exists():
        try:
            data = json.loads(SOURCES_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return [s for s in data if isinstance(s, str)]
        except (json.JSONDecodeError, OSError):
            pass
    fallback = os.environ.get("TIEBA_DATA_DIR")
    return [fallback] if fallback else []


def _save_sources():
    """Persist current source list to sources.json."""
    if app_api is not None:
        app_api.save_extra_sources(_sources)
        return
    SOURCES_FILE.write_text(json.dumps(_sources, ensure_ascii=False, indent=2), encoding="utf-8")


def reload_sources():
    """Re-read the source list and rescan it (after a new archive or a settings change)."""
    global _sources
    _sources = _load_sources()
    discover_forums()


_collections: dict = {}  # collection_name -> {source_path, forums: [keys into _forums]}


def _load_forum_from_dir(forum_dir: str, name: str, collection: str = None):
    """Load a single forum directory into _forums.

    Args:
        forum_dir: Path to the forum directory containing master.db
        name: Display name for the forum
        collection: If this forum belongs to a collection, its name
    """
    db_path = os.path.join(forum_dir, "master.db")
    if not os.path.exists(db_path):
        return False
    media_index = {}
    for idx_name in ("data_index.json", "media_index.json"):
        idx_path = os.path.join(forum_dir, idx_name)
        if os.path.exists(idx_path):
            with open(idx_path, "r", encoding="utf-8") as f:
                media_index = json.load(f)
            break
    # An archive may hold more than one tar (e.g. media.tar written by an early
    # pipeline plus data.tar from a later one), so register every tar present.
    # A v2 index names the owning tar per entry; older indexes name only one.
    tar_paths = {}
    for entry in sorted(os.listdir(forum_dir)):
        if entry.endswith(".tar"):
            tar_paths[entry] = os.path.join(forum_dir, entry)
    default_tar = media_index.get("tar_file")
    if default_tar not in tar_paths:
        default_tar = next((t for t in ("data.tar", "media.tar") if t in tar_paths), None)
    tar_path = tar_paths.get(default_tar)

    key = f"{collection}/{name}" if collection else name
    if key in _forums:
        key = f"{collection or 'default'}/{name}_{hash(forum_dir) % 10000}"

    _forums[key] = {
        "db_path": db_path,
        "media_index": media_index,
        "tar_path": tar_path,
        "tar_paths": tar_paths,
        "source_path": os.path.dirname(forum_dir),
        "collection": collection,
        "display_name": name,
    }
    return key


def _is_collection(dir_path: str) -> bool:
    """Determine if a directory is a collection (contains sub-forum dirs but no master.db itself).

    A collection is a directory where:
    - It does NOT have master.db directly
    - At least one of its subdirectories has master.db
    - It doesn't look like a forum name (heuristic: contains no Chinese chars or
      the subdirectories themselves contain master.db at multiple levels)
    """
    if os.path.exists(os.path.join(dir_path, "master.db")):
        return False
    sub_forum_count = 0
    try:
        for sub in os.listdir(dir_path):
            sub_path = os.path.join(dir_path, sub)
            if os.path.isdir(sub_path) and os.path.exists(os.path.join(sub_path, "master.db")):
                sub_forum_count += 1
                if sub_forum_count >= 2:
                    return True
    except OSError:
        pass
    return sub_forum_count >= 1


_scan_signature = None  # what the source folders looked like at the last scan


def _sources_signature() -> tuple:
    """Cheap fingerprint of the source folders: archive folder names and master.db mtimes.

    Covers both layouts discover_forums() understands (source/forum and
    source/collection/forum). Only directory listings and stat calls, no database access.
    """
    sig = []
    for source_dir in _sources:
        try:
            entries = sorted((e for e in os.scandir(source_dir) if e.is_dir() and not e.name.startswith("_")),
                             key=lambda e: e.name)
        except OSError:
            sig.append((source_dir, None))
            continue
        for entry in entries:
            try:
                sig.append((source_dir, entry.name, os.stat(os.path.join(entry.path, "master.db")).st_mtime_ns))
                continue
            except OSError:
                pass
            try:
                nested = sorted(
                    (sub.name, os.stat(os.path.join(sub.path, "master.db")).st_mtime_ns)
                    for sub in os.scandir(entry.path)
                    if sub.is_dir() and os.path.exists(os.path.join(sub.path, "master.db"))
                )
            except OSError:
                nested = []
            sig.append((source_dir, entry.name, tuple(nested)))
    return tuple(sig)


def refresh_forums_if_changed():
    """Rescan when archives were added, removed or rewritten on disk since the last scan.

    Lets the library pick up an archive folder that was copied in, moved away or
    deleted while the reader is running, without a restart.
    """
    if _sources_signature() != _scan_signature:
        discover_forums()


def discover_forums():
    """Scan all source directories for subdirectories containing master.db.

    Handles two structures:
    - Single forum: source_dir/forum_name/master.db
    - Collection: source_dir/collection_name/forum_a/master.db
                                             /forum_b/master.db
    """
    global _forums, _collections, _scan_signature
    _forums = {}
    _collections = {}
    _scan_signature = _sources_signature()

    for source_dir in _sources:
        if not os.path.isdir(source_dir):
            continue

        db_direct = os.path.join(source_dir, "master.db")
        if os.path.exists(db_direct):
            name = os.path.basename(source_dir)
            _load_forum_from_dir(source_dir, name)
            continue

        for name in os.listdir(source_dir):
            if name.startswith("_"):
                continue
            sub_dir = os.path.join(source_dir, name)
            if not os.path.isdir(sub_dir):
                continue

            if os.path.exists(os.path.join(sub_dir, "master.db")):
                _load_forum_from_dir(sub_dir, name)
            elif _is_collection(sub_dir):
                collection_forums = []
                for forum_name in os.listdir(sub_dir):
                    forum_dir = os.path.join(sub_dir, forum_name)
                    if os.path.isdir(forum_dir) and not forum_name.startswith("_"):
                        key = _load_forum_from_dir(forum_dir, forum_name, collection=name)
                        if key:
                            collection_forums.append(key)
                if collection_forums:
                    _collections[name] = {
                        "source_path": source_dir,
                        "forums": collection_forums,
                    }

    print(f"Loaded {len(_forums)} forum(s) in {len(_collections)} collection(s): "
          f"standalone={[k for k, v in _forums.items() if not v.get('collection')]}, "
          f"collections={list(_collections.keys())}")


def _resolve_forum(forum: str = None):
    """Resolve a forum identifier (key, display_name, or db forum_name) to its info dict."""
    if not forum:
        return list(_forums.values())[0] if _forums else None

    if forum in _forums:
        return _forums[forum]

    for v in _forums.values():
        if v.get("display_name") == forum:
            return v

    for v in _forums.values():
        try:
            conn = sqlite3.connect(v["db_path"], check_same_thread=False)
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT forum_name FROM forum LIMIT 1").fetchone()
            conn.close()
            if row and row["forum_name"] == forum:
                return v
        except Exception:
            pass

    return None


@contextmanager
def get_db(forum: str = None):
    """Get DB connection for a forum. Supports lookup by forum_key, display_name, or db forum_name."""
    info = _resolve_forum(forum)
    if not info:
        if _forums:
            info = list(_forums.values())[0]
        else:
            raise HTTPException(500, "No forum databases loaded")
    conn = sqlite3.connect(info["db_path"], check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    try:
        yield conn
    finally:
        conn.close()


@app.on_event("startup")
def startup():
    reload_sources()


if app_api is not None:
    app_api.bind(reload_sources)


# --- Source Management ---


class SourceRequest(BaseModel):
    path: str


@app.get("/api/sources")
def list_sources():
    """List all configured archive source directories."""
    return {"sources": _sources, "forums_loaded": len(_forums)}


@app.post("/api/sources")
def add_source(req: SourceRequest):
    """Add a new archive source directory. Validates and loads forums from it."""
    path = req.path.strip()
    if not path:
        raise HTTPException(400, "Path cannot be empty")
    path = os.path.abspath(path)
    if not os.path.isdir(path):
        raise HTTPException(400, f"Directory does not exist: {path}")

    has_db = os.path.exists(os.path.join(path, "master.db"))
    has_sub = any(
        os.path.exists(os.path.join(path, d, "master.db"))
        for d in os.listdir(path)
        if os.path.isdir(os.path.join(path, d))
    ) if not has_db else False

    if not has_db and not has_sub:
        raise HTTPException(400, "No master.db found in directory or its subdirectories")

    if path not in _sources:
        _sources.append(path)
        _save_sources()

    discover_forums()
    return {"sources": _sources, "forums_loaded": len(_forums)}


@app.delete("/api/sources")
def remove_source(req: SourceRequest):
    """Remove an archive source directory."""
    path = os.path.abspath(req.path.strip())
    if app_api is not None and app_api.is_archives_dir(path):
        raise HTTPException(400, "The app's archive folder is changed in settings, not removed")
    _sources[:] = [s for s in _sources if os.path.abspath(s) != path]
    _save_sources()
    discover_forums()
    return {"sources": _sources, "forums_loaded": len(_forums)}


# --- API Routes ---


_archive_summary_cache: dict = {}


def _archive_summary(conn: sqlite3.Connection, db_path: str) -> dict:
    """Post count and time range of an archive; cached until master.db changes."""
    try:
        stamp = os.path.getmtime(db_path)
    except OSError:
        stamp = None
    cached = _archive_summary_cache.get(db_path)
    if cached and cached[0] == stamp:
        return cached[1]
    span = conn.execute("SELECT MIN(create_time), MAX(create_time) FROM thread WHERE create_time > 0").fetchone()
    summary = {
        "archived_posts": conn.execute("SELECT COUNT(*) FROM post").fetchone()[0],
        "earliest_time": span[0],
        "latest_time": span[1],
    }
    _archive_summary_cache[db_path] = (stamp, summary)
    return summary


def _archive_size(forum_dir: str) -> int:
    total = 0
    try:
        for entry in os.scandir(forum_dir):
            if entry.is_file():
                total += entry.stat().st_size
    except OSError:
        pass
    return total


@app.get("/api/forums")
def list_forums():
    refresh_forums_if_changed()
    results = []
    for forum_key, info in _forums.items():
        try:
            conn = sqlite3.connect(info["db_path"], check_same_thread=False)
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                """SELECT f.forum_id, f.forum_name, f.member_num, f.post_num, f.thread_num, f.slogan
                   FROM forum f LIMIT 1"""
            ).fetchone()
            thread_count = conn.execute("SELECT COUNT(*) FROM thread").fetchone()[0]
            summary = _archive_summary(conn, info["db_path"])
            conn.close()
            archive_dir = os.path.dirname(info["db_path"])

            db_forum_name = row["forum_name"] if row and row["forum_name"] else info.get("display_name", forum_key)
            results.append({
                **summary,
                "archive_dir": archive_dir,
                "size_bytes": _archive_size(archive_dir),
                "updated_at": os.path.getmtime(info["db_path"]),
                "forum_id": row["forum_id"] if row else 0,
                "forum_key": forum_key,
                "forum_name": db_forum_name,
                "collection": info.get("collection"),
                "member_num": row["member_num"] if row else 0,
                "post_num": row["post_num"] if row else 0,
                "thread_num": row["thread_num"] if row else 0,
                "slogan": row["slogan"] if row else "",
                "archived_threads": thread_count,
                "media_files": len(info["media_index"].get("files", {})),
            })
        except Exception:
            results.append({
                "forum_key": forum_key,
                "forum_name": info.get("display_name", forum_key),
                "collection": info.get("collection"),
                "archived_threads": 0,
            })

    return sorted(results, key=lambda x: x.get("archived_threads", 0), reverse=True)


@app.get("/api/collections")
def list_collections():
    """List all detected collections and their contained forums."""
    result = []
    for name, coll in _collections.items():
        result.append({
            "name": name,
            "forum_count": len(coll["forums"]),
            "forums": coll["forums"],
        })
    return result


@app.get("/api/stats")
def get_stats():
    refresh_forums_if_changed()
    total_threads = 0
    total_posts = 0
    total_users = 0
    earliest = None
    latest = None

    for info in _forums.values():
        try:
            conn = sqlite3.connect(info["db_path"], check_same_thread=False)
            total_threads += conn.execute("SELECT COUNT(*) FROM thread").fetchone()[0]
            total_posts += conn.execute("SELECT COUNT(*) FROM post").fetchone()[0]
            total_users += conn.execute("SELECT COUNT(DISTINCT portrait) FROM user").fetchone()[0]
            e = conn.execute("SELECT MIN(create_time) FROM thread WHERE create_time > 0").fetchone()[0]
            l = conn.execute("SELECT MAX(create_time) FROM thread").fetchone()[0]
            if e and (earliest is None or e < earliest):
                earliest = e
            if l and (latest is None or l > latest):
                latest = l
            conn.close()
        except Exception:
            pass

    media_count = sum(len(v["media_index"].get("files", {})) for v in _forums.values())

    return {
        "forums": len(_forums),
        "threads": total_threads,
        "posts": total_posts,
        "users": total_users,
        "earliest_time": earliest,
        "latest_time": latest,
        "media_files": media_count,
    }


# --- Search ---

# Content fragment types written by the scraper (scraper/src/pojo/content_frag.py).
_FRAG_TEXT, _FRAG_EMOJI, _FRAG_AT, _FRAG_LINK, _FRAG_TIEBAPLUS = 1, 2, 4, 5, 6
_SNIPPET_BEFORE = 30
_SNIPPET_LEN = 100
_FTS_OPERATORS = {"AND", "OR", "NOT", "NEAR"}


def _plain_text(contents: str) -> str:
    """Readable text of a post's JSON contents: text, @mentions, link titles, emoji labels."""
    try:
        frags = json.loads(contents)
    except (TypeError, ValueError):
        return contents or ""
    if not isinstance(frags, list):
        return str(frags)
    parts = []
    for frag in frags:
        if not isinstance(frag, dict):
            continue
        kind = frag.get("type")
        if kind in (_FRAG_TEXT, _FRAG_AT, _FRAG_TIEBAPLUS):
            parts.append(frag.get("text") or "")
        elif kind == _FRAG_LINK:
            parts.append(frag.get("title") or frag.get("raw_url") or "")
        elif kind == _FRAG_EMOJI and frag.get("desc"):
            parts.append(f"[{frag['desc']}]")
    return re.sub(r"\s+", " ", " ".join(parts)).strip()


def _query_terms(q: str) -> list[str]:
    """Plain search terms from an FTS query, for highlighting."""
    words = re.split(r"\s+", re.sub(r'["*()^:]', " ", q))
    return [w for w in words if w and w not in _FTS_OPERATORS]


def _make_snippet(text: str, terms: list[str]) -> str:
    """HTML-escaped excerpt around the first hit, with every term wrapped in <mark>."""
    lower = text.lower()
    hits = [i for i in (lower.find(t.lower()) for t in terms) if i >= 0]
    start = max(0, min(hits) - _SNIPPET_BEFORE) if hits else 0
    end = min(len(text), start + _SNIPPET_LEN)
    excerpt = html.escape(text[start:end])
    if terms:
        pattern = "|".join(re.escape(html.escape(t)) for t in sorted(terms, key=len, reverse=True))
        excerpt = re.sub(pattern, lambda m: f"<mark>{m.group(0)}</mark>", excerpt, flags=re.IGNORECASE)
    return ("..." if start > 0 else "") + excerpt + ("..." if end < len(text) else "")


def _fts(conn: sqlite3.Connection, sql: str, q: str, *params):
    """Run an FTS query; if the text is not valid FTS syntax, retry it as one quoted phrase."""
    try:
        return conn.execute(sql, (q, *params)).fetchall()
    except sqlite3.OperationalError:
        phrase = '"' + q.replace('"', '""') + '"'
        return conn.execute(sql, (phrase, *params)).fetchall()


_SEARCH_SQL = """SELECT pf.tid, pf.post_id, pf.floor, pf.contents AS post_contents,
                        p.create_time AS post_time,
                        t.title, t.forum_name, t.view_num, t.reply_num, t.agree,
                        t.create_time, t.status
                 FROM post_fts pf
                 JOIN thread t ON t.tid = pf.tid
                 LEFT JOIN post p ON p.id = pf.post_id
                 WHERE pf.contents MATCH ?
                 ORDER BY rank
                 LIMIT ? OFFSET ?"""


def _search_posts(q: str, forum: Optional[str], page: int, page_size: int) -> dict:
    """Full-text search over posts.

    Without a forum, every loaded forum is searched, one after another, so results
    are paged across forums in load order (relevance-ordered within each forum).
    """
    if forum:
        info = _resolve_forum(forum)
        if not info:
            raise HTTPException(404, f"Forum '{forum}' not found")
        targets = [info]
    else:
        targets = list(_forums.values())
    if not targets:
        raise HTTPException(500, "No forum databases loaded")

    terms = _query_terms(q)
    total = 0
    items = []
    skip = (page - 1) * page_size
    for info in targets:
        conn = sqlite3.connect(info["db_path"], check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            count = _fts(conn, "SELECT COUNT(*) FROM post_fts WHERE contents MATCH ?", q)[0][0]
            total += count
            want = page_size - len(items)
            if want <= 0 or skip >= count:
                skip = max(0, skip - count)
                continue
            for row in _fts(conn, _SEARCH_SQL, q, want, skip):
                item = dict(row)
                item["snippet"] = _make_snippet(_plain_text(item.pop("post_contents")), terms)
                item["forum_key"] = info.get("forum_key") or info.get("display_name")
                items.append(item)
            skip = 0
        except sqlite3.Error as exc:
            print(f"Search failed in {info.get('db_path')}: {exc}")
        finally:
            conn.close()

    return {"total": total, "page": page, "page_size": page_size, "items": items}


@app.get("/api/threads")
def list_threads(
    forum: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    q: Optional[str] = None,
    sort: str = Query("create_time", pattern="^(create_time|reply_num|view_num|agree)$"),
    order: str = Query("desc", pattern="^(asc|desc)$"),
):
    if q and q.strip():
        return _search_posts(q.strip(), forum, page, page_size)

    offset = (page - 1) * page_size

    with get_db(forum) as db:
        count_row = db.execute("SELECT COUNT(*) FROM thread").fetchone()
        total = count_row[0]

        rows = db.execute(
            f"""SELECT tid, title, forum_name, view_num, reply_num,
                       agree, create_time, status
                FROM thread
                ORDER BY {sort} {order}
                LIMIT ? OFFSET ?""",
            [page_size, offset],
        ).fetchall()

        return {
            "total": total,
            "page": page,
            "page_size": page_size,
            "items": [dict(r) for r in rows],
        }


@app.get("/api/thread/{tid}")
def get_thread(tid: int, forum: Optional[str] = None):
    # Find which forum this tid belongs to
    target_forum = forum
    if not target_forum:
        for fname, info in _forums.items():
            conn = sqlite3.connect(info["db_path"], check_same_thread=False)
            exists = conn.execute("SELECT 1 FROM thread WHERE tid = ?", (tid,)).fetchone()
            conn.close()
            if exists:
                target_forum = fname
                break

    if not target_forum:
        raise HTTPException(404, "Thread not found in any forum")

    with get_db(target_forum) as db:
        thread = db.execute("SELECT * FROM thread WHERE tid = ?", (tid,)).fetchone()
        if not thread:
            raise HTTPException(404, "Thread not found")

        posts = db.execute(
            """SELECT id, floor, contents, user_id, agree, disagree,
                      create_time, is_thread_author, sign, reply_num, parent_id, reply_to_id
               FROM post WHERE tid = ? AND parent_id = 0
               ORDER BY floor ASC""",
            (tid,),
        ).fetchall()

        sub_posts = db.execute(
            """SELECT id, floor, contents, user_id, agree, disagree,
                      create_time, is_thread_author, sign, parent_id, reply_to_id
               FROM post WHERE tid = ? AND parent_id != 0
               ORDER BY id ASC""",
            (tid,),
        ).fetchall()

        # Check if user_id column exists (older merged DBs may lack it)
        user_cols = {r[1] for r in db.execute("PRAGMA table_info('user')").fetchall()}
        if "user_id" in user_cols:
            users = db.execute(
                """SELECT portrait, nickname, username, avatar, level, gender, ip, is_vip, user_id
                   FROM user WHERE tid = ?""",
                (tid,),
            ).fetchall()
        else:
            users = db.execute(
                """SELECT portrait, nickname, username, avatar, level, gender, ip, is_vip
                   FROM user WHERE tid = ?""",
                (tid,),
            ).fetchall()

    # Media file list
    media_files = []
    forum_info = _forums.get(target_forum, {})
    for path in forum_info.get("media_index", {}).get("files", {}):
        if path.startswith(f"{tid}/"):
            media_files.append(path)

    # Build users dict keyed by user_id for direct post.user_id lookup
    users_dict = {}
    for r in users:
        u = dict(r)
        uid = u.get("user_id", 0)
        if uid:
            users_dict[str(uid)] = u
        users_dict[u["portrait"]] = u

    return {
        "thread": dict(thread),
        "forum_dir": target_forum,
        "posts": [dict(p) for p in posts],
        "sub_posts": [dict(p) for p in sub_posts],
        "users": users_dict,
        "media_files": media_files,
    }


def _read_member_at(tar_path: str, name: str, offset):
    """Seek straight to a member and read it. None if the offset does not hold it.

    A tar has no central directory, so without an offset the only way to locate a
    member is to walk the archive from the start. On a multi-gigabyte tar that
    costs a full read per request, which is why the index records offsets.
    """
    if offset is None:
        return None
    try:
        with open(tar_path, "rb") as fh:
            fh.seek(offset)
            with tarfile.open(fileobj=fh, mode="r:") as tf:
                member = tf.next()
                if member is None or member.name != name:
                    return None
                extracted = tf.extractfile(member)
                return extracted.read() if extracted else None
    except Exception:
        return None


def _read_member_by_scan(tar_path: str, name: str):
    """Walk the tar looking for a member by name. Fallback for stale offsets."""
    try:
        with tarfile.open(tar_path, "r:") as tf:
            for member in tf:
                if member.name == name:
                    extracted = tf.extractfile(member)
                    return extracted.read() if extracted else None
    except Exception:
        return None
    return None


@app.get("/api/media/{forum}/{path:path}")
def get_media(forum: str, path: str):
    """Read media file on demand from tar archive."""
    if forum not in _forums:
        raise HTTPException(404, f"Forum '{forum}' not found")

    forum_info = _forums[forum]
    file_info = forum_info["media_index"].get("files", {}).get(path)

    if not file_info:
        raise HTTPException(404, f"Media file '{path}' not found")

    tar_paths = forum_info.get("tar_paths") or {}
    # v2 indexes name the owning tar per entry; older ones fall back to the
    # archive default resolved at load time.
    tar_path = tar_paths.get(file_info.get("tar")) or forum_info["tar_path"]
    if not tar_path or not os.path.exists(tar_path):
        raise HTTPException(500, "Tar file not found")

    data = _read_member_at(tar_path, path, file_info.get("offset"))
    if data is None:
        # Stale or absent offset: fall back to a name scan across every tar.
        for candidate in (tar_path, *tar_paths.values()):
            data = _read_member_by_scan(candidate, path)
            if data is not None:
                break
    if data is None:
        raise HTTPException(404, "File not found in tar")

    ext = os.path.splitext(path)[1].lower()
    content_types = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".gif": "image/gif",
        ".webp": "image/webp",
        ".bmp": "image/bmp",
        ".mp4": "video/mp4",
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
    }
    content_type = content_types.get(ext, "application/octet-stream")

    return Response(content=data, media_type=content_type, headers={
        "Cache-Control": "public, max-age=31536000",
    })


@app.get("/api/search/suggest")
def search_suggest(q: str = Query(..., min_length=1)):
    """Search suggestions across all forums by thread title."""
    results = []
    for forum_name, info in _forums.items():
        try:
            conn = sqlite3.connect(info["db_path"], check_same_thread=False)
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT tid, title, forum_name FROM thread WHERE title LIKE ? LIMIT 5",
                (f"%{q}%",),
            ).fetchall()
            results.extend(dict(r) for r in rows)
            conn.close()
        except Exception:
            pass
    return results[:10]


@app.get("/api/thread/{tid}/timeline")
def get_thread_timeline(tid: int, forum: Optional[str] = None):
    """Get thread timeline."""
    target_forum = forum
    if not target_forum:
        for fname, info in _forums.items():
            conn = sqlite3.connect(info["db_path"], check_same_thread=False)
            if conn.execute("SELECT 1 FROM thread WHERE tid = ?", (tid,)).fetchone():
                target_forum = fname
            conn.close()
            if target_forum:
                break

    if not target_forum:
        raise HTTPException(404, "Thread not found")

    with get_db(target_forum) as db:
        rows = db.execute(
            """SELECT id, floor, contents, user_id, create_time,
                      is_thread_author, parent_id
               FROM post WHERE tid = ?
               ORDER BY create_time ASC""",
            (tid,),
        ).fetchall()
        return [dict(r) for r in rows]


# --- Built frontend (single-process reader) ---

_INDEX_INJECT = "<script>window.__TIEBA_SAME_ORIGIN__=true</script>"


def _frontend_index() -> str:
    page = (FRONTEND_DIR / "index.html").read_text(encoding="utf-8")
    return page.replace("</head>", _INDEX_INJECT + "</head>", 1)


if (FRONTEND_DIR / "index.html").is_file():

    @app.get("/{full_path:path}", include_in_schema=False)
    def frontend(full_path: str):
        """Serve the built reader; unknown paths fall back to index.html (client-side routes)."""
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(404, "Not found")
        root = FRONTEND_DIR.resolve()
        if full_path:
            candidate = (root / full_path).resolve()
            if candidate.is_file() and root in candidate.parents:
                headers = {"Cache-Control": "public, max-age=31536000, immutable"}                     if full_path.startswith("assets/") else None
                return FileResponse(candidate, headers=headers)
        return HTMLResponse(_frontend_index(), headers={"Cache-Control": "no-cache"})
