"""Release hygiene: one version number everywhere, docs that match it."""

import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8-sig") as f:
        return f.read()


def version_in(text, pattern):
    m = re.search(pattern, text, re.M)
    assert m, pattern
    return m.group(1)


VERSION = version_in(read("launcher.py"), r'^VERSION = "([\d.]+)"')


def test_version_format():
    assert re.fullmatch(r"\d+\.\d+\.\d+", VERSION)


def test_versions_match():
    assert version_in(read("install.py"), r'^VERSION = "([\d.]+)"') == VERSION
    assert version_in(read("packaging", "build.py"), r'^VERSION = "([\d.]+)"') == VERSION
    assert version_in(read("packaging", "GameHub.iss"), r'^#define AppVersion "([\d.]+)"') == VERSION
    assert version_in(read("pyproject.toml"), r'^version = "([\d.]+)"') == VERSION


def test_docs_name_the_current_setup_file():
    setup = f"GameHub-Setup-v{VERSION}.exe"
    for doc in (("packaging", "README.md"), ("packaging", "How to install.txt")):
        text = read(*doc)
        assert setup in text, f"{doc[-1]} should mention {setup}"
        old = set(re.findall(r"GameHub-Setup-v[\d.]+\.exe", text)) - {setup}
        assert not old, f"{doc[-1]} still mentions {old}"


def test_changelog_has_current_version():
    assert f"## [{VERSION}]" in read("CHANGELOG.md")


def test_license_present():
    assert "MIT License" in read("LICENSE")


def test_issue_link_points_at_this_repo():
    from launcher import ISSUES_URL
    assert re.fullmatch(r"https://github\.com/[\w.-]+/[\w.-]+/issues/new", ISSUES_URL)
