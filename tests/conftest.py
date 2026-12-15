"""Shared test setup.

Every test runs against a throwaway data folder (APPDATA points into a temp dir *before* the app
modules are imported), so the real library in %APPDATA%\\GameLauncher is never read or written.
Network access is blocked: a test that tries to go online fails instead of hitting real servers.
"""

import os
import sys
import tempfile
import urllib.request

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

_DATA = tempfile.mkdtemp(prefix="gamehub-tests-")
os.environ["APPDATA"] = _DATA

import library  # noqa: E402  (must come after APPDATA is redirected)

assert library.APP_DIR.startswith(_DATA), "tests must never use the real data folder"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def blocked(*a, **k):
        raise AssertionError("tests must not access the network")
    monkeypatch.setattr(urllib.request, "urlopen", blocked)


@pytest.fixture
def clean_data():
    """An empty data folder (no library.json) for the test."""
    for name in ("library.json", "library.json.tmp", "log.txt"):
        p = os.path.join(library.APP_DIR, name)
        if os.path.exists(p):
            os.remove(p)
    os.makedirs(library.APP_DIR, exist_ok=True)
    return library.APP_DIR


def make_files(root, files):
    """Create files under root. files: {relative path: size in bytes or text}."""
    for rel, content in files.items():
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(content.encode() if isinstance(content, str) else b"\0" * content)
    return root
