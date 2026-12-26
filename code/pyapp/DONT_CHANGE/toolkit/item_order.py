"""Lists that the user can reorder."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


def complete_order(saved: Iterable[str], keys: Iterable[str]) -> list[str]:
    """Restore known entries in order and append any newly available entries."""
    keys = list(keys)
    return list(dict.fromkeys([*(key for key in saved if key in keys), *keys]))


def edit_item_order(
    parent: QWidget,
    title: str,
    labels: Mapping[str, str],
    order: Iterable[str],
    checked: Collection[str] | None = None,
) -> list[str] | None:
    """Return a reordered list of keys, or None if the dialog was cancelled.

    Parameters
    ----------
    parent
        Window that the dialog belongs to.
    title
        Title of the dialog.
    labels
        Text to show for each key.
    order
        The keys in their current order.
    checked
        Keys that are checked at first: the items get check boxes, and only the checked keys
        are returned. None: no check boxes.
    """
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.resize(420 if checked is not None else 340, 480)
    items = QListWidget()
    items.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
    for key in order:
        item = QListWidgetItem(labels[key], items)
        item.setData(Qt.ItemDataRole.UserRole, key)
        if checked is not None:
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked if key in checked else Qt.CheckState.Unchecked
            )
    items.setCurrentRow(0)
    layout = QVBoxLayout(dialog)
    layout.addWidget(
        QLabel(
            "Check the items to show and drag them to reorder."
            if checked is not None
            else "Drag items to reorder them."
        )
    )
    layout.addWidget(items)
    controls = QHBoxLayout()

    def move(offset: int) -> None:
        row = items.currentRow()
        target = row + offset
        if row >= 0 and 0 <= target < items.count():
            items.insertItem(target, items.takeItem(row))
            items.setCurrentRow(target)

    for text, offset in (("Move up", -1), ("Move down", 1)):
        button = QPushButton(text)
        button.clicked.connect(lambda _checked=False, offset=offset: move(offset))
        controls.addWidget(button)
    layout.addLayout(controls)
    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
    )
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    if dialog.exec() == QDialog.DialogCode.Accepted:
        return [
            items.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(items.count())
            if checked is None or items.item(i).checkState() == Qt.CheckState.Checked
        ]
    return None
