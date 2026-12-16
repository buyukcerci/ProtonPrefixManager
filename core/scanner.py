"""Safe prefix size scanning with a path-keyed size cache.

The scanner walks prefix directories without ever following symlinks,
counts regular files only while tracking their newest modification time,
and isolates failures: an unreadable nested directory contributes zero
rather than aborting, while an inaccessible prefix root produces a
failed result instead of an exception. Cache
helpers are pure dictionary operations; persistence stays the
responsibility of AppConfig.save_config. Scanning runs in plain Python and
never mutates its inputs, so callers can display the prefix list
immediately and upsert refreshed copies as events arrive.
"""

from __future__ import annotations

import os
import stat as stat_module
from collections.abc import Callable, Collection, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

from core.models import Prefix, ScanStatus

MAX_SCAN_FILES = 500_000
MAX_SCAN_BYTES = 1 << 40


class ScanEventKind(StrEnum):
    """Kind of a scan progress event.

    PROGRESS is reserved for future per-file reporting and is not emitted
    by the current implementation.
    """

    STARTED = "started"
    PROGRESS = "progress"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass(slots=True)
class CacheEntry:
    """Cached scan outcome for one prefix path."""

    size_bytes: int
    last_scanned: datetime
    modified: datetime | None = None

    def to_dict(self) -> dict[str, object]:
        data: dict[str, object] = {
            "size_bytes": self.size_bytes,
            "last_scanned": self.last_scanned.isoformat(),
        }
        if self.modified is not None:
            data["modified"] = self.modified.isoformat()
        return data

    @classmethod
    def from_dict(cls, data: object) -> CacheEntry | None:
        """Parse a raw cache mapping, returning None on any malformed value.

        A missing or unusable "modified" value parses as None so cache
        entries written before that field existed, or with a corrupt one,
        keep their valid cached size.
        """
        if not isinstance(data, dict):
            return None
        size_bytes = data.get("size_bytes")
        if not isinstance(size_bytes, int) or isinstance(size_bytes, bool) or size_bytes < 0:
            return None
        raw_timestamp = data.get("last_scanned")
        if not isinstance(raw_timestamp, str):
            return None
        try:
            last_scanned = datetime.fromisoformat(raw_timestamp)
        except ValueError:
            return None
        raw_modified = data.get("modified")
        modified: datetime | None = None
        if isinstance(raw_modified, str):
            try:
                modified = datetime.fromisoformat(raw_modified)
            except ValueError:
                modified = None
        return cls(size_bytes=size_bytes, last_scanned=last_scanned, modified=modified)


@dataclass(slots=True)
class ScanEvent:
    """Progress event emitted while scanning a sequence of prefixes.

    STARTED carries the original Prefix. COMPLETED and FAILED carry the
    refreshed copy (SCANNED with size and timestamp, or FAILED) so callers
    can upsert it directly; size_bytes mirrors the completed total.
    """

    kind: ScanEventKind
    prefix: Prefix | Path
    size_bytes: int | None = None
    error: str | None = None


@dataclass(slots=True)
class ScanResult:
    """Synchronous outcome of scanning a single directory tree."""

    path: Path
    size_bytes: int = 0
    error: str | None = None
    modified: datetime | None = None


def cache_key(target: Prefix | Path) -> str:
    """Normalized cache key matching Store._dedupe_key path semantics.

    Resolving touches the filesystem, so callers on a UI thread should
    compute a key once (ideally off-thread) and pass it to the cache
    functions below through their key parameter.
    """
    path = target.path if isinstance(target, Prefix) else target
    return str(path.resolve(strict=False)).rstrip("/")


def _is_usable_entry(entry: CacheEntry | None) -> bool:
    """True when the cached entry is present and holds a nonzero size.

    Zero entries are distrusted because they may predate population.
    """
    return entry is not None and entry.size_bytes != 0


# Paths that Steam or Wine rewrite whenever a prefix is used. Wine saves the
# registry hives when wineserver shuts down, and Steam touches the compatdata
# directory itself when it (re)creates the prefix. Checking a handful of
# mtimes is far cheaper than a full walk and catches the common case of a
# game having been played since the last scan.
_FRESHNESS_MARKERS: tuple[str, ...] = (
    "",
    "pfx",
    "pfx/user.reg",
    "pfx/system.reg",
    "pfx/userdef.reg",
)


def _changed_since(path: Path, when: datetime) -> bool:
    """True when any freshness marker under path was modified after when.

    Missing markers are ignored. An unusable timestamp counts as changed so
    the caller falls back to a real scan.
    """
    try:
        cutoff = when.timestamp()
    except (OverflowError, OSError, ValueError):
        return True
    for relative in _FRESHNESS_MARKERS:
        target = path / relative if relative else path
        try:
            info = os.stat(target, follow_symlinks=False)
        except OSError:
            continue
        if info.st_mtime > cutoff:
            return True
    return False


def _is_fresh_entry(entry: CacheEntry | None, prefix: Prefix) -> bool:
    """True when entry is usable and the prefix has not changed since it was scanned."""
    if not _is_usable_entry(entry):
        return False
    assert entry is not None  # narrowed by _is_usable_entry
    return not _changed_since(prefix.path, entry.last_scanned)


def load_cached(cache: dict[str, dict], prefix: Prefix, *, key: str | None = None) -> Prefix | None:
    """Return a scanned copy of prefix when a valid, still-fresh cache entry exists.

    Entries with size_bytes == 0 are treated as misses: a zero may have
    been captured before the prefix was populated, and replaying it would
    pin the stale total forever. Entries older than the prefix's registry
    files (see _FRESHNESS_MARKERS) are misses too, so a game played since
    the last scan gets re-measured. key is a precomputed cache_key(prefix);
    when omitted it is computed here, which resolves the path on disk.
    """
    entry = CacheEntry.from_dict(cache.get(key if key is not None else cache_key(prefix)))
    if not _is_fresh_entry(entry, prefix):
        return None
    assert entry is not None  # narrowed by _is_fresh_entry
    return replace(
        prefix,
        size_bytes=entry.size_bytes,
        scan_status=ScanStatus.SCANNED,
        last_scanned=entry.last_scanned,
        modified=entry.modified,
    )


def save_cached(cache: dict[str, dict], prefix: Prefix, *, key: str | None = None) -> None:
    """Store prefix's scan outcome under its cache key, mutating cache in place.

    The caller remains responsible for persisting via AppConfig.save_config.
    """
    if prefix.last_scanned is None:
        raise ValueError("cannot cache a prefix without last_scanned timestamp")
    entry: dict[str, object] = {
        "size_bytes": prefix.size_bytes,
        "last_scanned": prefix.last_scanned.isoformat(),
    }
    if prefix.modified is not None:
        entry["modified"] = prefix.modified.isoformat()
    cache[key if key is not None else cache_key(prefix)] = entry


def record_scan(cache: dict[str, dict], prefix: Prefix, *, key: str | None = None) -> None:
    """Persist one completed scan: save a nonzero sized result, else drop the entry.

    Zero sizes are never cached (see load_cached), and a prefix without a
    scan timestamp has nothing trustworthy to store. This is the single
    place that rule lives; both the scanner and the UI call it.
    """
    if prefix.size_bytes != 0 and prefix.last_scanned is not None:
        save_cached(cache, prefix, key=key)
    else:
        invalidate(cache, prefix, key=key)


def prune_cache(
    cache: dict[str, dict], live_keys: Collection[str], library_paths: Iterable[Path]
) -> int:
    """Drop entries for prefixes that are gone from a library still present.

    Only keys under steamapps/compatdata of one of library_paths are
    candidates, so entries of a library that is not mounted right now are
    kept. Returns how many entries were removed.
    """
    roots = [str(path / "steamapps" / "compatdata").rstrip("/") + "/" for path in library_paths]
    stale = [
        key for key in cache if key not in live_keys and any(key.startswith(root) for root in roots)
    ]
    for key in stale:
        del cache[key]
    return len(stale)


def invalidate(cache: dict[str, dict], target: Prefix | Path, *, key: str | None = None) -> None:
    """Remove the cache entry for target if present."""
    cache.pop(key if key is not None else cache_key(target), None)


def refresh_needed(
    cache: dict[str, dict], prefix: Prefix, force: bool = False, *, key: str | None = None
) -> bool:
    """True when force is set, the entry is missing or stale, or the cached size is zero.

    Zero entries are deliberately distrusted because they may predate
    population. Legitimately empty prefixes are therefore re-walked every
    launch until they contain bytes; the cost is one cheap scandir and
    correctness wins. An entry is stale when the prefix changed after it
    was scanned (see _FRESHNESS_MARKERS).
    """
    if force:
        return True
    entry = CacheEntry.from_dict(cache.get(key if key is not None else cache_key(prefix)))
    return not _is_fresh_entry(entry, prefix)


def _safe_timestamp(timestamp: float | None) -> datetime | None:
    if timestamp is None:
        return None
    try:
        return datetime.fromtimestamp(timestamp, tz=UTC)
    except (OverflowError, OSError, ValueError):
        return None


def scan_prefix(
    path: Path,
    *,
    max_files: int = MAX_SCAN_FILES,
    max_bytes: int = MAX_SCAN_BYTES,
    should_stop: Callable[[], bool] | None = None,
) -> ScanResult:
    """Recursively total the disk space of regular files under path.

    Each file counts its allocated blocks (st_blocks * 512), like du, so a
    sparse file counts what it really takes and the total is what deleting
    the tree would free. A file with several hard links inside the tree
    counts once. Symlinked files and directories are skipped entirely, so a link pointing
    outside the prefix can never inflate the total. Unreadable or vanishing
    entries are ignored; only a failure on the root itself yields an error
    result instead of raising. File-count and byte budgets bound runaway
    trees: the walk stops early and returns the partial total with a
    truncated error so callers report FAILED instead of a false complete
    total. A true should_stop callback aborts the walk with a cancelled
    error so the caller can report FAILED instead of a false complete
    total. The callback is polled once per directory and every 1000
    entries inside large directories to keep cancellation responsive.
    """
    try:
        root_entries = _listdir(path)
    except OSError as exc:
        return ScanResult(path=path, size_bytes=0, error=str(exc))
    total = 0
    file_count = 0
    entry_count = 0
    newest_mtime: float | None = None
    seen_links: set[tuple[int, int]] = set()
    stack: list[list[os.DirEntry[str]]] = [root_entries]
    while stack:
        if should_stop is not None and should_stop():
            return ScanResult(path=path, size_bytes=total, error="cancelled")
        for entry in stack.pop():
            entry_count += 1
            if entry_count % 1000 == 0 and should_stop is not None and should_stop():
                return ScanResult(path=path, size_bytes=total, error="cancelled")
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            mode = info.st_mode
            if stat_module.S_ISLNK(mode):
                continue
            if stat_module.S_ISDIR(mode):
                file_count += 1
                if file_count >= max_files:
                    stack.clear()
                    cut_modified = _safe_timestamp(newest_mtime)
                    return ScanResult(
                        path=path, size_bytes=total, error="truncated", modified=cut_modified
                    )
                child = Path(entry.path)
                try:
                    stack.append(_listdir(child))
                except OSError:
                    continue
            elif stat_module.S_ISREG(mode):
                if info.st_nlink > 1:
                    identity = (info.st_dev, info.st_ino)
                    if identity in seen_links:
                        continue
                    seen_links.add(identity)
                total += _allocated_bytes(info)
                file_count += 1
                if newest_mtime is None or info.st_mtime > newest_mtime:
                    newest_mtime = info.st_mtime
                if file_count >= max_files or total >= max_bytes:
                    stack.clear()
                    cut_modified = _safe_timestamp(newest_mtime)
                    return ScanResult(
                        path=path, size_bytes=total, error="truncated", modified=cut_modified
                    )
    modified = _safe_timestamp(newest_mtime)
    return ScanResult(path=path, size_bytes=total, error=None, modified=modified)


def scan_prefixes(
    prefixes: Sequence[Prefix],
    cache: dict[str, dict] | None = None,
    *,
    on_event: Callable[[ScanEvent], None] | None = None,
    force_refresh: bool = False,
    should_stop: Callable[[], bool] | None = None,
) -> Iterable[ScanEvent]:
    """Lazily scan prefixes in order, emitting STARTED then COMPLETED or FAILED.

    Iteration drives the work; nothing scans until the first next() call, so
    callers may interleave rendering between events. When on_event is given,
    events are delivered through it instead of being yielded. Valid cache
    hits are reported as completed without walking the disk unless
    force_refresh is set. The input sequence is never mutated; attach the
    refreshed Prefix from each terminal event via Store.upsert. When
    should_stop reports true the remaining work ends with FAILED events
    carrying a cancelled error instead of partial totals.
    """
    for prefix in prefixes:
        if should_stop is not None and should_stop():
            event = ScanEvent(
                kind=ScanEventKind.FAILED,
                prefix=replace(prefix, scan_status=ScanStatus.FAILED),
                error="cancelled",
            )
            if on_event is not None:
                on_event(event)
            else:
                yield event
            return
        for event in _scan_one(prefix, cache, force_refresh=force_refresh, should_stop=should_stop):
            if should_stop is not None and should_stop():
                cancelled = ScanEvent(
                    kind=ScanEventKind.FAILED,
                    prefix=replace(prefix, scan_status=ScanStatus.FAILED),
                    error="cancelled",
                )
                if on_event is not None:
                    on_event(cancelled)
                else:
                    yield cancelled
                return
            if on_event is not None:
                on_event(event)
            else:
                yield event


def _scan_one(
    prefix: Prefix,
    cache: dict[str, dict] | None,
    *,
    force_refresh: bool,
    should_stop: Callable[[], bool] | None = None,
) -> Iterator[ScanEvent]:
    yield ScanEvent(kind=ScanEventKind.STARTED, prefix=prefix)
    if cache is not None and not force_refresh:
        cached = load_cached(cache, prefix)
        if cached is not None:
            yield ScanEvent(
                kind=ScanEventKind.COMPLETED, prefix=cached, size_bytes=cached.size_bytes
            )
            return
    result = scan_prefix(prefix.path, should_stop=should_stop)
    if result.error is not None:
        yield ScanEvent(
            kind=ScanEventKind.FAILED,
            prefix=replace(prefix, scan_status=ScanStatus.FAILED),
            error=result.error,
        )
        return
    scanned = replace(
        prefix,
        size_bytes=result.size_bytes,
        scan_status=ScanStatus.SCANNED,
        last_scanned=datetime.now(UTC),
        modified=result.modified,
    )
    if cache is not None:
        record_scan(cache, scanned)
    yield ScanEvent(kind=ScanEventKind.COMPLETED, prefix=scanned, size_bytes=scanned.size_bytes)


def _allocated_bytes(info: os.stat_result) -> int:
    """Disk space of one file; st_size where st_blocks is not available."""
    blocks = getattr(info, "st_blocks", None)
    if blocks is None:
        return info.st_size
    return blocks * 512


def _listdir(path: Path) -> list[os.DirEntry[str]]:
    with os.scandir(path) as iterator:
        return list(iterator)
