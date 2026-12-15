"""The UI talks to the backend only through launcher.Router, so these tests drive it like the window does."""

import json
import os
import urllib.parse

import pytest

import launcher
import library


@pytest.fixture
def api(clean_data, tmp_path, monkeypatch):
    lib = library.Library()
    lib.settings["covers_online"] = False  # no background downloads during tests
    lib.games["steam:620"] = {"id": "steam:620", "name": "Portal 2", "source": "Steam", "install_dir": str(tmp_path)}
    lib.save()
    launcher.B = launcher.Backend()
    opened = []
    monkeypatch.setattr(launcher.webbrowser, "open", lambda url: opened.append(url))

    def call(method, path, body=None, token=True, ctype="application/json"):
        headers = {"Content-Type": ctype}
        if token:
            headers["X-Token"] = launcher.B.token
        raw = json.dumps(body).encode() if body is not None else b""
        status, content_type, data, _cache = launcher.Router(method, path, headers, raw).handle()
        if content_type.startswith("application/json"):
            data = json.loads(data)
        return status, data

    call.opened = opened
    yield call
    launcher.B = None


def test_requests_need_the_token(api):
    assert api("GET", "/api/state", token=False)[0] == 403
    assert api("POST", "/api/update", {"id": "steam:620", "favorite": True}, token=False)[0] == 403


def test_post_needs_json_content_type(api):
    """Blocks simple cross-site form posts."""
    status, _ = api("POST", "/api/update", {"id": "steam:620"}, ctype="text/plain")
    assert status == 403


def test_state(api):
    status, st = api("GET", "/api/state")
    assert status == 200
    assert st["version"] == launcher.VERSION
    assert [g["name"] for g in st["games"]] == ["Portal 2"]
    assert set(st["settings"]) >= {"deep_scan", "covers_online", "close_action", "opengl", "sgdb"}


def test_state_never_contains_the_sgdb_key(api):
    launcher.B.lib.settings["sgdb_key"] = "SECRET-KEY-123"
    status, st = api("GET", "/api/state")
    assert status == 200
    assert st["settings"]["sgdb"] is True
    assert "SECRET-KEY-123" not in json.dumps(st)


def test_update_game(api):
    status, g = api("POST", "/api/update", {"id": "steam:620", "favorite": True, "name": "  Portal Two "})
    assert status == 200
    assert g["favorite"] is True and g["name"] == "Portal Two"
    # renaming back to the store name clears the custom name
    _, g = api("POST", "/api/update", {"id": "steam:620", "name": "Portal 2"})
    assert launcher.B.lib.games["steam:620"]["custom_name"] is None


def test_update_rejects_missing_files(api):
    status, err = api("POST", "/api/update", {"id": "steam:620", "exe": r"C:\nope\missing.exe"})
    assert status == 400 and "File not found" in err["error"]
    status, err = api("POST", "/api/update", {"id": "steam:620", "cover": r"C:\nope\cover.png"})
    assert status == 400


def test_unknown_game_is_404(api):
    assert api("POST", "/api/update", {"id": "nope:1", "favorite": True})[0] == 404


def test_unknown_route_is_404(api):
    assert api("GET", "/api/does-not-exist")[0] == 404
    assert api("POST", "/api/does-not-exist", {})[0] == 404


def test_remove_then_restore(api):
    assert api("POST", "/api/remove", {"id": "steam:620"})[0] == 200
    _, st = api("GET", "/api/state")
    assert st["games"] == [] and st["removed"][0]["id"] == "steam:620"
    status, r = api("POST", "/api/restore", {"ids": ["steam:620"]})
    assert status == 200 and [g["id"] for g in r["games"]] == ["steam:620"]


def test_settings_only_accepts_known_keys(api):
    status, _ = api("POST", "/api/settings", {"deep_scan": True, "close_action": "tray", "evil": 1,
                                              "close_action_bad": "x"})
    assert status == 200
    s = launcher.B.lib.settings
    assert s["deep_scan"] is True and s["close_action"] == "tray" and "evil" not in s
    api("POST", "/api/settings", {"close_action": "explode"})
    assert s["close_action"] == "tray"


def test_reenabling_opengl_clears_the_fallback_flag(api):
    launcher.B.lib.settings["opengl_failed"] = True
    api("POST", "/api/settings", {"opengl": True})
    assert "opengl_failed" not in launcher.B.lib.settings


# ---------------------------------------------------------------- "Report a problem"
def test_report_info(api):
    status, r = api("POST", "/api/report", {"action": "info"})
    assert status == 200
    assert f"GameHub: {launcher.VERSION}" in r["info"]
    assert r["url"] == launcher.ISSUES_URL
    assert "bug" in r["kinds"]


def test_report_requires_title_and_details(api):
    status, r = api("POST", "/api/report", {"action": "open", "title": " ", "details": ""})
    assert status == 400 and "title" in r["error"]
    assert api.opened == []


def test_report_opens_prefilled_github_issue(api):
    status, _ = api("POST", "/api/report", {"action": "open", "kind": "launch", "title": "Portal 2 won't start",
                                            "details": "Black screen", "steps": "1. Click Play"})
    assert status == 200 and len(api.opened) == 1
    url = urllib.parse.urlparse(api.opened[0])
    assert url.scheme == "https" and url.netloc == "github.com" and url.path.endswith("/issues/new")
    q = urllib.parse.parse_qs(url.query)
    assert q["title"] == ["[Game won't launch] Portal 2 won't start"]
    body = q["body"][0]
    assert "Black screen" in body and "1. Click Play" in body and "### PC info" in body


def test_report_without_info_or_log(api):
    api("POST", "/api/report", {"action": "open", "title": "t", "details": "d", "include_info": False,
                                "include_log": False})
    body = urllib.parse.parse_qs(urllib.parse.urlparse(api.opened[0]).query)["body"][0]
    assert "PC info" not in body and "Log" not in body


def test_report_url_stays_short_with_huge_log(api):
    with open(launcher.LOG_FILE, "a", encoding="utf-8") as f:
        for i in range(2000):
            f.write(f"line {i} " + "x" * 200 + "\n")
    api("POST", "/api/report", {"action": "open", "title": "t", "details": "d" * 4000})
    assert len(api.opened[0]) <= 7000


def test_report_hides_user_name_and_profile_path(api, monkeypatch):
    home = os.path.expanduser("~")
    user = os.environ.get("USERNAME") or os.path.basename(home)
    with open(launcher.LOG_FILE, "a", encoding="utf-8") as f:
        f.write(f"error in {home}\\Games\\x.exe for {user}\n")
    _, r = api("POST", "/api/report", {"action": "info"})
    if len(user) > 2:
        assert user.lower() not in r["log"].lower()
    assert "%USERPROFILE%" in r["log"]


def test_private_redaction_rules(monkeypatch):
    monkeypatch.setenv("USERNAME", "alice")
    monkeypatch.setattr(os.path, "expanduser", lambda p: r"C:\Users\alice" if p == "~" else p)
    out = launcher._private(r"C:\Users\Alice\AppData\x alice ok malice alice2 Alice")
    assert out == r"%USERPROFILE%\AppData\x <user> ok malice alice2 <user>"
