import json
import os
import sys
import threading
import time

import pytest

import library
from library import Library, display_name, fmt_ago, fmt_playtime


def game(gid, folder, **extra):
    return {"id": gid, "name": gid.split(":")[-1].title(), "source": "Steam", "install_dir": str(folder), **extra}


# ---------------------------------------------------------------- helpers
@pytest.mark.parametrize("sec, text", [(0, ""), (59, ""), (60, "1m"), (3599, "59m"), (3600, "1h 0m"),
                                       (5 * 3600 + 7 * 60, "5h 7m"), (None, "")])
def test_fmt_playtime(sec, text):
    assert fmt_playtime(sec) == text


def test_fmt_ago():
    now = time.time()
    assert fmt_ago(None) == "never"
    assert fmt_ago(now - 10) == "just now"
    assert fmt_ago(now - 600) == "10 min ago"
    assert fmt_ago(now - 3 * 3600) == "3 h ago"
    assert fmt_ago(now - 2 * 86400) == "2 days ago"


def test_display_name_prefers_custom_name():
    assert display_name({"name": "a", "custom_name": "b"}) == "b"
    assert display_name({"name": "a"}) == "a"
    assert display_name({}) == "Unknown"


# ---------------------------------------------------------------- storage
def test_save_and_load_roundtrip(clean_data):
    lib = Library()
    lib.games["steam:1"] = {"id": "steam:1", "name": "Ünïcode Gäme", "source": "Steam"}
    lib.settings["deep_scan"] = True
    lib.save()
    assert not os.path.exists(library.LIB_PATH + ".tmp")
    again = Library()
    assert again.games["steam:1"]["name"] == "Ünïcode Gäme"
    assert again.settings["deep_scan"] is True


def test_corrupt_library_file_starts_empty(clean_data):
    with open(library.LIB_PATH, "w", encoding="utf-8") as f:
        f.write("{not json")
    lib = Library()
    assert lib.games == {}
    assert lib.settings["extra_folders"] == []


# ---------------------------------------------------------------- scanning
def test_first_scan_marks_nothing_new_later_scans_do(clean_data, tmp_path):
    lib = Library()
    added, removed = lib.merge_scan([game("steam:1", tmp_path)])
    assert (added, removed) == (1, 0)
    assert not lib.games["steam:1"].get("new")
    added, _ = lib.merge_scan([game("steam:1", tmp_path), game("steam:2", tmp_path / "two")])
    assert added == 1
    assert lib.games["steam:2"]["new"] is True


def test_rescan_keeps_user_choices(clean_data, tmp_path):
    lib = Library()
    lib.merge_scan([game("steam:1", tmp_path)])
    g = lib.games["steam:1"]
    g.update(favorite=True, custom_name="My Name", playtime=123, exe_override="x.exe")
    lib.merge_scan([game("steam:1", tmp_path, name="Store Name")])
    g = lib.games["steam:1"]
    assert g["favorite"] and g["custom_name"] == "My Name" and g["playtime"] == 123
    assert g["exe_override"] == "x.exe"
    assert g["name"] == "Store Name"  # detected data is refreshed


def test_uninstalled_game_is_dropped_but_manual_games_stay(clean_data, tmp_path):
    lib = Library()
    gone = tmp_path / "gone"
    gone.mkdir()
    lib.merge_scan([game("steam:1", tmp_path), game("steam:2", gone)])
    manual = lib.add_manual("Mine", str(tmp_path / "mine" / "mine.exe"))
    gone.rmdir()
    added, removed = lib.merge_scan([game("steam:1", tmp_path)])
    assert removed == 1
    assert "steam:2" not in lib.games
    assert manual["id"] in lib.games


def test_same_folder_under_new_id_is_merged_not_new(clean_data, tmp_path):
    lib = Library()
    lib.merge_scan([{"id": "local:wow", "name": "WoW", "source": "Misc", "install_dir": str(tmp_path)}])
    lib.games["local:wow"].update(playtime=100, favorite=True)
    added, removed = lib.merge_scan([{"id": "bnet:wow", "name": "World of Warcraft", "source": "Battle.net",
                                      "install_dir": str(tmp_path)}])
    assert (added, removed) == (0, 1)
    merged = lib.games["bnet:wow"]
    assert merged["playtime"] == 100 and merged["favorite"] is True
    assert not merged.get("new")


def test_remove_and_restore(clean_data, tmp_path):
    lib = Library()
    lib.merge_scan([game("steam:1", tmp_path)])
    lib.remove("steam:1")
    assert "steam:1" not in lib.games
    assert [r["id"] for r in lib.removed_list()] == ["steam:1"]
    # a removed game stays away on the next scan
    lib.merge_scan([game("steam:1", tmp_path)])
    assert "steam:1" not in lib.games
    back = lib.restore(["steam:1"])
    assert [g["id"] for g in back] == ["steam:1"]
    assert "removed_at" not in lib.games["steam:1"]
    assert lib.removed_list() == []


def test_remove_unknown_game_is_harmless(clean_data):
    lib = Library()
    lib.remove("nope:1")
    assert lib.restore(["nope:1"]) == []


# ---------------------------------------------------------------- launching
def test_launch_missing_exe_raises_clear_error(clean_data, tmp_path):
    lib = Library()
    g = lib.add_manual("Ghost", str(tmp_path / "ghost.exe"))
    with pytest.raises(FileNotFoundError, match="Executable not found"):
        lib.launch(g)


def test_launch_runs_exe_and_tracks_playtime(clean_data, tmp_path):
    """Starts a real process (the Python interpreter) and checks play time is recorded when it exits."""
    lib = Library()
    g = lib.add_manual("Python", sys.executable, args='-c "import time; time.sleep(1.2)"')
    g["new"] = True
    done = threading.Event()
    lib.launch(g, on_exit=lambda _g: done.set())
    assert g["play_count"] == 1 and g["last_played"] and "new" not in g
    assert done.wait(30), "the launched process never finished"
    assert g["playtime"] >= 1.0
    assert lib.running == 0
    with open(library.LIB_PATH, encoding="utf-8") as f:
        saved = json.load(f)["games"][g["id"]]
    assert saved["playtime"] >= 1.0
