"""QRunnable workers moving core pipelines off the UI thread.

Each worker carries the pipeline epoch it was started under; the window
ignores signals from stale epochs instead of killing running workers.
Signal payloads cross threads as plain Python objects via Signal(object).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Generic, Protocol, TypeVar

from PySide6.QtCore import QObject, QRunnable, Signal

from core.analytics import storage_capacity
from core.deletion import (
    DeleteMode,
    DeletionResult,
    DeletionStatus,
    FailureKind,
    RejectReason,
    ShaderDeletionResult,
    ToolDeletionResult,
    iter_delete_prefixes,
    iter_delete_shader_caches,
    iter_delete_tools,
)
from core.discovery import (
    DiscoveryError,
    DiscoveryErrorKind,
    DiscoveryResult,
    Library,
    SteamRoot,
    discover,
)
from core.enumeration import enumerate_from_discovery, symlinked_compatdata_paths
from core.models import Prefix, prefix_key
from core.opener import OpenResult, OpenStatus, open_folder
from core.scanner import cache_key, load_cached, scan_prefix, scan_prefixes
from core.shaders import ShaderCache, enumerate_shader_caches
from core.toolmap import (
    ToolMapError,
    contributing_roots,
    load_tool_mapping,
    load_tool_mapping_with_roots,
)
from core.tools import EnumerationWarning, Tool, enumerate_tools, used_by

_logger = logging.getLogger(__name__)


class _HasPath(Protocol):
    @property
    def path(self) -> Path: ...


class DiscoverySignals(QObject):
    finished = Signal(object, int)


@dataclass(slots=True)
class DiscoveryExtras:
    """Everything the window needs after discovery that touches the disk.

    cached holds a scanned copy of each prefix whose size-cache entry was
    still fresh, keyed by prefix_key; prefixes missing from it need a scan.
    """

    tool_mapping: dict[int, str]
    tool_errors: list[ToolMapError]
    contributing_roots: set[Path]
    tools: list[Tool]
    enumeration_warnings: list[EnumerationWarning]
    symlinked_paths: list[Path]
    used_by: dict[str, list[int]]
    disk_capacity: int | None
    cached: dict[tuple[int, str], Prefix] = field(default_factory=dict)


class DiscoveryWorker(QRunnable):
    """Runs discovery plus enumeration and reports the combined payload.

    cache_keys maps each enumerated prefix's prefix_key to its size-cache
    key. Building a cache key resolves the path on disk, so it is done
    here, off the UI thread; the window reads the mapping from the worker
    once finished has fired. extras carries the tool mapping, tool list,
    disk capacity and size-cache lookups for the same reason; it stays
    None when that step failed, and the window then does the work itself.
    size_cache is a snapshot of the window's size cache.
    """

    def __init__(
        self,
        custom_roots: Sequence[str],
        epoch: int,
        size_cache: Mapping[str, dict] | None = None,
    ) -> None:
        super().__init__()
        self._custom_roots = list(custom_roots)
        self._size_cache = dict(size_cache) if size_cache is not None else None
        self.epoch = epoch
        self.cache_keys: dict[tuple[int, str], str] = {}
        self.extras: DiscoveryExtras | None = None
        self.signals = DiscoverySignals()

    def run(self) -> None:
        result = DiscoveryResult()
        prefixes: list[Prefix] = []
        try:
            result = discover(custom_roots=self._custom_roots)
            prefixes = enumerate_from_discovery(result)
            self.cache_keys = {prefix_key(prefix): cache_key(prefix) for prefix in prefixes}
            self.extras = self._build_extras(result, prefixes)
        except Exception as exc:
            _logger.error("discovery worker failed: %s", exc)
            kind = (
                DiscoveryErrorKind.PERMISSION
                if isinstance(exc, PermissionError)
                else DiscoveryErrorKind.CRASH
            )
            result.errors.append(DiscoveryError(kind=kind, message=str(exc), path=None))
        finally:
            self.signals.finished.emit((result, prefixes), self.epoch)

    def _build_extras(
        self, result: DiscoveryResult, prefixes: Sequence[Prefix]
    ) -> DiscoveryExtras | None:
        try:
            mapping, errors, contributing = load_tool_mapping_with_roots(result.roots)
            tools, warnings = enumerate_tools(result.roots, result.libraries)
            cached: dict[tuple[int, str], Prefix] = {}
            if self._size_cache is not None:
                for prefix in prefixes:
                    identity = prefix_key(prefix)
                    hit = load_cached(self._size_cache, prefix, key=self.cache_keys.get(identity))
                    if hit is not None:
                        cached[identity] = hit
            return DiscoveryExtras(
                tool_mapping=mapping,
                tool_errors=errors,
                contributing_roots=contributing,
                tools=tools,
                enumeration_warnings=list(warnings),
                symlinked_paths=symlinked_compatdata_paths(result.libraries),
                used_by=used_by(tools, mapping),
                disk_capacity=storage_capacity(
                    [library.path for library in result.libraries]
                ).total_bytes,
                cached=cached,
            )
        except Exception as exc:
            _logger.error("discovery follow-up failed, window will redo it: %s", exc)
            return None


class ShaderEnumerationSignals(QObject):
    finished = Signal(object, int)


class ShaderEnumerationWorker(QRunnable):
    """Lists shader caches off the UI thread.

    Enumeration reads every cache directory, its manifest and each root's
    shortcuts.vdf, which is too slow for the GUI thread on large
    libraries. Emits (caches, warnings); on an unexpected error the
    payload is empty so the window still leaves its loading state.
    """

    def __init__(
        self, libraries: Sequence[Library], roots: Sequence[SteamRoot], epoch: int
    ) -> None:
        super().__init__()
        self._libraries = list(libraries)
        self._roots = list(roots)
        self.epoch = epoch
        self.signals = ShaderEnumerationSignals()

    def run(self) -> None:
        payload: tuple[list[Any], list[Any]] = ([], [])
        try:
            caches, warnings = enumerate_shader_caches(self._libraries, self._roots)
            payload = (list(caches), list(warnings))
        except Exception as exc:
            _logger.error("shader enumeration worker failed: %s", exc)
        finally:
            self.signals.finished.emit(payload, self.epoch)


class ScanSignals(QObject):
    scan_event = Signal(object, int)
    finished = Signal(int)


class ScanWorker(QRunnable):
    """Streams scan events for the given prefixes.

    The cache passed in is only read (as a snapshot); persisting results
    is the receiver's job, done on the GUI thread from the events.
    """

    def __init__(
        self,
        prefixes: Sequence[Prefix],
        cache: dict[str, dict],
        epoch: int,
        is_stale: Callable[[], bool] | None = None,
    ) -> None:
        super().__init__()
        self._prefixes = list(prefixes)
        self._cache = cache
        self.epoch = epoch
        self._is_stale = is_stale
        self.signals = ScanSignals()

    def run(self) -> None:
        try:
            stop = self._is_stale
            for event in scan_prefixes(self._prefixes, self._cache, should_stop=stop):
                if stop is not None and stop():
                    break
                self.signals.scan_event.emit(event, self.epoch)
        except Exception as exc:
            _logger.error("scan worker failed: %s", exc)
        finally:
            self.signals.finished.emit(self.epoch)


class DeletionSignals(QObject):
    result_ready = Signal(object, int)
    finished = Signal(int)


_ItemT = TypeVar("_ItemT", Prefix, ShaderCache)
_ResultT = TypeVar("_ResultT", DeletionResult, ShaderDeletionResult)


class _StreamingDeletionWorker(QRunnable, Generic[_ItemT, _ResultT]):
    """Shared run loop for the prefix and shader cache deletion workers.

    Subclasses supply the core iterator, how to read the deleted record
    off a result, and how to build a synthetic FAILED result. The iterator
    is looked up when run() executes, not bound at class definition, so a
    module attribute patched after import is the one that runs.
    """

    _log_label = "deletion worker"

    def __init__(
        self,
        items: Sequence[_ItemT],
        libraries: Sequence[Library],
        mode: DeleteMode,
        epoch: int,
    ) -> None:
        super().__init__()
        self._items: list[_ItemT] = list(items)
        self._libraries = list(libraries)
        self._mode = mode
        self.epoch = epoch
        self._emitted_targets: set[str] = set()
        self.signals = DeletionSignals()

    def _iter_results(self) -> Iterable[_ResultT]:
        raise NotImplementedError

    def _record_of(self, result: _ResultT) -> _ItemT:
        raise NotImplementedError

    def _failed_result(self, item: _ItemT, exc: Exception) -> _ResultT:
        raise NotImplementedError

    def run(self) -> None:
        """Stream one result per target; finished always emits.

        Results come from the core iterator as each target is handled, so
        when the batch raises partway through, only targets that were not
        reported yet get a synthetic FAILED result; targets already deleted
        keep their DELETED result. Aliases resolving to a reported target
        are not reported again, matching the core functions' grouping.
        """
        try:
            for result in self._iter_results():
                self._emitted_targets.add(_target_key(self._record_of(result)))
                self.signals.result_ready.emit(result, self.epoch)
        except Exception as exc:
            _logger.error("%s failed: %s", self._log_label, exc)
            for item in self._items:
                key = _target_key(item)
                if key in self._emitted_targets:
                    continue
                self._emitted_targets.add(key)
                self.signals.result_ready.emit(self._failed_result(item, exc), self.epoch)
        finally:
            self.signals.finished.emit(self.epoch)


class DeletionWorker(_StreamingDeletionWorker[Prefix, DeletionResult]):
    """Runs iter_delete_prefixes and streams one event per target."""

    def __init__(
        self,
        prefixes: Sequence[Prefix],
        libraries: Sequence[Library],
        mode: DeleteMode,
        epoch: int,
    ) -> None:
        super().__init__(prefixes, libraries, mode, epoch)

    def _iter_results(self) -> Iterable[DeletionResult]:
        return iter_delete_prefixes(self._items, self._libraries, self._mode)

    def _record_of(self, result: DeletionResult) -> Prefix:
        return result.prefix

    def _failed_result(self, item: Prefix, exc: Exception) -> DeletionResult:
        return DeletionResult(
            prefix=item,
            mode=self._mode,
            status=DeletionStatus.FAILED,
            failure_kind=FailureKind.OS,
            error=str(exc),
        )


class ShaderDeletionWorker(_StreamingDeletionWorker[ShaderCache, ShaderDeletionResult]):
    """Runs iter_delete_shader_caches and streams one event per target."""

    _log_label = "shader cache deletion worker"

    def __init__(
        self,
        caches: Sequence[ShaderCache],
        libraries: Sequence[Library],
        mode: DeleteMode,
        epoch: int,
    ) -> None:
        super().__init__(caches, libraries, mode, epoch)

    def _iter_results(self) -> Iterable[ShaderDeletionResult]:
        return iter_delete_shader_caches(self._items, self._libraries, self._mode)

    def _record_of(self, result: ShaderDeletionResult) -> ShaderCache:
        return result.cache

    def _failed_result(self, item: ShaderCache, exc: Exception) -> ShaderDeletionResult:
        return ShaderDeletionResult(
            cache=item,
            mode=self._mode,
            status=DeletionStatus.FAILED,
            failure_kind=FailureKind.OS,
            error=str(exc),
        )


def _target_key(item: _HasPath) -> str:
    """Resolved target path, the unit the delete functions group and report by."""
    try:
        return str(item.path.expanduser().resolve(strict=False))
    except (OSError, RuntimeError):
        return str(item.path)


class OpenFolderSignals(QObject):
    finished = Signal(object)


class OpenFolderWorker(QRunnable):
    """Opens one folder off-thread; open_folder may block up to its timeout."""

    def __init__(self, path: Path) -> None:
        super().__init__()
        self._path = path
        self.signals = OpenFolderSignals()

    def run(self) -> None:
        result = OpenResult(path=self._path, status=OpenStatus.LAUNCH_FAILED)
        try:
            result = open_folder(self._path)
        except Exception as exc:
            _logger.error("open folder worker failed: %s", exc)
            result = OpenResult(
                path=self._path,
                status=OpenStatus.LAUNCH_FAILED,
                error=str(exc),
            )
        finally:
            self.signals.finished.emit(result)


class SizeSignals(QObject):
    sized = Signal(object, int)
    finished = Signal(int)


class SizeWorker(QRunnable):
    """Walks each item's directory and reports one (path, size, error) event per item.

    Items only need a path, so tools and shader caches share this worker.
    """

    def __init__(
        self,
        items: Sequence[_HasPath],
        epoch: int,
        is_stale: Callable[[], bool] | None = None,
    ) -> None:
        super().__init__()
        self._items = list(items)
        self.epoch = epoch
        self._is_stale = is_stale
        self.signals = SizeSignals()

    def run(self) -> None:
        try:
            for item in self._items:
                if self._is_stale is not None and self._is_stale():
                    break
                result = scan_prefix(item.path, should_stop=self._is_stale)
                if self._is_stale is not None and self._is_stale():
                    break
                self.signals.sized.emit(
                    (str(item.path), result.size_bytes, result.error), self.epoch
                )
        except Exception as exc:
            _logger.error("size worker failed: %s", exc)
        finally:
            self.signals.finished.emit(self.epoch)


# The Tools tab predates shader caches; keep its original name importable.
ToolSizeWorker = SizeWorker


class ToolDeletionSignals(QObject):
    result_ready = Signal(object, int)
    finished = Signal(int)


class ToolDeletionWorker(QRunnable):
    """Runs iter_delete_tools and streams one event per target.

    The usage mapping is reloaded here at run time instead of trusting a
    used set captured when the click handler ran, so a tool selected by a
    game between the click and this run is still detected. A failed
    reload fails the batch closed: nothing is deleted and every target is
    reported as rejected with MAPPING_UNAVAILABLE. This fail-closed rule
    also applies when the reloaded mapping shrank compared to the scan-time
    mapping, or when the set of contributing roots shrank, preventing a
    vanished config from silently unlocking tools. The finished signal
    always emits, including when the batch raises unexpectedly; each
    target not yet reported is then reported as a failed result so the
    window never stays in the deleting state and no target is double-listed.
    Results stream as each target is handled, so tools removed before the
    failure keep their DELETED result, and aliases of a reported target are
    not reported again.
    """

    def __init__(
        self,
        tools: Sequence[Tool],
        roots: Sequence[SteamRoot | Path],
        mode: DeleteMode,
        epoch: int,
        libraries: Sequence[Library] = (),
        scan_mapping: Mapping[int, str] | None = None,
        scan_contributing_roots: Collection[Any] | None = None,
    ) -> None:
        super().__init__()
        self._tools = list(tools)
        self._roots = list(roots)
        self._mode = mode
        self.epoch = epoch
        self._libraries = list(libraries)
        self._scan_mapping = dict(scan_mapping) if scan_mapping is not None else None
        self._scan_contributing_roots = (
            {
                Path(str(r.path if hasattr(r, "path") else r)).resolve(strict=False)
                for r in scan_contributing_roots
            }
            if scan_contributing_roots is not None
            else None
        )
        self._emitted_targets: set[str] = set()
        self.signals = ToolDeletionSignals()

    def run(self) -> None:
        try:
            self._run_batch()
        except Exception as exc:
            _logger.error("tool deletion batch failed: %s", exc)
            for tool in self._tools:
                if _target_key(tool) in self._emitted_targets:
                    continue
                self.signals.result_ready.emit(
                    ToolDeletionResult(
                        tool=tool,
                        mode=self._mode,
                        status=DeletionStatus.FAILED,
                        failure_kind=FailureKind.OS,
                        error=str(exc),
                    ),
                    self.epoch,
                )
                self._emitted_targets.add(_target_key(tool))
        finally:
            self.signals.finished.emit(self.epoch)

    def _run_batch(self) -> None:
        mapping, mapping_errors = load_tool_mapping(self._roots)
        shrunk = False
        if self._scan_mapping is not None and any(
            app_id not in mapping for app_id in self._scan_mapping
        ):
            shrunk = True
        if self._scan_contributing_roots is not None:
            current_roots = contributing_roots(self._roots)
            if not self._scan_contributing_roots.issubset(current_roots):
                shrunk = True
        if mapping_errors or shrunk:
            for tool in self._tools:
                if _target_key(tool) in self._emitted_targets:
                    continue
                self.signals.result_ready.emit(
                    ToolDeletionResult(
                        tool=tool,
                        mode=self._mode,
                        status=DeletionStatus.REJECTED,
                        reject_reason=RejectReason.MAPPING_UNAVAILABLE,
                    ),
                    self.epoch,
                )
                self._emitted_targets.add(_target_key(tool))
            return
        used_paths = set(used_by(self._tools, mapping))
        for result in iter_delete_tools(
            self._tools, self._roots, used_paths, self._mode, libraries=self._libraries
        ):
            self.signals.result_ready.emit(result, self.epoch)
            self._emitted_targets.add(_target_key(result.tool))
