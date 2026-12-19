"""Steam store names for games whose manifest only says "appid_123". The network is faked."""

import io
import json
import os

import pytest

import art
import scanner


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


@pytest.fixture
def store(monkeypatch, tmp_path):
    """Fake Steam store: answers with `store.answer` (an exception is raised instead of answered)."""
    state = {"answer": {}, "urls": []}

    def urlopen(req, timeout=None):
        state["urls"].append(req.full_url)
        if isinstance(state["answer"], Exception):
            raise state["answer"]
        return FakeResponse(json.dumps(state["answer"]).encode())

    monkeypatch.setattr(art.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(art, "ART_DIR", str(tmp_path / "art"))
    monkeypatch.setattr(scanner, "steam_path", lambda: None)
    return state


def found(name):
    return {"674940": {"success": True, "data": {"name": name}}}


def test_name_found_and_cached(store):
    a = art.Art()
    store["answer"] = found("  Stick Fight: The Game ")
    assert a.fetch_steam_name(674940) == "Stick Fight: The Game"
    assert a.fetch_steam_name("674940") == "Stick Fight: The Game" and len(store["urls"]) == 1
    assert "appids=674940" in store["urls"][0]
    assert art.Art().steam_name(674940) == "Stick Fight: The Game"  # saved for the next start


@pytest.mark.parametrize("answer", [{"674940": {"success": False}}, found(""), {}, OSError("offline")])
def test_miss_is_cached_and_retried_later(store, monkeypatch, answer):
    now = [1_000_000.0]
    monkeypatch.setattr(art.time, "time", lambda: now[0])
    a = art.Art()
    store["answer"] = answer
    assert a.fetch_steam_name(674940) is None
    assert a.steam_name(674940) is None  # a miss isn't a name
    with open(os.path.join(art.ART_DIR, "steamnames.json"), encoding="utf-8") as f:
        assert json.load(f) == {"674940": {"miss": now[0]}}

    store["answer"] = found("Stick Fight: The Game")
    now[0] += art.Art.NAME_RETRY - 60
    assert art.Art().fetch_steam_name(674940) is None  # not asked again so soon (also after a restart)
    assert len(store["urls"]) == 1

    now[0] += 120
    assert a.fetch_steam_name(674940) == "Stick Fight: The Game"  # a day later: asked again
    assert len(store["urls"]) == 2 and a.steam_name(674940) == "Stick Fight: The Game"


def test_steam_name_never_goes_online(store):
    store["answer"] = AssertionError("steam_name must not use the network")
    assert art.Art().steam_name(674940) is None and store["urls"] == []


@pytest.mark.parametrize("cache, kept", [
    ([1, 2], {}),                                        # not a dict at all
    ("names", {}),
    ({"1": "Real Name", "2": {"miss": 5}, "3": 42, "4": {"miss": "x"}, "5": {"miss": True}, "6": None, "7": ["a"],
      "8": ""},
     {"1": "Real Name", "2": {"miss": 5}}),
])
def test_damaged_name_cache_is_cleaned(store, cache, kept):
    os.makedirs(art.ART_DIR, exist_ok=True)
    with open(os.path.join(art.ART_DIR, "steamnames.json"), "w", encoding="utf-8") as f:
        json.dump(cache, f)
    a = art.Art()
    assert a._load_names() == kept
    for appid in range(1, 9):
        assert a.steam_name(appid) in ("Real Name", None)  # never raises


def test_fetch_name_with_damaged_miss_asks_again(store):
    os.makedirs(art.ART_DIR, exist_ok=True)
    with open(os.path.join(art.ART_DIR, "steamnames.json"), "w", encoding="utf-8") as f:
        json.dump({"674940": {"miss": "soon"}}, f)
    store["answer"] = found("Stick Fight: The Game")
    assert art.Art().fetch_steam_name(674940) == "Stick Fight: The Game"
