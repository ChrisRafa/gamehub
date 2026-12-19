"""In-app updates (updater.py) and the "What's new" window. The network is faked: nothing goes online."""

import hashlib
import io
import json
import os

import pytest

import launcher
import updater
from conftest import ROOT

SETUP = b"MZ fake setup " * 1000
GOOD_URL = updater.DOWNLOAD_PREFIX + "v9.0.0/GameHub-Setup-v9.0.0.exe"


def release(version="9.0.0", url=GOOD_URL, digest=True, **extra):
    asset = {"name": f"GameHub-Setup-v{version}.exe", "browser_download_url": url, "size": len(SETUP)}
    if digest:
        asset["digest"] = "sha256:" + hashlib.sha256(SETUP).hexdigest()
    return {"tag_name": f"v{version}", "name": f"GameHub {version}", "html_url": "https://github.com/x/releases/v9",
            "body": "## What's new\n\n### Fixed\n- A bug\n\n**Full changes:** link\n\n### Install\n1. Download",
            "assets": [asset, {"name": "How-to-install.txt", "browser_download_url": url, "size": 1}], **extra}


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


@pytest.fixture
def net(monkeypatch, tmp_path):
    """Fake GitHub: the API returns `net.release`, downloads return `net.payload`."""
    state = {"release": release(), "payload": SETUP, "urls": []}

    def urlopen(req, timeout=None):
        url = req.full_url if hasattr(req, "full_url") else req
        state["urls"].append(url)
        if url == updater.LATEST_API:
            return FakeResponse(json.dumps(state["release"]).encode())
        return FakeResponse(state["payload"])

    monkeypatch.setattr(updater.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(updater, "DOWNLOAD_DIR", str(tmp_path / "GameHub-update"))
    return state


# ---------------------------------------------------------------- versions + notes
@pytest.mark.parametrize("a, b, newer", [
    ("1.2.0", "1.1.2", True), ("1.10.0", "1.9.9", True), ("v2.0.0", "1.99.99", True),
    ("1.1.2", "1.1.2", False), ("1.1.1", "1.1.2", False), ("garbage", "1.0.0", False), ("1.2", "1.0.0", False),
])
def test_is_newer(a, b, newer):
    assert updater.is_newer(a, b) is newer


def test_app_notes_drop_install_steps():
    assert updater.app_notes(release()["body"]) == "### Fixed\n- A bug"


# ---------------------------------------------------------------- check
def test_check_finds_newer_release(net):
    r = updater.check("1.1.2")
    assert r["available"] and r["verified"] and r["version"] == "9.0.0" and r["current"] == "1.1.2"
    assert r["asset"]["url"] == GOOD_URL and r["asset"]["sha256"] and r["size"] == len(SETUP)
    assert net["urls"] == [updater.LATEST_API]


def test_check_up_to_date(net):
    net["release"] = release(version="1.1.2")
    assert updater.check("1.1.2")["available"] is False


@pytest.mark.parametrize("bad", [
    {"url": "https://evil.example.com/GameHub-Setup-v9.0.0.exe"},        # not from the GameHub repo
    {"url": "https://github.com/someone-else/gamehub/releases/download/v9/GameHub-Setup-v9.0.0.exe"},
    {"prerelease": True},
    {"draft": True},
])
def test_check_ignores_untrusted_or_unfinished_releases(net, bad):
    net["release"] = release(**bad)
    assert updater.check("1.1.2")["available"] is False


# ---------------------------------------------------------------- download
def test_download_verifies_and_keeps_only_the_setup(net):
    asset = updater.check("1.0.0")["asset"]
    seen = []
    path = updater.fetch(asset, seen.append)
    assert open(path, "rb").read() == SETUP
    assert os.listdir(updater.DOWNLOAD_DIR) == ["GameHub-Setup-v9.0.0.exe"]  # no .part file left
    assert seen[-1] == len(SETUP)


@pytest.mark.parametrize("payload, msg", [(b"MZ tampered" * 1000, "damaged"), (SETUP[:-10], "incomplete")])
def test_download_rejects_bad_files(net, payload, msg):
    asset = updater.check("1.0.0")["asset"]
    if msg == "damaged":
        asset["size"] = len(payload)
    net["payload"] = payload
    with pytest.raises(ValueError, match=msg):
        updater.fetch(asset)
    assert os.listdir(updater.DOWNLOAD_DIR) == []  # nothing half-downloaded stays behind


def test_download_refuses_other_urls(net):
    with pytest.raises(ValueError):
        updater.fetch({"name": "GameHub-Setup-v9.0.0.exe", "url": "https://evil.example.com/x.exe"})


def test_download_in_background(net):
    d = updater.Download()
    d.start(updater.check("1.0.0")["asset"])
    for _ in range(200):
        if d.status()["status"] != "downloading":
            break
        __import__("time").sleep(0.01)
    st = d.status()
    assert st["status"] == "ready" and st["done"] == len(SETUP) and os.path.isfile(st["path"])


def test_install_runs_setup_silently_and_cleanup_removes_it(net, monkeypatch):
    runs, envs = [], []
    monkeypatch.setattr(updater.subprocess, "Popen", lambda args, **kw: (runs.append(args), envs.append(kw["env"])))
    monkeypatch.setenv("_PYI_APPLICATION_HOME_DIR", "x")
    monkeypatch.setenv("_MEIPASS2", "x")
    monkeypatch.setenv("GAMEHUB_TEST_KEEP", "1")
    path = updater.fetch(updater.check("1.0.0")["asset"])
    updater.install(path)
    assert runs == [[path, "/SILENT", "/SP-", "/SUPPRESSMSGBOXES", "/NORESTART", "/NOCANCEL", "/UPDATE=1"]]
    # the restarted GameHub must not inherit this copy's PyInstaller settings
    env = envs[0]
    assert not any(k.upper().startswith(("_PYI_", "_MEIPASS")) for k in env)
    assert env["PYINSTALLER_RESET_ENVIRONMENT"] == "1" and env["GAMEHUB_TEST_KEEP"] == "1"
    with pytest.raises(ValueError):  # only setups GameHub downloaded itself are run
        updater.install(os.path.join(ROOT, "launcher.py"))
    assert updater.cleanup() and not os.path.exists(updater.DOWNLOAD_DIR)


# ---------------------------------------------------------------- What's new
CHANGES = """# Changelog

## [Unreleased]

## [1.3.0] - 2027-01-02
### Added
- Three

## [1.2.0] - 2027-01-01
### Added
- Two

## [1.1.0] - 2026-12-15
- One

[Unreleased]: https://example.com
[1.3.0]: https://example.com
"""


def test_changelog_sections():
    secs = updater.changelog_sections(CHANGES)
    assert [s[0] for s in secs] == ["1.3.0", "1.2.0", "1.1.0"]
    assert secs[0] == ("1.3.0", "2027-01-02", "### Added\n- Three")
    assert secs[2][2] == "- One"  # the link list at the bottom isn't part of a section


def test_notes_since():
    assert [s["version"] for s in updater.notes_since(CHANGES, "1.1.0", "1.3.0")] == ["1.3.0", "1.2.0"]
    assert [s["version"] for s in updater.notes_since(CHANGES, None, "1.2.0")] == ["1.2.0"]


def test_bundled_changelog_has_this_version():
    with open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8") as f:
        notes = updater.notes_since(f.read(), "0.0.1", launcher.VERSION)
    assert notes and notes[0]["version"] == launcher.VERSION and notes[0]["notes"]


# ---------------------------------------------------------------- malformed answers + unverified setups
@pytest.mark.parametrize("answer", [[1, 2], "release", None, 42])
def test_check_rejects_malformed_release_json(net, answer):
    net["release"] = answer
    with pytest.raises(ValueError):
        updater.check("1.0.0")


def test_check_survives_odd_fields(net):
    net["release"] = {"tag_name": "v9.0.0", "assets": "not a list", "body": ["x"], "html_url": "https://evil.example"}
    r = updater.check("1.0.0")
    assert r["available"] is False and r["verified"] is False and r["asset"] is None
    assert r["notes"] == "" and r["page"] == updater.RELEASES_PAGE


def test_check_without_digest_is_not_verified(net):
    net["release"] = release(digest=False)
    r = updater.check("1.0.0")
    assert r["available"] is True and r["verified"] is False and r["asset"]["sha256"] == ""


@pytest.mark.parametrize("digest, sha", [
    ("sha256:" + "AB" * 32, "ab" * 32),          # upper case is accepted and normalised
    ("sha256:" + "ab" * 31, ""),                 # too short
    ("md5:" + "ab" * 32, ""),                    # another algorithm
    (None, ""),
])
def test_pick_asset_reads_sha256_from_digest(digest, sha):
    rel = release()
    rel["assets"][0]["digest"] = digest
    assert updater._pick_asset(rel)["sha256"] == sha


@pytest.mark.parametrize("size", [0, None, -5, "123", True])
def test_pick_asset_ignores_bad_sizes(size):
    rel = release()
    rel["assets"][0]["size"] = size
    a = updater._pick_asset(rel)
    assert a["size"] == 0
    with pytest.raises(ValueError, match="can't be checked"):
        updater.fetch(a)


@pytest.mark.parametrize("missing", ["size", "sha256"])
def test_fetch_refuses_unverified_asset(net, missing):
    asset = updater.check("1.0.0")["asset"]
    asset[missing] = 0 if missing == "size" else ""
    with pytest.raises(ValueError, match="can't be checked"):
        updater.fetch(asset)
    assert net["urls"] == [updater.LATEST_API]  # the setup was never even requested
    assert not os.path.exists(updater.DOWNLOAD_DIR)


# ---------------------------------------------------------------- Download: cancel + install once
def wait_ready(d):
    for _ in range(500):
        if d.status()["status"] != "downloading":
            break
        __import__("time").sleep(0.01)
    return d.status()


def test_cancel_after_ready_deletes_the_setup(net):
    d = updater.Download()
    d.start(updater.check("1.0.0")["asset"])
    path = wait_ready(d)["path"]
    assert os.path.isfile(path) and d.busy()
    st = d.stop()
    assert st["status"] == "cancelled" and st["path"] == "" and not os.path.exists(path)
    assert not d.busy()
    with pytest.raises(ValueError, match="hasn't finished"):
        d.take_for_install()


def test_take_for_install_only_once(net):
    d = updater.Download()
    with pytest.raises(ValueError, match="hasn't finished"):
        d.take_for_install()  # nothing downloaded yet
    d.start(updater.check("1.0.0")["asset"])
    path = wait_ready(d)["path"]
    assert d.take_for_install() == path and d.status()["status"] == "installing"
    with pytest.raises(ValueError, match="already being installed"):
        d.take_for_install()
    d.start(updater.check("1.0.0")["asset"])  # a new download can't replace the setup being installed
    assert d.status()["status"] == "installing"


def test_unverified_download_ends_in_error(net):
    asset = dict(updater.check("1.0.0")["asset"], sha256="")
    d = updater.Download()
    d.start(asset)
    st = wait_ready(d)
    assert st["status"] == "error" and "can't be checked" in st["error"]


# ---------------------------------------------------------------- notes_since fallbacks
@pytest.mark.parametrize("seen", ["1.3.0", "2.0.0", "garbage", ""])
def test_notes_since_falls_back_to_current_version(seen):
    """Opened again, after a downgrade, or the version before is unknown: this version's notes."""
    assert [s["version"] for s in updater.notes_since(CHANGES, seen, "1.2.0")] == ["1.2.0"]


def test_notes_since_limit_and_unknown_current():
    assert len(updater.notes_since(CHANGES, "0.0.1", "1.3.0", limit=2)) == 2
    assert updater.notes_since(CHANGES, None, "5.0.0") == []  # no section for this version


# ---------------------------------------------------------------- Download: start again, cleanup
def test_start_again_keeps_a_ready_setup(net):
    """Install refused ("Close your game first"), then Update now again: no second download."""
    d = updater.Download()
    asset = updater.check("1.0.0")["asset"]
    d.start(asset)
    path = wait_ready(d)["path"]
    n = len(net["urls"])
    st = d.start(asset)
    assert st["status"] == "ready" and st["path"] == path and len(net["urls"]) == n
    os.remove(path)  # the file is gone: download it again
    d.start(asset)
    assert wait_ready(d)["status"] == "ready" and len(net["urls"]) == n + 1


def test_start_while_still_cancelling_is_refused(net):
    d = updater.Download()
    d.state["status"] = "downloading"  # the old download thread hasn't noticed the cancel yet
    d.cancel.set()
    with pytest.raises(ValueError, match="Still cancelling"):
        d.start(updater.check("1.0.0")["asset"])


def test_cleanup_if_idle(net):
    d = updater.Download()
    d.start(updater.check("1.0.0")["asset"])
    path = wait_ready(d)["path"]
    d.cleanup_if_idle()  # ready to install: kept
    assert os.path.isfile(path)
    d.stop()
    os.makedirs(updater.DOWNLOAD_DIR, exist_ok=True)
    d.cleanup_if_idle()
    assert not os.path.exists(updater.DOWNLOAD_DIR)
