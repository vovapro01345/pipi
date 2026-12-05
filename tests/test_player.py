from pipi.database import Store
from pipi.player import Player


def test_setting_same_speed_does_not_touch_store(tmp_path):
    store = Store(tmp_path / "player.db")
    player = Player(store)

    def fail_if_saved(*_args, **_kwargs):
        raise AssertionError("unchanged speed must not restart or persist playback")

    store.set = fail_if_saved
    assert player.set_speed(1.0) == 1.0
    player.close()
    store.close()


def test_uncommon_audio_formats_use_ffmpeg_fallback():
    assert Player._needs_conversion("track.flac") is True
    assert Player._needs_conversion("track.m4a") is True
    assert Player._needs_conversion("track.mp3") is False
    assert Player._needs_conversion("track.ogg") is False
    assert Player._needs_conversion("track.wav") is False


def test_listened_time_excludes_seek_offset_and_pauses(tmp_path, monkeypatch):
    import pipi.player as player_module

    store = Store(tmp_path / "listen.db")
    player = Player(store)
    player.path = "fake.mp3"
    player.duration = 300.0
    player._speed = 2.0
    player._played_sec = 12.0
    player._seek_base = 180.0
    player._started_at = 100.0
    player.state = "playing"
    monkeypatch.setattr(player_module.time, "monotonic", lambda: 103.0)

    assert player.position() == 186.0
    assert player._total_played() == 18.0

    player.state = "paused"
    assert player._total_played() == 12.0
    player.close()
    store.close()
