"""Thread-safe SQLite storage for tracks, settings, history and playlists."""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator

log = logging.getLogger(__name__)


class Store:
    def __init__(self, path: str | Path):
        db_path = Path(path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(str(db_path), check_same_thread=False, timeout=15)
        self.conn.row_factory = sqlite3.Row
        with self._lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA synchronous=NORMAL")
            self.conn.execute("PRAGMA foreign_keys=ON")
            self.conn.executescript("""
                CREATE TABLE IF NOT EXISTS tracks (
                    path TEXT PRIMARY KEY,
                    title TEXT NOT NULL DEFAULT '',
                    artist TEXT NOT NULL DEFAULT '',
                    album TEXT NOT NULL DEFAULT '',
                    duration REAL NOT NULL DEFAULT 0,
                    mtime REAL NOT NULL DEFAULT 0,
                    added TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS favorites (
                    path TEXT PRIMARY KEY,
                    added TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS stats (
                    path TEXT PRIMARY KEY,
                    plays INTEGER NOT NULL DEFAULT 0,
                    last_played TEXT,
                    total_sec REAL NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS user_playlists (
                    name TEXT PRIMARY KEY,
                    tracks TEXT NOT NULL DEFAULT '[]'
                );
            """)
            # Older releases may have had smaller tables. Migrate them in place
            # instead of asking users to delete their database.
            table_migrations = {
                "tracks": {
                    "path": None,
                    "title": "TEXT NOT NULL DEFAULT ''",
                    "artist": "TEXT NOT NULL DEFAULT ''",
                    "album": "TEXT NOT NULL DEFAULT ''",
                    "duration": "REAL NOT NULL DEFAULT 0",
                    "mtime": "REAL NOT NULL DEFAULT 0",
                    "added": "TEXT NOT NULL DEFAULT ''",
                },
                "settings": {"key": None, "value": "TEXT NOT NULL DEFAULT 'null'"},
                "favorites": {"path": None, "added": "TEXT NOT NULL DEFAULT ''"},
                "stats": {
                    "path": None,
                    "plays": "INTEGER NOT NULL DEFAULT 0",
                    "last_played": "TEXT",
                    "total_sec": "REAL NOT NULL DEFAULT 0",
                },
                "user_playlists": {"name": None, "tracks": "TEXT NOT NULL DEFAULT '[]'"},
            }
            for table, columns in table_migrations.items():
                existing = {row["name"] for row in self.conn.execute(f"PRAGMA table_info({table})").fetchall()}
                key_column = next(name for name, declaration in columns.items() if declaration is None)
                if key_column not in existing:
                    raise sqlite3.DatabaseError(f"Existing {table} table has no '{key_column}' column")
                for column, declaration in columns.items():
                    if declaration is not None and column not in existing:
                        self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")
                primary_keys = {row["name"] for row in self.conn.execute(f"PRAGMA table_info({table})").fetchall() if row["pk"]}
                if key_column not in primary_keys:
                    # Keep the latest duplicate entry before adding a unique key.
                    self.conn.execute(
                        f"DELETE FROM {table} WHERE rowid NOT IN (SELECT MAX(rowid) FROM {table} GROUP BY {key_column})"
                    )
                    self.conn.execute(f"CREATE UNIQUE INDEX IF NOT EXISTS idx_{table}_{key_column}_unique ON {table}({key_column})")
            self.conn.execute("CREATE INDEX IF NOT EXISTS idx_tracks_title ON tracks(title)")
            self.conn.execute("CREATE INDEX IF NOT EXISTS idx_tracks_artist ON tracks(artist)")
            self.conn.execute("CREATE INDEX IF NOT EXISTS idx_stats_last_played ON stats(last_played)")
            self.conn.execute("PRAGMA user_version=1")
        self._meta_cache: dict[str, tuple[str, str, float]] = {}
        self._meta_lock = threading.RLock()
        self.refresh_meta()

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                self.conn.execute("BEGIN IMMEDIATE")
                yield self.conn
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise

    def _one(self, sql: str, params: tuple = ()) -> sqlite3.Row | None:
        with self._lock:
            return self.conn.execute(sql, params).fetchone()

    def _all(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self.conn.execute(sql, params).fetchall()

    def _write(self, sql: str, params: tuple = ()) -> None:
        with self._transaction() as conn:
            conn.execute(sql, params)

    def get(self, key: str, default: Any = None) -> Any:
        row = self._one("SELECT value FROM settings WHERE key=?", (key,))
        if row is None:
            return default
        try:
            return json.loads(row["value"])
        except (TypeError, json.JSONDecodeError):
            log.warning("Invalid JSON setting %s; using default", key)
            return default

    def set(self, key: str, value: Any) -> None:
        encoded = json.dumps(value, ensure_ascii=False)
        self._write("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, encoded))

    def refresh_meta(self) -> None:
        rows = self._all("SELECT path,title,artist,duration FROM tracks")
        with self._meta_lock:
            self._meta_cache = {r["path"]: (r["title"], r["artist"], r["duration"]) for r in rows}

    def track_meta(self, path: str):
        with self._meta_lock:
            return self._meta_cache.get(str(Path(path).resolve())) or self._meta_cache.get(path)

    def upsert_track(self, path: str, title: str, artist: str = "", album: str = "", duration: float = 0.0, mtime: float = 0.0) -> None:
        normalized = str(Path(path).resolve())
        now = datetime.now(timezone.utc).isoformat()
        with self._transaction() as conn:
            conn.execute("""
                INSERT INTO tracks(path,title,artist,album,duration,mtime,added)
                VALUES(?,?,?,?,?,?,?)
                ON CONFLICT(path) DO UPDATE SET
                    title=excluded.title, artist=excluded.artist, album=excluded.album,
                    duration=excluded.duration, mtime=excluded.mtime
            """, (normalized, title, artist, album, max(0.0, float(duration or 0)), float(mtime or 0), now))
        with self._meta_lock:
            self._meta_cache[normalized] = (title, artist, max(0.0, float(duration or 0)))

    def upsert_tracks(self, rows: Iterable[tuple[str, str, str, str, float, float]]) -> int:
        data = []
        now = datetime.now(timezone.utc).isoformat()
        for path, title, artist, album, duration, mtime in rows:
            data.append((str(Path(path).resolve()), title, artist, album, max(0.0, float(duration or 0)), float(mtime or 0), now))
        if not data:
            return 0
        with self._transaction() as conn:
            conn.executemany("""
                INSERT INTO tracks(path,title,artist,album,duration,mtime,added)
                VALUES(?,?,?,?,?,?,?)
                ON CONFLICT(path) DO UPDATE SET
                    title=excluded.title, artist=excluded.artist, album=excluded.album,
                    duration=excluded.duration, mtime=excluded.mtime
            """, data)
        with self._meta_lock:
            for path, title, artist, _album, duration, _mtime, _added in data:
                self._meta_cache[path] = (title, artist, duration)
        return len(data)

    def remove_missing(self, existing_paths: set[str]) -> int:
        normalized = {str(Path(p).resolve()) for p in existing_paths}
        rows = self._all("SELECT path FROM tracks")
        missing = [r["path"] for r in rows if r["path"] not in normalized]
        if not missing:
            return 0
        with self._transaction() as conn:
            conn.executemany("DELETE FROM tracks WHERE path=?", [(p,) for p in missing])
        with self._meta_lock:
            for p in missing:
                self._meta_cache.pop(p, None)
        return len(missing)

    def all_paths(self) -> list[str]:
        return [r["path"] for r in self._all("SELECT path FROM tracks ORDER BY artist COLLATE NOCASE,title COLLATE NOCASE")]

    def search(self, query: str, limit: int = 500) -> list[str]:
        q = query.strip().casefold()
        if not q:
            return []
        limit = max(1, min(int(limit), 5000))
        # Python casefold provides Unicode-aware matching (including Cyrillic),
        # unlike SQLite's built-in LIKE/NOCASE, which only folds ASCII by default.
        rows = self._all("SELECT path,title,artist,album FROM tracks ORDER BY title COLLATE NOCASE")
        matches: list[str] = []
        for row in rows:
            values = (row["path"], row["title"], row["artist"], row["album"])
            if any(q in str(value or "").casefold() for value in values):
                matches.append(row["path"])
                if len(matches) >= limit:
                    break
        return matches

    def is_fav(self, path: str) -> bool:
        return self._one("SELECT 1 FROM favorites WHERE path=?", (str(Path(path).resolve()),)) is not None

    def toggle_fav(self, path: str) -> bool:
        normalized = str(Path(path).resolve())
        with self._transaction() as conn:
            row = conn.execute("SELECT 1 FROM favorites WHERE path=?", (normalized,)).fetchone()
            if row:
                conn.execute("DELETE FROM favorites WHERE path=?", (normalized,))
                result = False
            else:
                conn.execute("INSERT INTO favorites(path,added) VALUES(?,?)", (normalized, datetime.now(timezone.utc).isoformat()))
                result = True
        return result

    def favs(self) -> list[str]:
        return [r["path"] for r in self._all("SELECT path FROM favorites ORDER BY added DESC")]

    def record_play(self, path: str, seconds: float) -> None:
        normalized = str(Path(path).resolve())
        now = datetime.now(timezone.utc).isoformat()
        sec = max(0.0, float(seconds or 0))
        with self._transaction() as conn:
            conn.execute("""
                INSERT INTO stats(path,plays,last_played,total_sec) VALUES(?,1,?,?)
                ON CONFLICT(path) DO UPDATE SET
                    plays=stats.plays+1,last_played=excluded.last_played,total_sec=stats.total_sec+excluded.total_sec
            """, (normalized, now, sec))

    def plays(self, path: str) -> int:
        row = self._one("SELECT plays FROM stats WHERE path=?", (str(Path(path).resolve()),))
        return int(row["plays"]) if row else 0

    def recent(self, limit: int = 100) -> list[str]:
        return [r["path"] for r in self._all("SELECT path FROM stats WHERE last_played IS NOT NULL ORDER BY last_played DESC LIMIT ?", (max(1, min(int(limit), 5000)),))]

    def top(self, limit: int = 100) -> list[str]:
        return [r["path"] for r in self._all("SELECT path FROM stats WHERE plays>0 ORDER BY plays DESC,last_played DESC LIMIT ?", (max(1, min(int(limit), 5000)),))]

    def my_playlists(self) -> list[str]:
        return [r["name"] for r in self._all("SELECT name FROM user_playlists ORDER BY name COLLATE NOCASE")]

    def get_mypl(self, name: str) -> list[str]:
        row = self._one("SELECT tracks FROM user_playlists WHERE name=?", (name,))
        if not row:
            return []
        try:
            value = json.loads(row["tracks"])
            return [str(p) for p in value] if isinstance(value, list) else []
        except (TypeError, json.JSONDecodeError):
            log.warning("Invalid playlist data: %s", name)
            return []

    def save_mypl(self, name: str, tracks: list[str]) -> None:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Playlist name cannot be empty")
        paths = list(dict.fromkeys(str(Path(p).resolve()) for p in tracks))
        encoded = json.dumps(paths, ensure_ascii=False)
        self._write("INSERT INTO user_playlists(name,tracks) VALUES(?,?) ON CONFLICT(name) DO UPDATE SET tracks=excluded.tracks", (clean_name, encoded))

    def close(self) -> None:
        with self._lock:
            try:
                self.conn.close()
            except sqlite3.Error:
                log.exception("Could not close the database")
