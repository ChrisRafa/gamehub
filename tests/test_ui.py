"""Static checks on ui/index.html: catches typos that would make a button silently do nothing."""

import os
import re

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(ROOT, "ui", "index.html"), encoding="utf-8") as _f:
    HTML = _f.read()
SCRIPT = "\n".join(re.findall(r"<script>(.*?)</script>", HTML, re.S))


def object_keys(start_marker, end_marker):
    """Keys of the JS object literal between two markers."""
    i = SCRIPT.index(start_marker)
    body = SCRIPT[i:SCRIPT.index(end_marker, i)]
    return set(re.findall(r"(?:^|[,{]\s*|\n\s*)'?([a-zA-Z][\w-]*)'?\s*:", body))


def test_script_present():
    assert len(SCRIPT) > 10_000


def test_every_data_action_has_a_handler():
    used = set(re.findall(r'data-action="([\w-]+)"', HTML))
    handlers = object_keys("else if (d.action) ({", "})[d.action]")
    missing = used - handlers
    assert not missing, f"buttons with no handler: {sorted(missing)}"


def test_every_context_menu_item_has_a_handler():
    used = set(re.findall(r'data-m="([\w-]+)"', HTML))
    handlers = object_keys("({play: () => play(g.id)", "})[d.m]")
    assert used and not (used - handlers), f"menu items with no handler: {sorted(used - handlers)}"


def test_every_icon_used_is_defined():
    defined = object_keys("const I = {", "\n};")
    used = set(re.findall(r"\bI\.([a-zA-Z]+)\b", SCRIPT))
    assert not (used - defined), f"undefined icons: {sorted(used - defined)}"


def test_every_palette_command_is_runnable():
    cmds = re.findall(r"\{k: '([\w:]+)'", SCRIPT[SCRIPT.index("const COMMANDS = ["):])
    run = SCRIPT[SCRIPT.index("function palRun"):]
    run = run[:run.index("\n}")]
    for k in cmds:
        assert k.startswith("go:") or f"k === '{k}'" in run, f"palette command '{k}' does nothing"


@pytest.mark.parametrize("element_id", ["view", "nav", "settings", "reportDlg", "reportSheet", "toasts", "tbar"])
def test_required_elements_exist(element_id):
    assert f'id="{element_id}"' in HTML


def test_external_links_only_https():
    for url in re.findall(r"""(?:href|src)=["'](https?://[^"']+)""", HTML):
        assert url.startswith("https://"), url
