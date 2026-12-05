import pytest

from pipi.downloader import Downloader


def test_only_remote_http_urls_are_accepted():
    assert Downloader._validate_remote_url("https://soundcloud.com/user") == "https://soundcloud.com/user"
    assert Downloader._validate_remote_url("http://example.com/playlist") == "http://example.com/playlist"
    for value in ("file:///C:/Windows/win.ini", "javascript:alert(1)", "not-a-url", "ftp://example.com/file"):
        with pytest.raises(ValueError):
            Downloader._validate_remote_url(value)
