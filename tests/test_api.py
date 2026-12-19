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


# ---------------------------------------------------------------- What's new + updates
def test_whats_new_after_an_update(api):
    launcher.B.lib.settings["seen_version"] = "1.0.0"  # this PC ran an older GameHub before
    assert api("GET", "/api/state")[1]["whats_new"] is True
    status, r = api("POST", "/api/whats-new", {"action": "get"})
    assert status == 200 and r["version"] == launcher.VERSION
    assert r["sections"] and r["sections"][0]["version"] == launcher.VERSION
    assert api("POST", "/api/whats-new", {"action": "seen"})[0] == 200
    assert api("GET", "/api/state")[1]["whats_new"] is False


def test_whats_new_not_shown_on_first_start(clean_data):
    b = launcher.Backend()  # empty library = a fresh install: nothing "new" to tell
    assert b.lib.settings["seen_version"] == launcher.VERSION and not b.whats_new_pending


def test_update_from_source_copy_points_to_github(api):
    st = api("GET", "/api/state")[1]
    assert st["update"] is None and st["can_self_update"] is False and st["settings"]["update_check"] is True
    status, r = api("POST", "/api/app-update", {"action": "download"})
    assert status == 400 and "source code" in r["error"]
    assert api("POST", "/api/app-update", {"action": "page"})[0] == 200
    assert call_opened_release_page(api)


def call_opened_release_page(api):
    return api.opened and api.opened[-1].startswith("https://github.com/ChrisRafa/gamehub/releases")


def test_update_waits_for_running_game(api, monkeypatch):
    monkeypatch.setattr(launcher, "FROZEN", True)
    launcher.B.lib.running = 1
    status, r = api("POST", "/api/app-update", {"action": "download"})
    assert status == 400 and "Close your game" in r["error"]


def test_update_download_while_cancelling_is_a_clear_error(api, monkeypatch):
    monkeypatch.setattr(launcher, "FROZEN", True)
    monkeypatch.setattr(launcher.B, "update_info", {"verified": True, "asset": {"url": "u"}})
    monkeypatch.setattr(launcher.B, "download", launcher.updater.Download())
    launcher.B.download.state["status"] = "downloading"
    launcher.B.download.cancel.set()
    status, r = api("POST", "/api/app-update", {"action": "download"})
    assert status == 400 and "Still cancelling" in r["error"]


def test_update_check_hides_download_details(api, monkeypatch):
    fake = {"available": True, "version": "9.0.0", "current": launcher.VERSION, "notes": "- x", "page": "p",
            "size": 1, "title": "t", "asset": {"url": "u"}}
    monkeypatch.setattr(launcher.updater, "check", lambda current: dict(fake))
    status, r = api("POST", "/api/app-update", {"action": "check"})
    assert status == 200 and r["available"] and "asset" not in r
    st = api("GET", "/api/state")[1]
    assert st["update"]["version"] == "9.0.0" and "asset" not in st["update"]


def test_update_check_setting(api):
    assert api("POST", "/api/settings", {"update_check": False})[0] == 200
    assert api("GET", "/api/state")[1]["settings"]["update_check"] is False


def test_update_check_setting_is_stored_as_bool(api):
    launcher.B.update_wake.clear()
    api("POST", "/api/settings", {"update_check": "yes"})  # only a real true turns it on
    assert launcher.B.lib.settings["update_check"] is False and not launcher.B.update_wake.is_set()
    api("POST", "/api/settings", {"update_check": True})
    assert launcher.B.lib.settings["update_check"] is True
    assert launcher.B.update_wake.is_set()  # checks right away instead of in up to 6 hours


def library_with_seen_version(tmp_path, seen):
    lib = library.Library()
    lib.games["steam:620"] = {"id": "steam:620", "name": "Portal 2", "source": "Steam", "install_dir": str(tmp_path)}
    lib.settings.update(covers_online=False, seen_version=seen)
    lib.save()


def test_seen_version_reset_after_downgrade(clean_data, tmp_path):
    library_with_seen_version(tmp_path, "99.0.0")  # a newer GameHub ran here before
    b = launcher.Backend()
    assert b.lib.settings["seen_version"] == launcher.VERSION and not b.whats_new_pending
    assert library.Library().settings["seen_version"] == launcher.VERSION  # saved


def test_seen_version_older_keeps_whats_new(clean_data, tmp_path):
    library_with_seen_version(tmp_path, "1.0.0")
    b = launcher.Backend()
    assert b.lib.settings["seen_version"] == "1.0.0" and b.whats_new_pending


def frozen_with_update(monkeypatch, verified=True):
    monkeypatch.setattr(launcher, "FROZEN", True)
    launcher.B.update_info = {"available": True, "version": "9.0.0", "verified": verified,
                              "asset": {"name": "GameHub-Setup-v9.0.0.exe", "url": "u"}}


def test_update_download_refuses_unverified_release(api, monkeypatch):
    frozen_with_update(monkeypatch, verified=False)
    started = []
    monkeypatch.setattr(launcher.B.download, "start", started.append)
    status, r = api("POST", "/api/app-update", {"action": "download"})
    assert status == 400 and "GitHub page" in r["error"] and started == []


def test_update_install_only_once(api, monkeypatch):
    frozen_with_update(monkeypatch)
    runs = []
    monkeypatch.setattr(launcher.updater, "install", runs.append)
    status, r = api("POST", "/api/app-update", {"action": "install"})
    assert status == 400 and "finished downloading" in r["error"]  # nothing downloaded yet
    launcher.B.download._set(status="ready", path="setup.exe")
    assert api("POST", "/api/app-update", {"action": "install"})[0] == 200
    status, r = api("POST", "/api/app-update", {"action": "install"})  # double click
    assert status == 400 and "already being installed" in r["error"]
    assert runs == ["setup.exe"]


def test_update_install_failure_can_be_retried(api, monkeypatch):
    frozen_with_update(monkeypatch)

    def broken(path):
        raise OSError("setup is locked")
    monkeypatch.setattr(launcher.updater, "install", broken)
    launcher.B.download._set(status="ready", path="setup.exe")
    status, r = api("POST", "/api/app-update", {"action": "install"})
    assert status == 400 and "locked" in r["error"]
    assert launcher.B.download.status()["status"] == "ready"


# ---------------------------------------------------------------- malformed requests
def raw_post(path, raw):
    headers = {"Content-Type": "application/json", "X-Token": launcher.B.token}
    status, _ctype, data, _cache = launcher.Router("POST", path, headers, raw).handle()
    return status, data


@pytest.mark.parametrize("raw", [b"[1, 2]", b'"steam:620"', b"42", b"null", b"true", b"{not json"])
def test_post_body_must_be_a_json_object(api, raw):
    for path in ("/api/update", "/api/settings", "/api/restore", "/api/app-update"):
        status, data = raw_post(path, raw)
        assert status == 400, (path, raw)
        assert "error" in json.loads(data)


@pytest.mark.parametrize("body", [
    {"id": 620, "favorite": True}, {"id": ["steam:620"], "favorite": True}, {"id": None, "favorite": True},
    {"action": 1}, {"action": {"x": 1}},
    {"ids": "steam:620"}, {"ids": [620]}, {"ids": ["steam:620", None]}, {"ids": {"a": 1}},
])
def test_post_fields_must_have_the_right_type(api, body):
    for path in ("/api/update", "/api/remove", "/api/restore", "/api/report", "/api/app-update"):
        assert api("POST", path, body)[0] == 400, (path, body)
    assert launcher.B.lib.games["steam:620"].get("favorite") is not True


def test_restore_ids_null_means_everything(api):
    api("POST", "/api/remove", {"id": "steam:620"})
    status, r = api("POST", "/api/restore", {"ids": None})
    assert status == 200 and [g["id"] for g in r["games"]] == ["steam:620"]


@pytest.mark.parametrize("body", [
    {"id": "steam:620", "name": 5}, {"id": "steam:620", "name": ["Portal"]},
])
def test_update_name_must_be_text(api, body):
    assert api("POST", "/api/update", body)[0] == 400
    assert launcher.B.lib.games["steam:620"].get("custom_name") is None


@pytest.mark.parametrize("path, body", [
    ("/api/add", {"path": 1}), ("/api/add", {"path": "x", "name": {"a": 1}}),
    ("/api/pick", {"kind": ["folder"]}), ("/api/sgdb/images", {"kind": 3}),
    ("/api/sgdb/games", {"query": 42}), ("/api/report", {"kind": ["Bug"]}),
    ("/api/cracked-folder", {"action": "open", "path": True}),
])
def test_text_fields_must_be_strings(api, path, body):
    status, data = api("POST", path, body)
    assert status == 400 and "Bad request" in data["error"]


def test_null_text_fields_and_other_types_still_work(api):
    _, g = api("POST", "/api/update", {"id": "steam:620", "name": None, "favorite": True})
    assert g["favorite"] is True
    assert api("POST", "/api/settings", {"deep_scan": True, "extra_folders": []})[0] == 200


def test_turning_update_check_off_hides_the_update(api):
    launcher.B.update_info = {"available": True, "version": "9.0.0", "asset": {}}
    assert api("GET", "/api/state")[1]["update"]["version"] == "9.0.0"
    api("POST", "/api/settings", {"update_check": False})
    assert launcher.B.update_info is None and api("GET", "/api/state")[1]["update"] is None


# ---------------------------------------------------------------- installed copy / autostart / icon
def test_project_folder_is_not_an_installed_copy(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher, "FROZEN", False)
    monkeypatch.setattr(launcher, "HERE", str(tmp_path))
    (tmp_path / "uninstall.py").write_text("")
    assert launcher.installed_dir() == str(tmp_path)  # what install.py leaves behind
    (tmp_path / "pyproject.toml").write_text("")
    assert launcher.installed_dir() is None  # the project itself
    assert os.path.isfile(os.path.join(os.path.dirname(launcher.__file__), "pyproject.toml"))
    assert "pyproject.toml" not in __import__("install").APP_FILES


@pytest.mark.parametrize("cmd, target", [
    (r'"C:\Apps\GameHub\GameHub.exe" --startup', r"C:\Apps\GameHub\GameHub.exe"),
    (r'"C:\Py\pythonw.exe" "C:\Apps\Game Hub\launcher.py" --startup', r"C:\Apps\Game Hub\launcher.py"),
    (r"C:\Apps\GameHub.exe --startup", r"C:\Apps\GameHub.exe"),
    ("", ""),
])
def test_autostart_target(cmd, target):
    assert launcher.autostart_target(cmd) == target


@pytest.fixture
def run_key(tmp_path, monkeypatch):
    """A fake Run key for an installed copy in tmp_path/mine; returns what got rewritten."""
    mine = tmp_path / "mine"
    mine.mkdir()
    writes, state = [], {"cmd": ""}
    monkeypatch.setattr(launcher, "installed_dir", lambda: str(mine))
    monkeypatch.setattr(launcher, "autostart_value", lambda: state["cmd"])
    monkeypatch.setattr(launcher, "set_autostart", lambda on: writes.append(on))
    return tmp_path, state, writes


def test_autostart_repointed_when_missing_or_ours(run_key):
    tmp_path, state, writes = run_key
    state["cmd"] = f'"{tmp_path / "moved-away" / "GameHub.exe"}" --startup'  # target gone
    launcher.repoint_autostart()
    (tmp_path / "mine" / "GameHub.exe").write_text("")
    state["cmd"] = f'"{tmp_path / "MINE" / "GameHub.exe"}" --startup'  # already this copy
    launcher.repoint_autostart()
    assert writes == [True, True]


def test_autostart_of_another_copy_is_left_alone(run_key, monkeypatch):
    tmp_path, state, writes = run_key
    other = tmp_path / "other"
    other.mkdir()
    (other / "GameHub.exe").write_text("")
    state["cmd"] = f'"{other / "GameHub.exe"}" --startup'
    launcher.repoint_autostart()
    state["cmd"] = ""  # off: stays off
    launcher.repoint_autostart()
    monkeypatch.setattr(launcher, "installed_dir", lambda: None)  # running from the project
    state["cmd"] = f'"{tmp_path / "gone.exe"}" --startup'
    launcher.repoint_autostart()
    assert writes == []


def test_background_icon_reapply_leaves_the_favicon_alone(tmp_path, monkeypatch):
    fav = tmp_path / "favicon.png"
    fav.write_bytes(b"old")
    monkeypatch.setattr(launcher, "FAVICON", str(fav))
    monkeypatch.setattr(launcher, "installed_dir", lambda: None)  # no shortcuts / registry in tests
    monkeypatch.setattr(launcher.appicon, "write_png", lambda path, size, style: open(path, "wb").write(b"new"))
    launcher.apply_app_icon("classic", window=False)
    assert fav.read_bytes() == b"old"
    launcher.apply_app_icon("classic")
    assert fav.read_bytes() == b"new" and not os.path.exists(str(fav) + ".tmp")
