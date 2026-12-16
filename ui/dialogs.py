"""Confirmation dialogs for the deletion flow.

Each function builds its dialog, runs it modally, and returns a plain
value. Tests never execute dialogs; they assert on constructed content and
drive decisions by stubbing QDialog.exec at the class level.
"""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QLabel,
    QRadioButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core.deletion import (
    DeleteMode,
    DeletionResult,
    DeletionStatus,
    ShaderDeletionResult,
    ToolDeletionResult,
)
from core.models import Prefix, ScanStatus
from core.shaders import ShaderCache
from core.tools import Tool
from ui.sanitize import sanitize_display

MAX_LISTED_NAMES = 8


def selection_body(
    names: Sequence[str],
    total_text: str,
    unscanned_note: str | None,
    item_noun: str = "prefixes",
) -> str:
    """Shared body text for confirm_selection, exposed for content tests.

    The plural noun mirrors the prefixes tab wording on purpose; callers
    pass tools for the tools tab. Count-specific singular handling stays
    out to keep the dialog API stable.
    """
    listed = [sanitize_display(name) for name in names[:MAX_LISTED_NAMES]]
    overflow = len(names) - len(listed)
    lines = [f"The following {item_noun} will be removed:", ""]
    lines.extend(listed)
    if overflow > 0:
        lines.append(f"and {overflow} more")
    lines.extend(["", f"Total size: {total_text}"])
    if unscanned_note:
        lines.append(unscanned_note)
    lines.extend(["", "Proceed?"])
    return "\n".join(lines)


def confirm_selection(
    parent: QWidget | None,
    names: Sequence[str],
    total_text: str,
    unscanned_note: str | None,
    item_noun: str = "prefixes",
) -> bool:
    """First confirmation: what will be removed and how big it is."""
    dialog = QDialog(parent)
    dialog.setWindowTitle("Review selection")
    layout = QVBoxLayout(dialog)
    label = QLabel(selection_body(names, total_text, unscanned_note, item_noun))
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    layout.addWidget(label)
    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Yes | QDialogButtonBox.StandardButton.Cancel
    )
    buttons.button(QDialogButtonBox.StandardButton.Yes).setDefault(True)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    result = dialog.exec()
    return result == QDialog.DialogCode.Accepted


def _radio_mode(trash: QRadioButton, permanent: QRadioButton) -> DeleteMode:
    return DeleteMode.PERMANENT if permanent.isChecked() else DeleteMode.TRASH


_TRASH_NOTE = (
    "You can restore them from the trash. The disk space is freed once the trash is emptied."
)
_PERMANENT_NOTE = "This cannot be undone."


def confirm_final(
    parent: QWidget | None,
    count: int,
    size_text: str,
    item_noun: str = "prefix(es)",
) -> DeleteMode | None:
    """Second confirmation: the mode choice and what it means.

    The note under the choice follows the selected mode: trash can be
    restored and frees the space only once emptied, permanent cannot be
    undone. The compact plural mirrors the prefixes tab; the tools tab
    passes tool(s) through the same path.
    """
    dialog = QDialog(parent)
    dialog.setWindowTitle("Confirm deletion")
    layout = QVBoxLayout(dialog)
    summary = QLabel(
        f"{count} {item_noun} totaling {size_text} will be removed.\n"
        "Choose how they should be removed:"
    )
    summary.setTextFormat(Qt.TextFormat.PlainText)
    summary.setWordWrap(True)
    layout.addWidget(summary)
    trash_radio = QRadioButton("Move to trash (recommended)")
    permanent_radio = QRadioButton("Delete permanently")
    trash_radio.setChecked(True)
    layout.addWidget(trash_radio)
    layout.addWidget(permanent_radio)
    note = QLabel()
    note.setTextFormat(Qt.TextFormat.PlainText)
    note.setWordWrap(True)
    layout.addWidget(note)

    def update_note() -> None:
        note.setText(_TRASH_NOTE if trash_radio.isChecked() else _PERMANENT_NOTE)

    trash_radio.toggled.connect(update_note)
    update_note()
    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
    )
    buttons.button(QDialogButtonBox.StandardButton.Ok).setDefault(True)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return _radio_mode(trash_radio, permanent_radio)


AnyDeletionResult = DeletionResult | ToolDeletionResult | ShaderDeletionResult


def _result_header(result: AnyDeletionResult) -> str:
    if isinstance(result, DeletionResult):
        return sanitize_display(f"[{result.prefix.app_id}] {result.prefix.name}")
    if isinstance(result, ShaderDeletionResult):
        return sanitize_display(f"[{result.cache.app_id}] {result.cache.name} (shader cache)")
    return sanitize_display(result.tool.name)


def summary_body(results: Sequence[AnyDeletionResult]) -> str:
    """Shared body text for show_deletion_summary, exposed for content tests."""
    deleted = sum(1 for r in results if r.status is DeletionStatus.DELETED)
    problems = [r for r in results if r.status is not DeletionStatus.DELETED]
    lines = [
        f"Deletion finished: {deleted} of {len(results)} target(s) removed.",
    ]
    if problems:
        lines.append("")
        lines.append("Targets that were not removed:")
        for problem in problems:
            header = _result_header(problem)
            if problem.status is DeletionStatus.REJECTED:
                reason = problem.reject_reason.value if problem.reject_reason else "rejected"
                lines.append(f"  {header}: rejected ({reason})")
            else:
                kind = problem.failure_kind.value if problem.failure_kind else "failed"
                detail = sanitize_display(problem.error or "no details available")
                lines.append(f"  {header}: failed ({kind}): {detail}")
    return "\n".join(lines)


def show_deletion_summary(parent: QWidget | None, results: Sequence[AnyDeletionResult]) -> None:
    """Informational summary of one deletion batch; failures are listed."""
    dialog = QDialog(parent)
    dialog.setWindowTitle("Deletion summary")
    layout = QVBoxLayout(dialog)
    label = QLabel(summary_body(results))
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
    # A large batch can fail target by target (a library without a usable
    # trash, say). Scroll the list so the OK button never ends up off-screen.
    area = QScrollArea(dialog)
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setWidget(label)
    screen = parent.screen() if parent is not None else QGuiApplication.primaryScreen()
    available = screen.availableGeometry().height() if screen is not None else 800
    area.setMaximumHeight(max(200, int(available * 0.6)))
    area.setMinimumWidth(480)
    layout.addWidget(area)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
    buttons.accepted.connect(dialog.accept)
    layout.addWidget(buttons)
    dialog.exec()


def unscanned_note_for(prefixes: Sequence[Prefix]) -> str | None:
    """Note shown when any selected prefix has not been scanned yet."""
    unscanned = [p for p in prefixes if p.scan_status is not ScanStatus.SCANNED]
    if not unscanned:
        return None
    return "Some sizes have not been scanned yet; the total may be understated."


def tools_pending_note_for(
    tools: Sequence[Tool] | Sequence[ShaderCache],
    pending: set[str],
    failed: set[str] | None = None,
    noun: str = "tool",
) -> str | None:
    """Note shown when any selected item still awaits its size or failed to size."""
    paths = {str(tool.path) for tool in tools}
    if paths & (failed or set()):
        return (
            f"Some {noun} sizes could not be measured and count as 0; the total may be understated."
        )
    if paths & pending:
        return f"Some {noun} sizes have not been measured yet; the total may be understated."
    return None
