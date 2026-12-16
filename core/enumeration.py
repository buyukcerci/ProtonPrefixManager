"""Prefix enumeration and classification from discovered Steam libraries.

Walks each library's steamapps/compatdata directory, resolves a display name
per the priority chain appmanifest > shortcuts.vdf > unknown fallback, and
classifies every numeric AppID directory as STEAM, NON_STEAM, or ORPHANED.
A malformed or unreadable file never removes unrelated prefixes. When the
file that would prove ownership exists but cannot be read, the prefix is
never called orphaned: an unreadable manifest still means the game is
installed, and while any shortcuts.vdf fails to load, a prefix in the
non-Steam AppID range stays NON_STEAM under an unknown name.
"""

from __future__ import annotations

import os
import re
import stat
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import vdf

from core.discovery import COMPATDATA_DIR, STEAMAPPS_DIR, DiscoveryResult, Library, SteamRoot
from core.models import Prefix, PrefixType, ScanStatus, parse_ascii_decimal
from core.vdf_binary import ShortcutsParseError, load_shortcuts_vdf
from core.vdf_read import MAX_VDF_BYTES, read_vdf_bounded

USERDATA_DIR = "userdata"
CONFIG_DIR = "config"
SHORTCUTS_FILE = "shortcuts.vdf"

UNKNOWN_NAME_TEMPLATE = "Unknown (AppID: {app_id})"

# Steam installs its own runtime and Proton tooling as pseudo-apps with real
# manifests, so they enumerate as ordinary STEAM prefixes. The curated AppID
# list may lag Valve; the name pattern catches releases the list is missing.
# Pattern matches Proton 9.0 and Steam Linux Runtime 5.0, rejects
# ProtonUp-Qt and Proton-7.0, uses word boundary plus (?!-) to avoid
# Proton-Up false positives, case insensitive for lower case manifests.
RUNTIME_COMPONENT_APP_IDS = frozenset({226490, 962960, 1070560, 1391110, 2805730, 3240890})
RUNTIME_COMPONENT_NAME_PATTERN = re.compile(
    r"^(Proton|Steam Linux Runtime|Steam Runtime)\b(?!-)", re.IGNORECASE
)

# AppID 0 is Steam's internal probe prefix for shader pre-cache and
# D3D driver query; it is not a real game and is recreated on launch,
# so it is always ignored.
IGNORED_APP_IDS = frozenset({0})

# Steam gives non-Steam shortcuts AppIDs with the top bit of the 32-bit
# value set; store AppIDs stay below it.
SHORTCUT_APP_ID_MIN = 2**31


@dataclass(frozen=True, slots=True)
class ManifestLookup:
    """Result of reading one appmanifest: whether it exists and its name.

    exists is True for a manifest that is present but unreadable, so the
    caller can tell an installed game with a broken manifest from no game.
    """

    exists: bool
    name: str | None


_NO_MANIFEST = ManifestLookup(exists=False, name=None)


def is_runtime_component(app_id: int, resolved_name: str | None) -> bool:
    """True when the AppID or resolved manifest name identifies a Steam component."""
    if app_id in RUNTIME_COMPONENT_APP_IDS:
        return True
    if resolved_name is None:
        return False
    stripped = resolved_name.strip()
    if not stripped:
        return False
    return bool(RUNTIME_COMPONENT_NAME_PATTERN.search(stripped))


def enumerate_from_discovery(result: DiscoveryResult) -> list[Prefix]:
    """Convenience wrapper feeding a DiscoveryResult straight into enumeration."""
    return enumerate_prefixes(result.libraries, result.roots)


def is_real_dir(path: Path) -> bool:
    """True when path is a directory and not a symlink; errors fail closed.

    A single lstat decides both conditions, so no swap can slip in
    between a symlink check and a directory check.
    """
    try:
        return stat.S_ISDIR(os.stat(path, follow_symlinks=False).st_mode)
    except OSError:
        return False


def library_steamapps_subdir(library: Library, name: str) -> Path | None:
    """Lexical steamapps/<name> path of a library, or None when unusable.

    Both steamapps and the subdirectory must be real directories; a
    symlink at either level is refused rather than followed, so the
    library cannot relocate its contents (and the deletion boundary)
    elsewhere.
    """
    steamapps = library.path / STEAMAPPS_DIR
    subdir = steamapps / name
    if is_real_dir(steamapps) and is_real_dir(subdir):
        return subdir
    return None


def library_compatdata_dir(library: Library) -> Path | None:
    """Lexical steamapps/compatdata path of a library, or None when unusable."""
    return library_steamapps_subdir(library, COMPATDATA_DIR)


def symlinked_compatdata_paths(libraries: Sequence[Library]) -> list[Path]:
    """steamapps or compatdata paths that exist but are symlinks.

    Libraries with such a path are skipped by enumerate_prefixes and by
    the deletion boundary; this lets the UI report them instead of the
    library silently showing no prefixes. A missing directory is normal
    for a library without Proton games and is not reported.
    """
    result: list[Path] = []
    for library in libraries:
        link = compatdata_symlink(library.path)
        if link is not None:
            result.append(link)
    return result


def compatdata_symlink(library_path: Path) -> Path | None:
    """The steamapps or compatdata path under library_path that is a symlink, if any."""
    return steamapps_subdir_symlink(library_path, COMPATDATA_DIR)


def steamapps_subdir_symlink(library_path: Path, name: str) -> Path | None:
    """The steamapps or steamapps/<name> path under library_path that is a symlink."""
    steamapps = library_path / STEAMAPPS_DIR
    for path in (steamapps, steamapps / name):
        try:
            if stat.S_ISLNK(os.stat(path, follow_symlinks=False).st_mode):
                return path
        except OSError:
            return None
    return None


def enumerate_prefixes(
    libraries: Sequence[Library],
    roots: Sequence[SteamRoot] | None = None,
    *,
    shortcuts_map: Mapping[int, str] | None = None,
    shortcuts_complete: bool = True,
) -> list[Prefix]:
    """Enumerate prefixes under each library's compatdata in discovery order,
    skipping AppID 0 which is Steam's internal probe prefix.

    Compatdata directory entries must be ASCII decimal digits. Names resolve
    manifest first (the prefix's own library, then every other library,
    since a game moved between libraries can leave its prefix behind), then
    shortcut entries from every root's userdata directories, then the
    Unknown fallback. shortcuts_complete only applies with shortcuts_map;
    when the map is loaded here, a failed shortcuts.vdf read sets it. Results dedupe on (AppID,
    resolved path), keeping the first occurrence, using the same
    normalization as Store._dedupe_key. Symlinked compatdata children are
    intentionally skipped instead of followed, so prefixes relocated via
    symlinks are never listed outside their library. A library whose
    steamapps or compatdata directory is itself a symlink is listed through
    the link, read-only: its rows carry on_symlinked_library, cannot be
    selected, and are refused by deletion; symlinked_compatdata_paths
    reports those libraries so callers can say why. Unreadable or missing
    compatdata directories are skipped silently.
    """
    if shortcuts_map is not None:
        shortcuts = dict(shortcuts_map)
    else:
        shortcuts, shortcuts_complete = load_shortcuts_checked(roots or ())
    prefixes: list[Prefix] = []
    seen: dict[tuple[int, str], int] = {}
    manifest_cache: dict[tuple[Path, int], ManifestLookup] = {}

    def classify(app_id: int, path: Path, library: Library) -> Prefix:
        others = [other for other in libraries if other.path != library.path]
        return _classify(
            app_id,
            path,
            library,
            shortcuts,
            other_libraries=others,
            shortcuts_complete=shortcuts_complete,
            manifest_cache=manifest_cache,
        )

    for library in libraries:
        compatdata = library_compatdata_dir(library)
        via_symlink = False
        if compatdata is None:
            # A symlinked steamapps or compatdata (the usual NTFS-library
            # setup) is followed for listing only; the rows are marked so
            # they can never be selected, and deletion refuses them anyway.
            if compatdata_symlink(library.path) is None:
                continue
            compatdata = library.path / STEAMAPPS_DIR / COMPATDATA_DIR
            via_symlink = True
        try:
            entries = sorted(compatdata.iterdir(), key=lambda entry: entry.name)
        except OSError:
            continue
        for entry in entries:
            if not is_real_dir(entry):
                continue
            app_id = parse_ascii_decimal(entry.name)
            if app_id is None:
                continue
            # Skip ignored probe prefixes (see IGNORED_APP_IDS).
            if app_id in IGNORED_APP_IDS:
                continue
            path = entry.resolve(strict=False)
            key = (app_id, str(path).rstrip("/"))
            if key in seen:
                # A symlinked library can point at another library's real
                # compatdata; the directly reachable row wins so the prefix
                # stays deletable from its real location.
                index = seen[key]
                if prefixes[index].on_symlinked_library and not via_symlink:
                    prefixes[index] = classify(app_id, path, library)
                continue
            seen[key] = len(prefixes)
            prefix = classify(app_id, path, library)
            prefix.on_symlinked_library = via_symlink
            prefixes.append(prefix)
    return prefixes


@dataclass(frozen=True, slots=True)
class AppIdentity:
    """Display name and classification of one AppID within a library."""

    name: str
    app_type: PrefixType
    runtime_component: bool


def identify_app(
    app_id: int,
    library: Library,
    shortcuts: Mapping[int, str],
    *,
    other_libraries: Sequence[Library] = (),
    manifest_cache: dict[tuple[Path, int], ManifestLookup] | None = None,
    shortcuts_complete: bool = True,
) -> AppIdentity:
    """Resolve an AppID's name and type: manifest > shortcut > unknown.

    Shared by prefix and shader cache enumeration so both classify the
    same AppID the same way. Callers pass other_libraries to search after
    the own library, in order, because the game can sit in a different
    library than its prefix or cache. manifest_cache lets one enumeration
    pass avoid re-reading the same manifest per library.

    A manifest that exists but cannot be read still marks the app as an
    installed Steam game; only its name falls back. When
    shortcuts_complete is False (some shortcuts.vdf failed to load), an
    AppID in the shortcut range with no other source is NON_STEAM under
    an unknown name instead of ORPHANED, since the missing shortcut list
    may hold it.
    """
    manifest_exists = False
    manifest_name: str | None = None
    for candidate in (library, *other_libraries):
        lookup = _cached_manifest(candidate.path, app_id, manifest_cache)
        if lookup.exists:
            manifest_exists = True
        if lookup.name is not None:
            manifest_name = lookup.name
            break
    shortcut_name = shortcuts.get(app_id)
    resolved_name = manifest_name if manifest_name is not None else shortcut_name
    runtime_component = is_runtime_component(app_id, resolved_name)
    unknown_name = UNKNOWN_NAME_TEMPLATE.format(app_id=app_id)
    if manifest_exists:
        name = resolved_name if resolved_name is not None else unknown_name
        return AppIdentity(name, PrefixType.STEAM, runtime_component)
    if shortcut_name is not None:
        return AppIdentity(shortcut_name, PrefixType.NON_STEAM, runtime_component)
    if not shortcuts_complete and app_id >= SHORTCUT_APP_ID_MIN:
        return AppIdentity(unknown_name, PrefixType.NON_STEAM, runtime_component)
    return AppIdentity(unknown_name, PrefixType.ORPHANED, runtime_component)


def load_shortcuts(roots: Sequence[SteamRoot]) -> dict[int, str]:
    """Merged shortcut names from every root; see _load_shortcuts."""
    return _load_shortcuts(roots)[0]


def load_shortcuts_checked(roots: Sequence[SteamRoot]) -> tuple[dict[int, str], bool]:
    """Merged shortcut names and whether every shortcuts.vdf loaded."""
    return _load_shortcuts(roots)


def _classify(
    app_id: int,
    path: Path,
    library: Library,
    shortcuts: Mapping[int, str],
    *,
    other_libraries: Sequence[Library] = (),
    shortcuts_complete: bool = True,
    manifest_cache: dict[tuple[Path, int], ManifestLookup] | None = None,
) -> Prefix:
    identity = identify_app(
        app_id,
        library,
        shortcuts,
        other_libraries=other_libraries,
        manifest_cache=manifest_cache,
        shortcuts_complete=shortcuts_complete,
    )
    return Prefix(
        app_id=app_id,
        name=identity.name,
        prefix_type=identity.app_type,
        path=path,
        library=str(library.path),
        size_bytes=0,
        scan_status=ScanStatus.NOT_SCANNED,
        is_runtime_component=identity.runtime_component,
    )


def _cached_manifest(
    library_path: Path, app_id: int, cache: dict[tuple[Path, int], ManifestLookup] | None
) -> ManifestLookup:
    if cache is None:
        return _read_manifest(library_path, app_id)
    key = (library_path, app_id)
    if key not in cache:
        cache[key] = _read_manifest(library_path, app_id)
    return cache[key]


def _manifest_name(library_path: Path, app_id: int) -> str | None:
    """Return the manifest display name, or None when absent/unreadable."""
    return _read_manifest(library_path, app_id).name


def _read_manifest(library_path: Path, app_id: int) -> ManifestLookup:
    """Read one appmanifest; a missing file is the only "does not exist"."""
    manifest = library_path / STEAMAPPS_DIR / f"appmanifest_{app_id}.acf"
    unreadable = ManifestLookup(exists=True, name=None)
    try:
        text = read_vdf_bounded(manifest, MAX_VDF_BYTES)
    except FileNotFoundError:
        return _NO_MANIFEST
    except (OSError, UnicodeDecodeError):
        return unreadable
    if text is None:
        return unreadable
    try:
        data = vdf.loads(text)
    except (TypeError, ValueError, SyntaxError, RecursionError):
        return unreadable
    if not isinstance(data, dict):
        return unreadable
    state = data.get("AppState")
    if not isinstance(state, dict):
        return unreadable
    name = state.get("name")
    if not isinstance(name, str) or not name.strip():
        return unreadable
    return ManifestLookup(exists=True, name=name.strip())


def _load_shortcuts(roots: Sequence[SteamRoot]) -> tuple[dict[int, str], bool]:
    """Merge shortcut maps from every root's userdata directories, first wins.

    Files are visited in root order with per-directory sorted traversal, so
    the first readable occurrence of an AppID provides its display name.
    Corrupt or unreadable shortcuts files are skipped without affecting the
    remaining sources; the returned flag is False when any was skipped.
    A missing userdata directory is normal and does not clear the flag.
    """
    merged: dict[int, str] = {}
    complete = True
    for root in roots:
        userdata = root.path / USERDATA_DIR
        try:
            files = sorted(userdata.glob(f"*/{CONFIG_DIR}/{SHORTCUTS_FILE}"))
        except OSError:
            complete = False
            continue
        for shortcuts_path in files:
            try:
                entries = load_shortcuts_vdf(shortcuts_path)
            except FileNotFoundError:
                continue
            except (ShortcutsParseError, OSError, RecursionError):
                complete = False
                continue
            for app_id, name in entries.items():
                merged.setdefault(app_id, name)
    return merged, complete
