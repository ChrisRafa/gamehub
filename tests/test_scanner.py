import json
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


# ---------------------------------------------------------------- Epic (new per-user launcher)
def test_epic_registry_entries(tmp_path):
    game = make_files(tmp_path / "Fortnite", {"Win64/FortniteBootstrapper.exe": 5_000_000})
    entries = [
        {"displayname": "Fortnite", "installlocation": str(game),
         "displayicon": str(game / "Win64" / "FortniteBootstrapper.exe") + ",0",
         "epicappid": "fn:4fe75bbc5a674f4f9b356b5c90567da5:Fortnite"},
        {"displayname": "Some Program", "installlocation": str(game)},               # not Epic
        {"displayname": "Gone", "installlocation": str(tmp_path / "missing"),       # uninstalled
         "epicappid": "ns:cid:Gone"},
        {"displayname": "Broken", "installlocation": str(game), "epicappid": "bad"},  # malformed id
    ]
    games = scanner.scan_epic_registry(entries)
    assert len(games) == 1
    g = games[0]
    assert g["id"] == "epic:Fortnite" and g["source"] == "Epic" and g["name"] == "Fortnite"
    assert g["exe"].endswith("FortniteBootstrapper.exe")
    assert g["launch_uri"] == ("com.epicgames.launcher://apps/fn%3A4fe75bbc5a674f4f9b356b5c90567da5"
                               "%3AFortnite?action=launch&silent=true")


def test_epic_registry_missing_icon_falls_back_to_folder_exe(tmp_path):
    game = make_files(tmp_path / "Clone Drone", {"Clone Drone.exe": 5_000_000})
    entries = [{"displayname": "Clone Drone", "installlocation": str(game),
                "displayicon": str(game / "deleted.exe"), "epicappid": "a:b:c83b"}]
    assert scanner.scan_epic_registry(entries)[0]["exe"].endswith("Clone Drone.exe")


def test_epic_manifest_and_registry_not_duplicated(tmp_path, monkeypatch):
    game = make_files(tmp_path / "Game", {"Game.exe": 5_000_000})
    man = tmp_path / "pd" / "Epic" / "EpicGamesLauncher" / "Data" / "Manifests"
    man.mkdir(parents=True)
    (man / "x.item").write_text(json.dumps({
        "AppName": "Game", "DisplayName": "Game", "InstallLocation": str(game), "LaunchExecutable": "Game.exe",
        "CatalogNamespace": "ns", "CatalogItemId": "cid", "AppCategories": ["public", "games"]}))
    monkeypatch.setenv("ProgramData", str(tmp_path / "pd"))
    reg = scanner.scan_epic_registry([{"installlocation": str(game), "epicappid": "ns:cid:Game"},
                                      {"installlocation": str(game), "epicappid": "ns:cid2:Other"}])
    monkeypatch.setattr(scanner, "scan_epic_registry", lambda: reg)
    assert sorted(g["id"] for g in scanner.scan_epic()) == ["epic:Game", "epic:Other"]


def test_epic_skipped_manifest_apps_not_readded_from_registry(tmp_path, monkeypatch):
    """DLC and non-games (engine, tools) stay out even if the registry lists them. A half-installed manifest
    doesn't block the registry: the game may be fully installed by the new launcher."""
    game = make_files(tmp_path / "Game", {"Game.exe": 5_000_000})
    man = tmp_path / "pd" / "Epic" / "EpicGamesLauncher" / "Data" / "Manifests"
    man.mkdir(parents=True)
    base = {"InstallLocation": str(game), "LaunchExecutable": "Game.exe", "CatalogNamespace": "ns",
            "CatalogItemId": "cid", "AppCategories": ["public", "games"]}
    manifests = {
        "Half": {"bIsIncompleteInstall": True},
        "Dlc": {"MainGameAppName": "Game"},
        "Engine": {"AppCategories": ["engines"]},
        "Game": {},
    }
    for app, extra in manifests.items():
        (man / f"{app}.item").write_text(json.dumps({**base, "AppName": app, "DisplayName": app, **extra}))
    monkeypatch.setenv("ProgramData", str(tmp_path / "pd"))
    reg = scanner.scan_epic_registry([{"installlocation": str(game), "epicappid": f"ns:cid:{app}"}
                                      for app in [*manifests, "RegOnly"]])
    assert len(reg) == 5
    monkeypatch.setattr(scanner, "scan_epic_registry", lambda: reg)
    assert sorted(g["id"] for g in scanner.scan_epic()) == ["epic:Game", "epic:Half", "epic:RegOnly"]


def test_epic_registry_app_name_may_contain_colons(tmp_path):
    game = make_files(tmp_path / "G", {"G.exe": 5_000_000})
    games = scanner.scan_epic_registry([{"installlocation": str(game), "epicappid": "ns:cid:App:Part"}])
    assert [g["id"] for g in games] == ["epic:App:Part"]


# ---------------------------------------------------------------- Steam games named "appid_123"
def test_steam_placeholder_name(tmp_path, monkeypatch):
    lib = tmp_path / "lib"
    make_files(lib / "steamapps" / "common" / "StickFightTheGame", {"StickFight.exe": 5_000_000})
    (lib / "steamapps" / "appmanifest_674940.acf").write_text(
        '"AppState"\n{\n"appid" "674940"\n"name" "appid_674940"\n"StateFlags" "4"\n"installdir" "StickFightTheGame"\n}')
    monkeypatch.setattr(scanner, "steam_path", lambda: str(lib))
    games, _ = scanner.scan_steam()
    assert games[0]["name"] == "Stick Fight The Game" and games[0]["name_guess"] is True


@pytest.mark.parametrize("folder, name", [("StickFightTheGame", "Stick Fight The Game"), ("Portal 2", "Portal 2"),
                                          ("DBXenoverse2", "DB Xenoverse 2"), ("HalfLife2", "Half Life 2"),
                                          ("SniperEliteV2", "Sniper Elite V2"), ("NBA2K24", "NBA2K24"),
                                          ("GTAV", "GTAV"), ("iRacing", "iRacing"), ("Dark_Souls_III", "Dark Souls III"),
                                          ("Game  [v1.2]", "Game [v1.2]"), ("__", "__"),
                                          ("theHunterCallOfTheWild", "the Hunter Call Of The Wild"),
                                          ("Left4Dead2", "Left 4 Dead 2"), ("F1Manager2024", "F1 Manager 2024"),
                                          ("XCOM2", "XCOM2"), ("DOOMEternal", "DOOM Eternal")])
def test_name_from_dir(folder, name):
    assert scanner.name_from_dir(folder) == name
