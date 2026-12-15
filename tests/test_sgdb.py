"""SteamGridDB client, against a fake server (no real requests)."""

import io
import json
import urllib.error

import pytest

import sgdb


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def serve(monkeypatch, handler):
    calls = []

    def urlopen(req, timeout=None):
        calls.append(req)
        result = handler(req)
        if isinstance(result, Exception):
            raise result
        return FakeResponse(json.dumps(result).encode())
    monkeypatch.setattr(sgdb.urllib.request, "urlopen", urlopen)
    return calls


def test_no_key_gives_friendly_error():
    with pytest.raises(sgdb.SGDBError, match="API key"):
        sgdb.search("", "portal")


def test_search_sends_key_and_parses(monkeypatch):
    calls = serve(monkeypatch, lambda req: {"success": True, "data": [
        {"id": 1, "name": "Portal", "release_date": 1192752000, "verified": True}]})
    games = sgdb.search("KEY", "portal 2")
    assert games == [{"id": 1, "name": "Portal", "year": "2007", "verified": True}]
    assert calls[0].get_header("Authorization") == "Bearer KEY"
    assert "portal%202" in calls[0].full_url


def test_empty_search_does_not_call_server(monkeypatch):
    calls = serve(monkeypatch, lambda req: {"data": []})
    assert sgdb.search("KEY", "   ") == []
    assert calls == []


@pytest.mark.parametrize("code, message", [(401, "rejected"), (403, "rejected"), (500, "error 500")])
def test_http_errors_become_readable(monkeypatch, code, message):
    serve(monkeypatch, lambda req: urllib.error.HTTPError(req.full_url, code, "x", {}, None))
    with pytest.raises(sgdb.SGDBError, match=message):
        sgdb.check_key("KEY")


def test_404_means_no_results(monkeypatch):
    serve(monkeypatch, lambda req: urllib.error.HTTPError(req.full_url, 404, "x", {}, None))
    assert sgdb.search("KEY", "nothing") == []


def test_offline_error(monkeypatch):
    serve(monkeypatch, lambda req: urllib.error.URLError("no network"))
    with pytest.raises(sgdb.SGDBError, match="Couldn't reach"):
        sgdb.search("KEY", "portal")


def test_images_requires_numeric_game_id():
    with pytest.raises(sgdb.SGDBError, match="Pick a game"):
        sgdb.images("KEY", "abc", "cover")


def test_images_are_safe_for_work_and_static(monkeypatch):
    calls = serve(monkeypatch, lambda req: {"success": True, "data": [
        {"url": "https://x/1.png", "thumb": "https://x/1t.png", "width": 600, "height": 900, "score": 3},
        {"thumb": "no url: skipped"}]})
    imgs = sgdb.images("KEY", 42, "cover")
    assert imgs == [{"url": "https://x/1.png", "thumb": "https://x/1t.png", "w": 600, "h": 900, "style": "",
                     "score": 3}]
    assert "nsfw=false" in calls[0].full_url and "types=static" in calls[0].full_url
