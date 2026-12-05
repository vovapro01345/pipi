from pathlib import Path

from pipi.database import Store
from pipi.library import Library


def test_scan_indexes_audio_files_and_skips_hidden_dirs(tmp_path: Path):
    root = tmp_path / "music"
    root.mkdir()
    (root / "song.mp3").write_bytes(b"dummy")
    hidden = root / ".covers"
    hidden.mkdir()
    (hidden / "not-a-track.mp3").write_bytes(b"dummy")

    store = Store(tmp_path / "library.db")
    library = Library(root, store)
    indexed, removed = library.scan()

    assert indexed == 1
    assert removed == 0
    assert len(store.all_paths()) == 1
    assert Path(store.all_paths()[0]).name == "song.mp3"
    store.close()


def test_partial_scan_does_not_remove_existing_tracks(tmp_path: Path, monkeypatch):
    root = tmp_path / "music"
    root.mkdir()
    existing = root / "kept.mp3"
    existing.write_bytes(b"dummy")
    store = Store(tmp_path / "partial.db")
    store.upsert_track(str(existing), "kept")

    def partially_failed_scan(_root, onerror=None):
        if onerror:
            onerror(PermissionError("simulated unreadable directory"))
        yield existing

    monkeypatch.setattr("pipi.library.iter_audio_files", partially_failed_scan)
    _indexed, removed = Library(root, store).scan(remove_missing=True)
    assert removed == 0
    assert store.all_paths() == [str(existing.resolve())]
    store.close()
