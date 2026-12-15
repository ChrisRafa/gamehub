import os

import pytest

import scanner
from conftest import make_files


@pytest.mark.parametrize("raw, expected", [
    ("Hollow.Knight", "Hollow Knight"),
    ("Hollow_Knight", "Hollow Knight"),
    ("Elden Ring [FitGirl Repack]", "Elden Ring"),
    ("Cyberpunk 2077 - DODI Repack", "Cyberpunk 2077"),
    ("Stardew Valley v1.6.8", "Stardew Valley"),
    ("Terraria (v1.4.4.9)", "Terraria"),
    ("Hades Build 12345 incl DLC", "Hades"),
    ("Subnautica-CODEX", "Subnautica"),
    ("Portal 2", "Portal 2"),
])
def test_clean_name(raw, expected):
    assert scanner.clean_name(raw) == expected


def test_clean_name_never_returns_empty():
    assert scanner.clean_name("[FitGirl]") == "[FitGirl]"


def test_parse_vdf_nested_and_case_insensitive_keys():
    text = '''
    "AppState"
    {
        "appid"      "620"
        "Name"       "Portal 2"
        "installdir" "Portal 2"
        "UserConfig" { "language" "english" }
        "quote"      "say \\"hi\\""
    }'''
    data = scanner.parse_vdf(text)
    app = data["appstate"]
    assert app["appid"] == "620"
    assert app["name"] == "Portal 2"
    assert app["userconfig"]["language"] == "english"
    assert app["quote"] == 'say "hi"'


def test_parse_vdf_tolerates_garbage():
    assert scanner.parse_vdf("}}} not vdf {") == {"": {}}
    assert scanner.parse_vdf("") == {}


def test_pick_exe_prefers_game_over_helpers():
    exes = [
        (r"C:\G\Hollow Knight\unins000.exe", 0, 1_000_000),
        (r"C:\G\Hollow Knight\UnityCrashHandler64.exe", 0, 1_000_000),
        (r"C:\G\Hollow Knight\hollow_knight.exe", 0, 650_000),
        (r"C:\G\Hollow Knight\launcher.exe", 0, 5_000_000),
    ]
    assert scanner.pick_exe("Hollow Knight", exes).endswith("hollow_knight.exe")


def test_pick_exe_unreal_shipping_exe():
    exes = [
        (r"C:\G\Abiotic\AbioticFactor.exe", 0, 300_000),
        (r"C:\G\Abiotic\AbioticFactor\Binaries\Win64\AbioticFactor-Win64-Shipping.exe", 2, 90_000_000),
        (r"C:\G\Abiotic\AbioticFactor\Binaries\Win64\CrashReportClient.exe", 2, 20_000_000),
    ]
    picked = scanner.pick_exe("Abiotic Factor", exes)
    assert "CrashReport" not in picked


def test_pick_exe_nothing_usable():
    assert scanner.pick_exe("X", [(r"C:\X\setup.exe", 0, 10), (r"C:\X\vc_redist.x64.exe", 0, 10)]) is None


def test_detect_game_unity_folder(tmp_path):
    root = make_files(str(tmp_path / "Hollow Knight"), {
        "hollow_knight.exe": 650_000,
        "UnityPlayer.dll": 100,
        "hollow_knight_Data/globalgamemanagers": 10,
        "unins000.exe": 10,
    })
    exe, analysis = scanner.detect_game(root)
    assert exe and exe.endswith("hollow_knight.exe")
    assert analysis.score >= scanner.THRESHOLD


def test_detect_game_rejects_normal_app(tmp_path):
    root = make_files(str(tmp_path / "Some Editor"), {
        "editor.exe": 1000, "Qt6Core.dll": 10, "readme.txt": "hello",
    })
    exe, _ = scanner.detect_game(root)
    assert exe is None


def test_detect_game_rejects_store_launcher(tmp_path):
    root = make_files(str(tmp_path / "Steam"), {"steam.exe": 1000, "steam_api64.dll": 10, "a.pak": 10})
    exe, _ = scanner.detect_game(root)
    assert exe is None


def test_is_cracked_by_folder_name(tmp_path):
    folder = make_files(str(tmp_path / "Cracked Games" / "Game"), {"game.exe": 10})
    assert scanner.is_cracked(folder)


def test_is_cracked_by_emulator_files(tmp_path):
    folder = make_files(str(tmp_path / "Games" / "Game"), {"game.exe": 10, "steam_emu.ini": "x"})
    assert scanner.is_cracked(folder)


def test_normal_game_is_not_cracked(tmp_path):
    folder = make_files(str(tmp_path / "Games" / "Game"), {"game.exe": 10, "steam_api64.dll": 10})
    assert not scanner.is_cracked(folder)


@pytest.mark.parametrize("name, cracked", [
    ("Cracked Games", True), ("cracked", True), ("My_Cracks", True), ("Crack", True), ("games-cracked-2", True),
    ("Crackdown 3", False), ("Crackhead Simulator", False), ("Firecracker", False), ("Games", False),
])
def test_cracked_folder_name_rule(name, cracked):
    """Regression: any name *containing* 'crack' (e.g. the game Crackdown) used to count as cracked."""
    assert bool(scanner.CRACKED_DIR.search(name)) is cracked


def test_game_called_crackdown_is_not_cracked(tmp_path):
    folder = make_files(str(tmp_path / "Games" / "Crackdown 3"), {"Crackdown3.exe": 10})
    assert not scanner.is_cracked(folder)


def test_cracked_folders_includes_extra_folder(tmp_path):
    folder = tmp_path / "My Cracked"
    folder.mkdir()
    found = scanner.cracked_folders([str(folder), str(tmp_path / "does-not-exist-crack")])
    assert os.path.normpath(str(folder)) in found
    assert all("does-not-exist" not in f for f in found)


def test_suggest_cracked_folder_name():
    assert os.path.basename(scanner.suggest_cracked_folder()) == scanner.CRACKED_FOLDER_NAME


def test_norm_is_case_and_slash_insensitive():
    assert scanner.norm(r"C:\Games\X") == scanner.norm("c:/games/x/")
