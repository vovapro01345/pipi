from pathlib import Path

from pipi.database import Store


def test_volume_zero_is_preserved(tmp_path: Path):
    store = Store(tmp_path / "test.db")
    store.set("volume", 0.0)
    assert store.get("volume", 1.0) == 0.0
    store.close()


def test_track_search_favorites_and_stats(tmp_path: Path):
    music = tmp_path / "track.mp3"
    music.write_bytes(b"not really an mp3; database test only")
    store = Store(tmp_path / "test.db")
    store.upsert_track(str(music), "Night Drive", "Test Artist", "Demo", 123, music.stat().st_mtime)

    assert store.all_paths() == [str(music.resolve())]
    assert store.search("night") == [str(music.resolve())]
    assert store.toggle_fav(str(music)) is True
    assert store.is_fav(str(music)) is True
    store.record_play(str(music), 30)
    assert store.plays(str(music)) == 1
    assert store.recent(5) == [str(music.resolve())]
    store.close()


def test_playlist_roundtrip(tmp_path: Path):
    store = Store(tmp_path / "test.db")
    store.save_mypl("Favorites", ["a.mp3", "b.mp3", "a.mp3"])
    assert store.get_mypl("Favorites") == [str(Path("a.mp3").resolve()), str(Path("b.mp3").resolve())]
    store.close()


def test_search_treats_wildcards_as_literal_characters(tmp_path: Path):
    store = Store(tmp_path / "search.db")
    literal = tmp_path / "100%_real.mp3"
    other = tmp_path / "100percentXreal.mp3"
    literal.write_bytes(b"x")
    other.write_bytes(b"x")
    store.upsert_track(str(literal), "100%_real")
    store.upsert_track(str(other), "100percentXreal")
    assert store.search("100%_real") == [str(literal.resolve())]
    store.close()


def test_legacy_tracks_table_is_migrated_without_losing_rows(tmp_path: Path):
    import sqlite3

    db_path = tmp_path / "legacy.db"
    legacy_path = str((tmp_path / "old.mp3").resolve())
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE tracks(path TEXT PRIMARY KEY, title TEXT, artist TEXT, duration REAL)")
    conn.execute("INSERT INTO tracks(path,title,artist,duration) VALUES(?,?,?,?)", (legacy_path, "Old", "Artist", 42))
    conn.commit()
    conn.close()

    store = Store(db_path)
    assert store.all_paths() == [legacy_path]
    assert store.track_meta(legacy_path) == ("Old", "Artist", 42.0)
    store.upsert_track(legacy_path, "Updated", "Artist", "Album", 50, 123)
    assert store.track_meta(legacy_path) == ("Updated", "Artist", 50.0)
    store.close()


def test_search_is_unicode_case_insensitive(tmp_path: Path):
    store = Store(tmp_path / "unicode.db")
    music = tmp_path / "song.mp3"
    music.write_bytes(b"x")
    store.upsert_track(str(music), "Привет Мир", "Исполнитель")
    assert store.search("ПРИВЕТ") == [str(music.resolve())]
    assert store.search("исполнитель") == [str(music.resolve())]
    store.close()
