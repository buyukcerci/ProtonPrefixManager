"""Unit tests for core.enumeration."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from core.discovery import DiscoveryResult, Library, RootSource, SteamRoot
from core.enumeration import enumerate_from_discovery, enumerate_prefixes, is_runtime_component
from core.models import PrefixType
from tests.test_vdf_binary import build_shortcuts_vdf


def _make_library(
    base: Path,
    name: str = "SteamLibrary",
    app_ids: tuple[int, ...] = (),
    manifests: dict[int, str] | None = None,
) -> Library:
    library_path = base / name
    (library_path / "steamapps" / "compatdata").mkdir(parents=True)
    for app_id in app_ids:
        (library_path / "steamapps" / "compatdata" / str(app_id)).mkdir()
    for manifest_app_id, manifest_name in (manifests or {}).items():
        _make_manifest(library_path, manifest_app_id, manifest_name)
    return Library(path=library_path.resolve(), root=base.resolve())


def _make_manifest(library_path: Path, app_id: int, name: str) -> None:
    text = f'"AppState"\n{{\n    "appid" "{app_id}"\n    "name" "{name}"\n}}\n'
    (library_path / "steamapps" / f"appmanifest_{app_id}.acf").write_text(text, encoding="utf-8")


def _make_shortcut_root(base: Path, users: dict[str, list[tuple[int, str]]]) -> SteamRoot:
    for user_id, entries in users.items():
        target = base / "userdata" / user_id / "config"
        target.mkdir(parents=True)
        (target / "shortcuts.vdf").write_bytes(build_shortcuts_vdf(entries))
    return SteamRoot(path=base.resolve(), source=RootSource.CUSTOM)


def test_steam_game_classified_with_manifest_name(tmp_path: Path) -> None:
    lib = _make_library(tmp_path, app_ids=(480,), manifests={480: "Half-Life 2"})
    prefixes = enumerate_prefixes([lib])
    assert len(prefixes) == 1
    assert prefixes[0].prefix_type is PrefixType.STEAM
    assert prefixes[0].name == "Half-Life 2"


def test_known_runtime_appid_flagged_as_component(tmp_path: Path) -> None:
    lib = _make_library(tmp_path, app_ids=(962960,), manifests={962960: "Steam Linux Runtime 3.0"})
    prefixes = enumerate_prefixes([lib])
    assert len(prefixes) == 1
    assert prefixes[0].prefix_type is PrefixType.STEAM
    assert prefixes[0].is_runtime_component is True


def test_proton_manifest_name_flagged_even_with_unknown_id(tmp_path: Path) -> None:
    lib = _make_library(tmp_path, app_ids=(3240890,), manifests={3240890: "Proton 9.0"})
    prefixes = enumerate_prefixes([lib])
    assert len(prefixes) == 1
    assert prefixes[0].name == "Proton 9.0"
    assert prefixes[0].is_runtime_component is True


def test_regular_games_are_never_flagged_as_components(tmp_path: Path) -> None:
    lib = _make_library(tmp_path, app_ids=(4000,), manifests={4000: "Alice"})
    prefixes = enumerate_prefixes([lib])
    assert len(prefixes) == 1
    assert prefixes[0].is_runtime_component is False


def test_runtime_regex_catches_unknown_slr_release(tmp_path: Path) -> None:
    lib = _make_library(
        tmp_path, app_ids=(999999999,), manifests={999999999: "Steam Linux Runtime 5.0"}
    )
    prefixes = enumerate_prefixes([lib])
    assert len(prefixes) == 1
    assert prefixes[0].is_runtime_component is True


def test_proton_prefixed_game_names_are_not_flagged() -> None:
    assert is_runtime_component(4000, "ProtonUp-Qt") is False
    assert is_runtime_component(4000, "Project Warlock") is False


def test_runtime_component_lowercase_is_flagged() -> None:
    assert is_runtime_component(4000, "proton 9.0") is True
    assert is_runtime_component(4000, "steam linux runtime 3.0") is True
    assert is_runtime_component(4000, "Proton-7.0") is False


def test_orphaned_known_runtime_id_still_flagged(tmp_path: Path) -> None:
    lib = _make_library(tmp_path, app_ids=(962960,))
    prefixes = enumerate_prefixes([lib])
    assert len(prefixes) == 1
    assert prefixes[0].prefix_type is PrefixType.ORPHANED
    assert prefixes[0].is_runtime_component is True


def test_non_steam_classified_with_shortcut_name(tmp_path: Path) -> None:
    lib = _make_library(tmp_path, app_ids=(111400000,))
    root = _make_shortcut_root(tmp_path / "root", {"1234": [(111400000, "Epic Game")]})
    prefixes = enumerate_prefixes([lib], [root])
    assert prefixes[0].prefix_type is PrefixType.NON_STEAM
    assert prefixes[0].name == "Epic Game"


def test_orphaned_without_any_source(tmp_path: Path) -> None:
    lib = _make_library(tmp_path, app_ids=(999,))
    prefixes = enumerate_prefixes([lib])
    assert prefixes[0].prefix_type is PrefixType.ORPHANED
    assert prefixes[0].name == "Unknown (AppID: 999)"


def test_removed_shortcut_becomes_orphaned_but_listed(tmp_path: Path) -> None:
    lib = _make_library(tmp_path, app_ids=(111400000,))
    root = _make_shortcut_root(tmp_path / "root", {"1234": []})
    prefixes = enumerate_prefixes([lib], [root])
    assert len(prefixes) == 1
    assert prefixes[0].prefix_type is PrefixType.ORPHANED


def test_large_appid_handled(tmp_path: Path) -> None:
    lib = _make_library(tmp_path, app_ids=(3_000_000_000,))
    prefixes = enumerate_prefixes([lib])
    assert prefixes[0].app_id == 3_000_000_000
    assert prefixes[0].prefix_type is PrefixType.ORPHANED


def test_leading_zero_dir_normalizes_appid(tmp_path: Path) -> None:
    lib = _make_library(tmp_path)
    (lib.path / "steamapps" / "compatdata" / "007").mkdir()
    prefixes = enumerate_prefixes([lib])
    assert prefixes[0].app_id == 7


def test_malformed_manifest_falls_back_not_hidden(tmp_path: Path) -> None:
    lib = _make_library(tmp_path, app_ids=(500,))
    manifest = lib.path / "steamapps" / "appmanifest_500.acf"
    manifest.write_text('"AppState"\n{\n    "name" ', encoding="utf-8")
    root = _make_shortcut_root(tmp_path / "root", {"1": [(500, "Shortcut Name")]})
    prefixes = enumerate_prefixes([lib], [root])
    assert len(prefixes) == 1
    # The manifest exists, so the game is installed; only the name falls back.
    assert prefixes[0].prefix_type is PrefixType.STEAM
    assert prefixes[0].name == "Shortcut Name"


def test_malformed_manifest_without_shortcut_is_not_orphaned(tmp_path: Path) -> None:
    lib = _make_library(tmp_path, app_ids=(501,))
    manifest = lib.path / "steamapps" / "appmanifest_501.acf"
    manifest.write_text("garbage\x00binary", encoding="utf-8")
    prefixes = enumerate_prefixes([lib])
    assert prefixes[0].prefix_type is PrefixType.STEAM
    assert prefixes[0].name == "Unknown (AppID: 501)"


def test_unreadable_manifest_is_not_orphaned(tmp_path: Path) -> None:
    lib = _make_library(tmp_path, app_ids=(503,))
    # A directory in the manifest's place cannot be read as a file.
    (lib.path / "steamapps" / "appmanifest_503.acf").mkdir()
    prefixes = enumerate_prefixes([lib])
    assert prefixes[0].prefix_type is PrefixType.STEAM


def test_manifest_in_other_library_is_not_orphaned(tmp_path: Path) -> None:
    lib_a = _make_library(tmp_path / "a", name="LibA", app_ids=(504,))
    lib_b = _make_library(tmp_path / "b", name="LibB", manifests={504: "Moved Game"})
    prefixes = enumerate_prefixes([lib_a, lib_b])
    assert len(prefixes) == 1
    assert prefixes[0].prefix_type is PrefixType.STEAM
    assert prefixes[0].name == "Moved Game"
    assert prefixes[0].library == str(lib_a.path)


def test_own_library_manifest_name_wins(tmp_path: Path) -> None:
    lib_a = _make_library(tmp_path / "a", name="LibA", app_ids=(505,), manifests={505: "Own"})
    lib_b = _make_library(tmp_path / "b", name="LibB", manifests={505: "Other"})
    prefixes = enumerate_prefixes([lib_b, lib_a])
    assert prefixes[0].name == "Own"


def _corrupt_shortcut_root(base: Path) -> SteamRoot:
    corrupt = base / "userdata" / "1" / "config"
    corrupt.mkdir(parents=True)
    (corrupt / "shortcuts.vdf").write_bytes(b"\x00broken")
    return SteamRoot(path=base.resolve(), source=RootSource.CUSTOM)


def test_corrupt_shortcuts_keeps_shortcut_range_prefix_out_of_orphans(tmp_path: Path) -> None:
    lib = _make_library(tmp_path, app_ids=(3_000_000_000,))
    root = _corrupt_shortcut_root(tmp_path / "root")
    prefixes = enumerate_prefixes([lib], [root])
    assert prefixes[0].prefix_type is PrefixType.NON_STEAM
    assert prefixes[0].name == "Unknown (AppID: 3000000000)"


def test_corrupt_shortcuts_still_orphans_store_range_prefix(tmp_path: Path) -> None:
    # Store AppIDs never come from shortcuts, so a broken shortcuts file
    # says nothing about them.
    lib = _make_library(tmp_path, app_ids=(999,))
    root = _corrupt_shortcut_root(tmp_path / "root")
    prefixes = enumerate_prefixes([lib], [root])
    assert prefixes[0].prefix_type is PrefixType.ORPHANED


def test_readable_shortcuts_orphan_removed_shortcut(tmp_path: Path) -> None:
    lib = _make_library(tmp_path, app_ids=(3_000_000_000,))
    root = _make_shortcut_root(tmp_path / "root", {"1": [(3_000_000_001 - 2**32, "Other")]})
    prefixes = enumerate_prefixes([lib], [root])
    assert prefixes[0].prefix_type is PrefixType.ORPHANED


def test_manifest_recursion_error_falls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from core import enumeration as enumeration_module

    lib = _make_library(tmp_path, app_ids=(502,), manifests={502: "Game 502"})

    def boom(text: str) -> dict[str, object]:
        raise RecursionError("nesting too deep")

    monkeypatch.setattr(enumeration_module.vdf, "loads", boom)
    assert enumeration_module._manifest_name(lib.path, 502) is None


def test_corrupt_shortcuts_file_skipped_valid_one_used(tmp_path: Path) -> None:
    lib = _make_library(tmp_path, app_ids=(700,))
    corrupt = tmp_path / "root" / "userdata" / "1" / "config"
    corrupt.mkdir(parents=True)
    (corrupt / "shortcuts.vdf").write_bytes(b"\x00broken")
    valid = tmp_path / "root" / "userdata" / "2" / "config"
    valid.mkdir(parents=True)
    (valid / "shortcuts.vdf").write_bytes(build_shortcuts_vdf([(700, "Good Name")]))
    root = SteamRoot(path=(tmp_path / "root").resolve(), source=RootSource.CUSTOM)
    prefixes = enumerate_prefixes([lib], [root])
    assert len(prefixes) == 1
    assert prefixes[0].name == "Good Name"


def test_duplicate_same_appid_and_path_deduped(tmp_path: Path) -> None:
    lib_a = _make_library(tmp_path / "a", app_ids=(800,))
    lib_b = Library(path=lib_a.path, root=tmp_path.resolve())
    prefixes = enumerate_prefixes([lib_a, lib_b])
    assert len(prefixes) == 1


def test_same_appid_different_libraries_both_kept(tmp_path: Path) -> None:
    lib_a = _make_library(tmp_path / "a", name="LibA", app_ids=(801,))
    lib_b = _make_library(tmp_path / "b", name="LibB", app_ids=(801,))
    prefixes = enumerate_prefixes([lib_a, lib_b])
    assert len(prefixes) == 2
    assert {str(lib.path) for lib in (lib_a, lib_b)} == {p.library for p in prefixes}


def test_non_numeric_and_file_entries_ignored(tmp_path: Path) -> None:
    lib = _make_library(tmp_path, app_ids=(900,))
    compatdata = lib.path / "steamapps" / "compatdata"
    (compatdata / "pfx").mkdir()
    (compatdata / ".DS_Store").write_text("", encoding="utf-8")
    (compatdata / "not-a-prefix.txt").write_text("file", encoding="utf-8")
    prefixes = enumerate_prefixes([lib])
    assert len(prefixes) == 1
    assert prefixes[0].app_id == 900


def test_unicode_digit_compatdata_entry_skipped_without_crash(tmp_path: Path) -> None:
    lib = _make_library(tmp_path, app_ids=(900,))
    compatdata = lib.path / "steamapps" / "compatdata"
    (compatdata / "¹").mkdir()
    prefixes = enumerate_prefixes([lib])
    assert len(prefixes) == 1
    assert prefixes[0].app_id == 900


@pytest.mark.skipif(os.geteuid() == 0, reason="permission checks do not apply to root")
def test_unreadable_compatdata_subdir_does_not_crash(tmp_path: Path) -> None:
    lib = _make_library(tmp_path, app_ids=(901,))
    locked = lib.path / "steamapps" / "compatdata" / "901"
    (locked / "pfx").mkdir(parents=True)
    locked.chmod(0o000)
    try:
        prefixes = enumerate_prefixes([lib])
    finally:
        locked.chmod(0o755)
    assert len(prefixes) == 1
    assert prefixes[0].prefix_type is PrefixType.ORPHANED


def test_empty_compatdata_yields_no_prefixes(tmp_path: Path) -> None:
    lib = _make_library(tmp_path)
    assert enumerate_prefixes([lib]) == []


def test_missing_compatdata_skips_library(tmp_path: Path) -> None:
    bare = tmp_path / "Bare"
    bare.mkdir()
    lib = Library(path=bare.resolve(), root=tmp_path.resolve())
    assert enumerate_prefixes([lib]) == []


def test_library_association_recorded(tmp_path: Path) -> None:
    lib = _make_library(tmp_path, app_ids=(950,))
    prefixes = enumerate_prefixes([lib])
    assert prefixes[0].library == str(lib.path)


def test_manifest_priority_over_shortcut(tmp_path: Path) -> None:
    lib = _make_library(tmp_path, app_ids=(960,), manifests={960: "Manifest Wins"})
    root = _make_shortcut_root(tmp_path / "root", {"1": [(960, "Shortcut Loses")]})
    prefixes = enumerate_prefixes([lib], [root])
    assert prefixes[0].prefix_type is PrefixType.STEAM
    assert prefixes[0].name == "Manifest Wins"


def test_shortcuts_map_override_used_without_roots(tmp_path: Path) -> None:
    lib = _make_library(tmp_path, app_ids=(970,))
    prefixes = enumerate_prefixes([lib], shortcuts_map={970: "Injected"})
    assert prefixes[0].prefix_type is PrefixType.NON_STEAM
    assert prefixes[0].name == "Injected"


def test_symlinked_entry_skipped(tmp_path: Path) -> None:
    lib = _make_library(tmp_path, app_ids=(980,))
    outside = tmp_path / "outside"
    outside.mkdir()
    (lib.path / "steamapps" / "compatdata" / "981").symlink_to(outside)
    prefixes = enumerate_prefixes([lib])
    assert [prefix.app_id for prefix in prefixes] == [980]


def test_real_format_shortcut_with_unsigned_appid(tmp_path: Path) -> None:
    lib = _make_library(tmp_path, app_ids=(2455158483, 999999))
    root = _make_shortcut_root(tmp_path / "root", {"1234": [(-1839808813, "Returnal.exe")]})
    prefixes = enumerate_prefixes([lib], [root])
    by_id = {p.app_id: p for p in prefixes}
    assert by_id[2455158483].prefix_type is PrefixType.NON_STEAM
    assert by_id[2455158483].name == "Returnal.exe"
    assert by_id[999999].prefix_type is PrefixType.ORPHANED


def test_enumerate_from_discovery_wires_result(tmp_path: Path) -> None:
    lib = _make_library(tmp_path, app_ids=(990,), manifests={990: "Wired"})
    result = DiscoveryResult(libraries=[lib])
    prefixes = enumerate_from_discovery(result)
    assert len(prefixes) == 1
    assert prefixes[0].name == "Wired"


def test_appid_zero_is_ignored(tmp_path: Path) -> None:
    lib = _make_library(tmp_path, app_ids=(0,))
    assert enumerate_prefixes([lib]) == []


def test_appid_zero_ignored_alongside_valid(tmp_path: Path) -> None:
    lib = _make_library(tmp_path, app_ids=(0, 480), manifests={480: "Half-Life 2"})
    prefixes = enumerate_prefixes([lib])
    assert len(prefixes) == 1
    assert prefixes[0].app_id == 480
    assert all(prefix.app_id != 0 for prefix in prefixes)


def test_leading_zero_zero_is_ignored(tmp_path: Path) -> None:
    lib = _make_library(tmp_path)
    compatdata = lib.path / "steamapps" / "compatdata"
    (compatdata / "00").mkdir()
    (compatdata / "007").mkdir()
    (compatdata / "0").mkdir()
    prefixes = enumerate_prefixes([lib])
    app_ids = [prefix.app_id for prefix in prefixes]
    assert len(prefixes) == 1
    assert 0 not in app_ids
    assert 7 in app_ids


def test_appid_zero_ignored_across_libraries(tmp_path: Path) -> None:
    lib_a = _make_library(tmp_path / "a", name="LibA", app_ids=(0, 480), manifests={480: "Game A"})
    lib_b = _make_library(tmp_path / "b", name="LibB", app_ids=(999,))
    prefixes = enumerate_prefixes([lib_a, lib_b])
    app_ids = [prefix.app_id for prefix in prefixes]
    assert 0 not in app_ids
    assert 480 in app_ids
    assert 999 in app_ids
    assert len(prefixes) == 2


def test_symlinked_compatdata_directory_listed_read_only(tmp_path: Path) -> None:
    outside_compatdata = tmp_path / "outside_compatdata"
    (outside_compatdata / "480").mkdir(parents=True)
    lib_path = tmp_path / "SteamLibrary"
    (lib_path / "steamapps").mkdir(parents=True)
    (lib_path / "steamapps" / "compatdata").symlink_to(outside_compatdata, target_is_directory=True)
    lib = Library(path=lib_path.resolve(), root=tmp_path.resolve())
    prefixes = enumerate_prefixes([lib])
    assert [p.app_id for p in prefixes] == [480]
    assert prefixes[0].on_symlinked_library
    assert not prefixes[0].deletable


def test_symlinked_steamapps_directory_listed_read_only(tmp_path: Path) -> None:
    outside_steamapps = tmp_path / "outside_steamapps"
    (outside_steamapps / "compatdata" / "480").mkdir(parents=True)
    lib_path = tmp_path / "SteamLibrary"
    lib_path.mkdir(parents=True)
    (lib_path / "steamapps").symlink_to(outside_steamapps, target_is_directory=True)
    lib = Library(path=lib_path.resolve(), root=tmp_path.resolve())
    prefixes = enumerate_prefixes([lib])
    assert [p.app_id for p in prefixes] == [480]
    assert prefixes[0].on_symlinked_library
    assert not prefixes[0].deletable


def test_symlinked_compatdata_paths_reports_only_symlinks(tmp_path: Path) -> None:
    from core.enumeration import symlinked_compatdata_paths

    outside = tmp_path / "outside"
    (outside / "480").mkdir(parents=True)
    linked = tmp_path / "Linked"
    (linked / "steamapps").mkdir(parents=True)
    (linked / "steamapps" / "compatdata").symlink_to(outside, target_is_directory=True)
    linked_steamapps = tmp_path / "LinkedSteamapps"
    linked_steamapps.mkdir()
    (linked_steamapps / "steamapps").symlink_to(tmp_path / "Linked" / "steamapps")
    normal = tmp_path / "Normal"
    (normal / "steamapps" / "compatdata").mkdir(parents=True)
    empty = tmp_path / "Empty"
    empty.mkdir()
    libs = [Library(path=path, root=tmp_path) for path in (linked, linked_steamapps, normal, empty)]
    assert symlinked_compatdata_paths(libs) == [
        linked / "steamapps" / "compatdata",
        linked_steamapps / "steamapps",
    ]


def test_symlinked_library_skips_symlinked_entries(tmp_path: Path) -> None:
    outside_compatdata = tmp_path / "outside_compatdata"
    (outside_compatdata / "480").mkdir(parents=True)
    elsewhere = tmp_path / "elsewhere" / "999"
    elsewhere.mkdir(parents=True)
    (outside_compatdata / "999").symlink_to(elsewhere, target_is_directory=True)
    lib_path = tmp_path / "SteamLibrary"
    (lib_path / "steamapps").mkdir(parents=True)
    (lib_path / "steamapps" / "compatdata").symlink_to(outside_compatdata, target_is_directory=True)
    lib = Library(path=lib_path.resolve(), root=tmp_path.resolve())
    assert [p.app_id for p in enumerate_prefixes([lib])] == [480]


def test_broken_compatdata_symlink_lists_nothing(tmp_path: Path) -> None:
    lib_path = tmp_path / "SteamLibrary"
    (lib_path / "steamapps").mkdir(parents=True)
    (lib_path / "steamapps" / "compatdata").symlink_to(tmp_path / "missing")
    lib = Library(path=lib_path.resolve(), root=tmp_path.resolve())
    assert enumerate_prefixes([lib]) == []


def test_real_library_row_wins_over_symlinked_alias(tmp_path: Path) -> None:
    real = _make_library(tmp_path, "Real", app_ids=(480,))
    linked_path = tmp_path / "Linked"
    (linked_path / "steamapps").mkdir(parents=True)
    (linked_path / "steamapps" / "compatdata").symlink_to(
        real.path / "steamapps" / "compatdata", target_is_directory=True
    )
    linked = Library(path=linked_path.resolve(), root=tmp_path.resolve())
    for order in ([linked, real], [real, linked]):
        prefixes = enumerate_prefixes(order)
        assert len(prefixes) == 1
        assert prefixes[0].deletable
        assert prefixes[0].library == str(real.path)
