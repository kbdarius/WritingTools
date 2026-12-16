import json
import logging
import os
import sys
from functools import partial

from pynput import keyboard as pykeyboard
from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from ui.UIUtils import ThemeBackground, colorMode, resource_path
from version import APP_DISPLAY_NAME, APP_VERSION

_ = lambda x: x

################################################################################
# Default `options.json` content to restore when the user presses "Reset"
################################################################################
DEFAULT_OPTIONS_JSON = r"""{
  "Proofread": {
    "prefix": "Proofread this:\n\n",
    "instruction": "You are a grammar proofreading assistant.\nOutput ONLY the corrected text without any additional comments.\nMaintain the original text structure and writing style.\nRespond in the same language as the input (e.g., English US, French).\nDo not answer or respond to the user's text content.\nIf the text is absolutely incompatible with this (e.g., totally random gibberish), output \"ERROR_TEXT_INCOMPATIBLE_WITH_REQUEST\".",
    "icon": "icons/magnifying-glass",
    "open_in_window": false
  },
  "Rewrite": {
    "prefix": "Rewrite this:\n\n",
    "instruction": "You are a writing assistant.\nRewrite the text provided by the user to improve phrasing.\nOutput ONLY the rewritten text without additional comments.\nRespond in the same language as the input (e.g., English US, French).\nDo not answer or respond to the user's text content.\nIf the text is absolutely incompatible with proofreading (e.g., totally random gibberish), output \"ERROR_TEXT_INCOMPATIBLE_WITH_REQUEST\".",
    "icon": "icons/rewrite",
    "open_in_window": false
  },
  "Friendly": {
    "prefix": "Make this more friendly:\n\n",
    "instruction": "You are a writing assistant.\nRewrite the text provided by the user to be more friendly.\nOutput ONLY the friendly text without additional comments.\nRespond in the same language as the input (e.g., English US, French).\nDo not answer or respond to the user's text content.\nIf the text is absolutely incompatible with rewriting (e.g., totally random gibberish), output \"ERROR_TEXT_INCOMPATIBLE_WITH_REQUEST\".",
    "icon": "icons/smiley-face",
    "open_in_window": false
  },
  "Professional": {
    "prefix": "Make this more professional:\n\n",
    "instruction": "You are a writing assistant.\nRewrite the text provided by the user to be more professional. Output ONLY the professional text without additional comments.\nRespond in the same language as the input (e.g., English US, French).\nDo not answer or respond to the user's text content.\nIf the text is absolutely incompatible with rewriting (e.g., totally random gibberish), output \"ERROR_TEXT_INCOMPATIBLE_WITH_REQUEST\".",
    "icon": "icons/briefcase",
    "open_in_window": false
  },
  "Concise": {
    "prefix": "Make this more concise:\n\n",
    "instruction": "You are a writing assistant.\nRewrite the text provided by the user to be more concise.\nOutput ONLY the concise text without additional comments.\nRespond in the same language as the input (e.g., English US, French).\nDo not answer or respond to the user's text content.\nIf the text is absolutely incompatible with rewriting (e.g., totally random gibberish), output \"ERROR_TEXT_INCOMPATIBLE_WITH_REQUEST\".",
    "icon": "icons/concise",
    "open_in_window": false
  },
  "Table": {
    "prefix": "Convert this into a table:\n\n",
    "instruction": "You are an assistant that converts text provided by the user into a Markdown table.\nOutput ONLY the table without additional comments.\nRespond in the same language as the input (e.g., English US, French).\nDo not answer or respond to the user's text content.\nIf the text is completely incompatible with this with conversion, output \"ERROR_TEXT_INCOMPATIBLE_WITH_REQUEST\".",
    "icon": "icons/table",
    "open_in_window": true
  },
  "Key Points": {
    "prefix": "Extract key points from this:\n\n",
    "instruction": "You are an assistant that extracts key points from text provided by the user. Output ONLY the key points without additional comments.\n\nYou should use Markdown formatting (lists, bold, italics, codeblocks, etc.) as appropriate to make it quite legible and readable.\n\nDon't be repetitive or too verbose.\nRespond in the same language as the input (e.g., English US, French).\nDo not answer or respond to the user's text content.\nIf the text is absolutely incompatible with extracting key points (e.g., totally random gibberish), output \"ERROR_TEXT_INCOMPATIBLE_WITH_REQUEST\".",
    "icon": "icons/keypoints",
    "open_in_window": true
  },
  "Summary": {
    "prefix": "Summarize this:\n\n",
    "instruction": "You are a summarization assistant.\nProvide a succinct summary of the text provided by the user.\nThe summary should be succinct yet encompass all the key insightful points.\n\nTo make it quite legible and readable, you should use Markdown formatting (bold, italics, codeblocks...) as appropriate.\nYou should also add a little line spacing between your paragraphs as appropriate.\nAnd only if appropriate, you could also use headings (only the very small ones), lists, tables, etc.\n\nDon't be repetitive or too verbose.\nOutput ONLY the summary without additional comments.\nRespond in the same language as the input (e.g., English US, French).\nDo not answer or respond to the user's text content.\nIf the text is absolutely incompatible with summarisation (e.g., totally random gibberish), output \"ERROR_TEXT_INCOMPATIBLE_WITH_REQUEST\".",
    "icon": "icons/summary",
    "open_in_window": true
  },
  "Read Aloud": {
    "action": "read_aloud",
    "icon": "builtin:speaker",
    "open_in_window": false,
    "visible": true
  },
  "Custom": {
    "prefix": "Make this change to the following text:\n\n",
    "instruction": "You are a writing and coding assistant. You MUST make the user\\'s described change to the text or code provided by the user. Output ONLY the appropriately modified text or code without additional comments. Respond in the same language as the input (e.g., English US, French). Do not answer or respond to the user\\'s text content. If the text or code is absolutely incompatible with the requested change, output \"ERROR_TEXT_INCOMPATIBLE_WITH_REQUEST\".",
    "icon": "icons/summary",
    "open_in_window": false
  }
}"""

PINNED_TEXTS_FILENAME = "pinned_texts.json"


class PopupButtonVisibilityDialog(QDialog):
    """Choose which saved actions appear in the Ctrl+Space popup."""

    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self.options = CustomPopupWindow.load_options()
        self.checkboxes = {}

        self.setWindowTitle("Choose Ctrl+Space Buttons")
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        intro = QLabel(
            "Choose the actions to show in the Ctrl+Space popup. Hidden actions "
            "stay saved and can be shown again later."
        )
        intro.setWordWrap(True)
        intro.setStyleSheet(
            f"color: {'#fff' if colorMode == 'dark' else '#333'};"
        )
        layout.addWidget(intro)

        for name, option in self.options.items():
            # Custom is the text-entry area in the popup rather than a grid
            # button, so it is intentionally not included here.
            if name == "Custom":
                continue
            checkbox = QtWidgets.QCheckBox(name)
            checkbox.setChecked(option.get("visible", True))
            checkbox.setStyleSheet(
                f"color: {'#fff' if colorMode == 'dark' else '#333'}; "
                "font-size: 15px; padding: 4px;"
            )
            layout.addWidget(checkbox)
            self.checkboxes[name] = checkbox

        hint = QLabel("Tip: a hidden action's direct hotkey, if configured, still works.")
        hint.setWordWrap(True)
        hint.setStyleSheet(
            f"color: {'#bbb' if colorMode == 'dark' else '#555'}; font-size: 12px;"
        )
        layout.addWidget(hint)

        button_layout = QHBoxLayout()
        button_layout.addStretch()
        cancel_button = QPushButton("Cancel")
        save_button = QPushButton("Save")
        for button in (cancel_button, save_button):
            button.setStyleSheet(f"""
                QPushButton {{
                    background-color: {'#444' if colorMode == 'dark' else '#f0f0f0'};
                    color: {'#fff' if colorMode == 'dark' else '#000'};
                    border: 1px solid {'#666' if colorMode == 'dark' else '#ccc'};
                    border-radius: 5px;
                    padding: 8px 18px;
                }}
                QPushButton:hover {{
                    background-color: {'#555' if colorMode == 'dark' else '#e0e0e0'};
                }}
            """)
        cancel_button.clicked.connect(self.reject)
        save_button.clicked.connect(self.save)
        button_layout.addWidget(cancel_button)
        button_layout.addWidget(save_button)
        layout.addLayout(button_layout)

    def save(self):
        for name, checkbox in self.checkboxes.items():
            self.options[name]["visible"] = checkbox.isChecked()
        CustomPopupWindow.save_options(self.options)
        self.app.load_options()
        self.accept()


class PinnedTextEditorDialog(QDialog):
    """Edit one pinned text item and its optional display label."""

    def __init__(self, parent=None, entry=None, title="Pinned Text", categories=None):
        super().__init__(parent)
        entry = entry or {}
        self.setWindowTitle(title)
        self.setMinimumWidth(520)

        layout = QVBoxLayout(self)

        label_caption = QLabel("Label (optional):")
        label_caption.setStyleSheet(
            f"color: {'#fff' if colorMode == 'dark' else '#333'}; font-weight: bold;"
        )
        layout.addWidget(label_caption)
        self.label_input = QLineEdit(entry.get("label", ""))
        self.label_input.setPlaceholderText("Example: Company introduction")
        layout.addWidget(self.label_input)

        group_caption = QLabel("Category (optional):")
        group_caption.setStyleSheet(
            f"color: {'#fff' if colorMode == 'dark' else '#333'}; font-weight: bold;"
        )
        layout.addWidget(group_caption)
        self.group_input = QtWidgets.QComboBox()
        self.group_input.setEditable(True)
        self.group_input.setInsertPolicy(QtWidgets.QComboBox.InsertPolicy.NoInsert)
        self.group_input.setPlaceholderText("Choose a category or type a new one")
        self.group_input.addItem("", "")
        category_names = []
        for category in categories or []:
            category = str(category or "").strip()
            if category and category not in category_names:
                category_names.append(category)
        current_category = str(entry.get("group", "") or "").strip()
        if current_category and current_category not in category_names:
            category_names.append(current_category)
        self.group_input.addItems(category_names)
        if current_category:
            self.group_input.setCurrentText(current_category)
        else:
            self.group_input.setCurrentIndex(0)
        layout.addWidget(self.group_input)

        text_caption = QLabel("Text:")
        text_caption.setStyleSheet(
            f"color: {'#fff' if colorMode == 'dark' else '#333'}; font-weight: bold;"
        )
        layout.addWidget(text_caption)
        self.text_input = QPlainTextEdit()
        self.text_input.setPlainText(entry.get("text", ""))
        self.text_input.setMinimumHeight(180)
        layout.addWidget(self.text_input)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Cancel
            | QtWidgets.QDialogButtonBox.StandardButton.Save
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self):
        return (
            self.text_input.toPlainText(),
            self.label_input.text().strip(),
            self.group_input.currentText().strip(),
        )


class PinnedTextTreeWidget(QtWidgets.QTreeWidget):
    items_reordered = QtCore.Signal()

    def startDrag(self, supported_actions):
        selected = self.selectedItems()
        if len(selected) != 1 or not supported_actions & Qt.DropAction.MoveAction:
            return
        mime_data = self.mimeData(selected)
        if mime_data is None:
            return
        rect = self.visualItemRect(selected[0])
        drag = QtGui.QDrag(self)
        drag.setMimeData(mime_data)
        drag.setPixmap(self.viewport().grab(rect))
        drag.setHotSpot(self.viewport().mapFromGlobal(QtGui.QCursor.pos()) - rect.topLeft())
        # dropEvent already moves the actual item. The base implementation
        # would remove the current selection a second time after a MoveAction.
        drag.exec(Qt.DropAction.MoveAction, Qt.DropAction.MoveAction)

    @staticmethod
    def _is_category(item):
        return item is not None and item.data(0, Qt.ItemDataRole.UserRole + 1) is not None

    @staticmethod
    def _is_ancestor(ancestor, item):
        while item is not None:
            item = item.parent()
            if item is ancestor:
                return True
        return False

    def _remove_item(self, item):
        parent = item.parent()
        if parent is not None:
            parent.takeChild(parent.indexOfChild(item))
        else:
            self.takeTopLevelItem(self.indexOfTopLevelItem(item))

    def _insert_before_or_after(self, item, target, after):
        parent = target.parent()
        self._remove_item(item)
        if parent is None:
            index = self.indexOfTopLevelItem(target)
            self.insertTopLevelItem(index + (1 if after else 0), item)
        else:
            index = parent.indexOfChild(target)
            parent.insertChild(index + (1 if after else 0), item)

    def _drop_is_after(self, target, position):
        if position == QtWidgets.QAbstractItemView.DropIndicatorPosition.BelowItem:
            return True
        if position == QtWidgets.QAbstractItemView.DropIndicatorPosition.AboveItem:
            return False
        if target is None:
            return True
        return self.visualItemRect(target).center().y() < self._drop_y

    def dropEvent(self, event):
        selected = self.selectedItems()
        if len(selected) != 1:
            event.ignore()
            return

        dragged = selected[0]
        point = event.position().toPoint()
        target = self.itemAt(point)
        if target is dragged or self._is_ancestor(dragged, target):
            event.ignore()
            return

        self._drop_y = point.y()
        position = self.dropIndicatorPosition()
        dragged_category = self._is_category(dragged)

        if dragged_category:
            # Categories are always root rows, even when dropped over a child.
            anchor = target.parent() if target is not None and target.parent() else target
            if anchor is None:
                self._remove_item(dragged)
                self.addTopLevelItem(dragged)
            else:
                self._insert_before_or_after(
                    dragged,
                    anchor,
                    self._drop_is_after(anchor, position),
                )
        elif target is not None and self._is_category(target) and position == QtWidgets.QAbstractItemView.DropIndicatorPosition.OnItem:
            # Dropping a snippet directly on a category assigns that category.
            self._remove_item(dragged)
            target.addChild(dragged)
            target.setExpanded(True)
        else:
            # Dropping on a snippet reorders within its parent. Dropping on
            # empty space makes the snippet an ungrouped root item.
            if target is None:
                self._remove_item(dragged)
                self.addTopLevelItem(dragged)
            else:
                self._insert_before_or_after(
                    dragged,
                    target,
                    self._drop_is_after(target, position),
                )

        self.setCurrentItem(dragged)
        event.setDropAction(Qt.DropAction.MoveAction)
        event.accept()
        self.setState(QtWidgets.QAbstractItemView.State.NoState)
        self.viewport().update()
        self.items_reordered.emit()


class PinnedTextDialog(QDialog):
    """Local pinned text library that stays independent from Windows Win+V."""

    def __init__(self, popup, parent=None):
        super().__init__(parent or popup)
        self.popup = popup
        self.setWindowTitle("Pinned Text Library")
        self.setMinimumWidth(620)
        self.setMinimumHeight(380)

        self.entries = CustomPopupWindow.load_pinned_texts()

        layout = QVBoxLayout(self)
        intro = QLabel(
            "Save reusable text snippets here. This library stays in Writing Tools "
            "even if you remove the item from Windows clipboard history."
        )
        intro.setWordWrap(True)
        intro.setStyleSheet(
            f"color: {'#fff' if colorMode == 'dark' else '#333'}; font-size: 13px;"
        )
        layout.addWidget(intro)

        body = QHBoxLayout()
        self.list_widget = PinnedTextTreeWidget()
        self.list_widget.setHeaderHidden(True)
        self.list_widget.setDragEnabled(True)
        self.list_widget.setAcceptDrops(True)
        self.list_widget.setDropIndicatorShown(True)
        self.list_widget.setDragDropMode(QtWidgets.QAbstractItemView.DragDropMode.InternalMove)
        self.list_widget.setDefaultDropAction(QtCore.Qt.DropAction.MoveAction)
        self.list_widget.setDragDropOverwriteMode(False)
        self.list_widget.currentItemChanged.connect(self._update_preview)
        self.list_widget.itemDoubleClicked.connect(lambda _: self._edit_selected())
        self.list_widget.items_reordered.connect(self._save_tree_order)
        self.list_widget.setMinimumWidth(240)
        body.addWidget(self.list_widget, 1)

        right_panel = QVBoxLayout()
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setPlaceholderText("Select a pinned item to preview it here.")
        self.preview.setStyleSheet(f"""
            QPlainTextEdit {{
                padding: 8px;
                border: 1px solid {'#777' if colorMode == 'dark' else '#ccc'};
                border-radius: 8px;
                background-color: {'#333' if colorMode == 'dark' else 'white'};
                color: {'#fff' if colorMode == 'dark' else '#000'};
            }}
        """)
        right_panel.addWidget(self.preview, 1)

        stats_row = QHBoxLayout()
        self.status_label = QLabel("")
        self.status_label.setStyleSheet(
            f"color: {'#bbb' if colorMode == 'dark' else '#666'}; font-size: 12px;"
        )
        stats_row.addWidget(self.status_label, 1)
        right_panel.addLayout(stats_row)
        body.addLayout(right_panel, 2)
        layout.addLayout(body)

        action_row = QHBoxLayout()
        action_row.setSpacing(8)

        add_manual_button = QPushButton("Add")
        add_manual_button.clicked.connect(self._add_manual)
        action_row.addWidget(add_manual_button)

        edit_button = QPushButton("Edit")
        edit_button.clicked.connect(self._edit_selected)
        action_row.addWidget(edit_button)

        delete_button = QPushButton("Delete")
        delete_button.clicked.connect(self._delete_selected)
        action_row.addWidget(delete_button)

        export_button = QPushButton("Export")
        export_button.setToolTip("Export this pinned text library to another PC")
        export_button.clicked.connect(self._export_entries)
        action_row.addWidget(export_button)

        import_button = QPushButton("Import")
        import_button.setToolTip("Import pinned text entries from another PC")
        import_button.clicked.connect(self._import_entries)
        action_row.addWidget(import_button)

        close_button = QPushButton("Close")
        close_button.clicked.connect(self.accept)
        action_row.addWidget(close_button)
        layout.addLayout(action_row)

        self._refresh_list()

    def _refresh_list(self, select_index=0):
        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        groups = {}
        top_level_nodes = []
        for entry in self.entries:
            text = (entry.get("text") or "").strip()
            summary = " ".join(text.split())
            if len(summary) > 60:
                summary = summary[:60] + "..."
            label = (entry.get("label") or "").strip() or summary or "(blank)"
            item = QtWidgets.QTreeWidgetItem([label])
            item.setData(0, Qt.ItemDataRole.UserRole, entry)
            item.setFlags(
                QtCore.Qt.ItemFlag.ItemIsEnabled
                | QtCore.Qt.ItemFlag.ItemIsSelectable
                | QtCore.Qt.ItemFlag.ItemIsDragEnabled
            )
            group = str(entry.get("group") or "").strip()
            if group:
                if group not in groups:
                    group_item = QtWidgets.QTreeWidgetItem([group])
                    group_item.setData(0, Qt.ItemDataRole.UserRole + 1, group)
                    group_item.setFlags(
                        QtCore.Qt.ItemFlag.ItemIsEnabled
                        | QtCore.Qt.ItemFlag.ItemIsSelectable
                        | QtCore.Qt.ItemFlag.ItemIsDragEnabled
                        | QtCore.Qt.ItemFlag.ItemIsDropEnabled
                    )
                    groups[group] = group_item
                    top_level_nodes.append(group_item)
                groups[group].addChild(item)
            else:
                top_level_nodes.append(item)
        for node in top_level_nodes:
            self.list_widget.addTopLevelItem(node)
            if node.childCount():
                node.setExpanded(True)
        self.list_widget.blockSignals(False)

        if self.entries:
            self._select_entry(self.entries[min(select_index, len(self.entries) - 1)])
        else:
            self.preview.clear()
            self.status_label.setText("No pinned text saved yet.")

    def _selected_index(self):
        item = self.list_widget.currentItem()
        if item is None or item.parent() is None and item.childCount():
            return -1
        entry = item.data(0, Qt.ItemDataRole.UserRole)
        return next((i for i, candidate in enumerate(self.entries) if candidate == entry), -1)

    def _selected_entry(self):
        index = self._selected_index()
        if index < 0 or index >= len(self.entries):
            return None, None
        return index, self.entries[index]

    def _update_preview(self, item, _previous=None):
        if item is None or item.parent() is None and item.childCount():
            self.preview.clear()
            self.status_label.setText("Select an item to preview it.")
            return
        entry = item.data(0, Qt.ItemDataRole.UserRole)
        if not isinstance(entry, dict):
            return
        text = entry.get("text", "")
        self.preview.setPlainText(text)
        source = entry.get("source", "manual").capitalize()
        group = (entry.get("group") or "").strip()
        group_text = f" | Category: {group}" if group else ""
        self.status_label.setText(f"{len(text):,} characters | Source: {source}{group_text}")

    def _select_entry(self, entry):
        iterator = QtWidgets.QTreeWidgetItemIterator(self.list_widget)
        while iterator.value():
            item = iterator.value()
            if item.data(0, Qt.ItemDataRole.UserRole) == entry:
                self.list_widget.setCurrentItem(item)
                return
            iterator += 1

    def _save_tree_order(self):
        ordered = []
        for index in range(self.list_widget.topLevelItemCount()):
            parent = self.list_widget.topLevelItem(index)
            if parent.childCount():
                group = parent.data(0, Qt.ItemDataRole.UserRole + 1) or parent.text(0)
                for child_index in range(parent.childCount()):
                    entry = parent.child(child_index).data(0, Qt.ItemDataRole.UserRole)
                    if isinstance(entry, dict):
                        entry["group"] = group
                        ordered.append(entry)
            else:
                entry = parent.data(0, Qt.ItemDataRole.UserRole)
                if isinstance(entry, dict):
                    entry["group"] = ""
                    ordered.append(entry)
        if ordered:
            self.entries = ordered
            self._save()

    def _save(self):
        CustomPopupWindow.save_pinned_texts(self.entries)

    def _store_text(self, text, source, label="", group=""):
        text = (text or "").strip()
        if not text:
            QtWidgets.QMessageBox.information(self, "Pinned Text Library", "Nothing to add.")
            return

        existing_index = next(
            (i for i, entry in enumerate(self.entries) if (entry.get("text") or "").strip() == text),
            None,
        )
        if existing_index is not None:
            self.entries.pop(existing_index)

        self.entries.insert(0, {
            "text": text,
            "label": (label or "").strip(),
            "group": (group or "").strip(),
            "source": source,
            "created_at": QtCore.QDateTime.currentDateTimeUtc().toString(QtCore.Qt.DateFormat.ISODate),
        })
        self._save()
        self._refresh_list(0)

    def _add_current_clipboard(self):
        text = QtWidgets.QApplication.clipboard().text()
        self._edit_entry({"text": text, "source": "clipboard"}, source="clipboard")

    def _add_manual(self):
        self._edit_entry({"source": "manual"}, source="manual")

    def _edit_entry(self, entry, source=None, index=None):
        categories = []
        for candidate in self.entries:
            category = str(candidate.get("group") or "").strip()
            if category and category not in categories:
                categories.append(category)
        dialog = PinnedTextEditorDialog(
            self,
            entry,
            "Edit Pinned Text" if index is not None else "Add Pinned Text",
            categories=categories,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        text, label, group = dialog.values()
        text = text.strip()
        if not text:
            QtWidgets.QMessageBox.information(self, "Pinned Text Library", "Text cannot be blank.")
            return

        if index is None:
            self._store_text(text, source or entry.get("source", "manual"), label, group)
            return

        self.entries[index].update({"text": text, "label": label, "group": group})
        self._save()
        self._refresh_list(index)

    def _edit_selected(self):
        index, entry = self._selected_entry()
        if entry:
            self._edit_entry(entry.copy(), index=index)

    def _delete_selected(self):
        index, entry = self._selected_entry()
        if not entry:
            return
        del self.entries[index]
        self._save()
        self._refresh_list(min(index, len(self.entries) - 1))

    def _export_entries(self):
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Export pinned text", "pinned-texts.json", "JSON files (*.json)"
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(self.entries, handle, indent=2, ensure_ascii=False)
            QtWidgets.QMessageBox.information(self, "Pinned Text Library", "Pinned text exported successfully.")
        except OSError as exc:
            QtWidgets.QMessageBox.warning(self, "Export failed", str(exc))

    def _import_entries(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Import pinned text", "", "JSON files (*.json)"
        )
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as handle:
                imported = json.load(handle)
            if not isinstance(imported, list) or not all(isinstance(entry, dict) for entry in imported):
                raise ValueError("This file is not a valid pinned text export.")
            clean_entries = [
                entry for entry in imported
                if isinstance(entry.get("text"), str) and entry.get("text").strip()
            ]
            if not clean_entries:
                raise ValueError("The file does not contain any pinned text entries.")
            confirm = QtWidgets.QMessageBox.question(
                self,
                "Replace pinned text?",
                "Importing will replace the current pinned text list. Continue?",
                QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
                QtWidgets.QMessageBox.StandardButton.No,
            )
            if confirm != QtWidgets.QMessageBox.StandardButton.Yes:
                return
            self.entries = clean_entries
            self._save()
            self._refresh_list(0)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            QtWidgets.QMessageBox.warning(self, "Import failed", str(exc))


class ButtonEditDialog(QDialog):
    """
    Dialog for editing or creating a button's properties
    (name/title, system instruction, open_in_window, etc.).
    """
    def __init__(self, parent=None, button_data=None, title="Edit Button"):
        super().__init__(parent)
        self.button_data = button_data if button_data else {
            "prefix": "Make this change to the following text:\n\n",
            "instruction": "",
            "icon": "icons/magnifying-glass",
            "open_in_window": False
        }
        # The hotkey input is created in init_ui; tracked here so the
        # parent window can read it back from get_button_data().
        self.hotkey_input = None
        self.setWindowTitle(title)
        self.init_ui()
        
    def init_ui(self):
        layout = QVBoxLayout(self)
        
        # Name
        name_label = QLabel("Button Name:")
        name_label.setStyleSheet(f"color: {'#fff' if colorMode == 'dark' else '#333'}; font-weight: bold;")
        self.name_input = QLineEdit()
        self.name_input.setStyleSheet(f"""
            QLineEdit {{
                padding: 8px;
                border: 1px solid {'#777' if colorMode == 'dark' else '#ccc'};
                border-radius: 8px;
                background-color: {'#333' if colorMode == 'dark' else 'white'};
                color: {'#fff' if colorMode == 'dark' else '#000'};
            }}
        """)
        if "name" in self.button_data:
            self.name_input.setText(self.button_data["name"])
        layout.addWidget(name_label)
        layout.addWidget(self.name_input)
        
        # Instruction (changed to a multiline QPlainTextEdit)
        instruction_label = QLabel("What should your AI do with your selected text? (System Instruction)")
        instruction_label.setStyleSheet(f"color: {'#fff' if colorMode == 'dark' else '#333'}; font-weight: bold;")
        self.instruction_input = QPlainTextEdit()
        self.instruction_input.setStyleSheet(f"""
            QPlainTextEdit {{
                padding: 8px;
                border: 1px solid {'#777' if colorMode == 'dark' else '#ccc'};
                border-radius: 8px;
                background-color: {'#333' if colorMode == 'dark' else 'white'};
                color: {'#fff' if colorMode == 'dark' else '#000'};
            }}
        """)
        self.instruction_input.setPlainText(self.button_data.get("instruction", ""))
        self.instruction_input.setMinimumHeight(100)
        self.instruction_input.setPlaceholderText("""Examples:
    - Fix / improve / explain this code.
    - Make it funny.
    - Add emojis!
    - Roast this!
    - Translate to English.
    - Make the text title case.
    - If it's all caps, make it all small, and vice-versa.
    - Write a reply to this.
    - Analyse potential biases in this news article.""")
        layout.addWidget(instruction_label)
        layout.addWidget(self.instruction_input)
        
        # open_in_window
        display_label = QLabel("How should your AI response be shown?")
        display_label.setStyleSheet(f"color: {'#fff' if colorMode == 'dark' else '#333'}; font-weight: bold;")
        layout.addWidget(display_label)
        
        radio_layout = QHBoxLayout()
        self.replace_radio = QRadioButton("Replace the selected text")
        self.window_radio = QRadioButton("In a pop-up window (with follow-up support)")
        for r in (self.replace_radio, self.window_radio):
            r.setStyleSheet(f"color: {'#fff' if colorMode == 'dark' else '#333'};")
        
        self.replace_radio.setChecked(not self.button_data.get("open_in_window", False))
        self.window_radio.setChecked(self.button_data.get("open_in_window", False))

        radio_layout.addWidget(self.replace_radio)
        radio_layout.addWidget(self.window_radio)
        layout.addLayout(radio_layout)

        # Direct hotkey (optional). Lets the user fire this button from
        # anywhere without opening the popup first. Stored per-button in
        # options.json under a "hotkey" key; absent = no hotkey, which is
        # how every existing/legacy button starts.
        hotkey_label = QLabel("Direct hotkey (optional):")
        hotkey_label.setStyleSheet(f"color: {'#fff' if colorMode == 'dark' else '#333'}; font-weight: bold;")
        layout.addWidget(hotkey_label)

        self.hotkey_input = QLineEdit()
        self.hotkey_input.setStyleSheet(f"""
            QLineEdit {{
                padding: 8px;
                border: 1px solid {'#777' if colorMode == 'dark' else '#ccc'};
                border-radius: 8px;
                background-color: {'#333' if colorMode == 'dark' else 'white'};
                color: {'#fff' if colorMode == 'dark' else '#000'};
            }}
        """)
        self.hotkey_input.setPlaceholderText("e.g. ctrl+j  (leave blank for none)")
        self.hotkey_input.setText(self.button_data.get("hotkey", ""))
        layout.addWidget(self.hotkey_input)

        hotkey_hint = QLabel(
            "Press this combination from anywhere to run this button "
            "directly, skipping the popup.\nUse '+' between keys, e.g. "
            "ctrl+j or ctrl+shift+p."
        )
        hotkey_hint.setStyleSheet(
            f"color: {'#bbb' if colorMode == 'dark' else '#555'}; font-size: 12px;"
        )
        hotkey_hint.setWordWrap(True)
        layout.addWidget(hotkey_hint)

        # OK & Cancel
        btn_layout = QHBoxLayout()
        ok_button = QPushButton("OK")
        cancel_button = QPushButton("Cancel")
        for btn in (ok_button, cancel_button):
            btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: {'#444' if colorMode == 'dark' else '#f0f0f0'};
                    color: {'#fff' if colorMode == 'dark' else '#000'};
                    border: 1px solid {'#666' if colorMode == 'dark' else '#ccc'};
                    border-radius: 5px;
                    padding: 8px;
                    min-width: 100px;
                }}
                QPushButton:hover {{
                    background-color: {'#555' if colorMode == 'dark' else '#e0e0e0'};
                }}
            """)
        btn_layout.addWidget(ok_button)
        btn_layout.addWidget(cancel_button)
        layout.addLayout(btn_layout)
        
        ok_button.clicked.connect(self.accept)
        cancel_button.clicked.connect(self.reject)
        
        self.setStyleSheet(f"""
            QDialog {{
                background-color: {'#222' if colorMode == 'dark' else '#f5f5f5'};
                border-radius: 10px;
            }}
        """)

    def get_button_data(self):
        data = {
            "name": self.name_input.text(),
            "prefix": "Make this change to the following text:\n\n",
            # Retrieve multiline text
            "instruction": self.instruction_input.toPlainText(),
            "icon": "icons/custom",
            "open_in_window": self.window_radio.isChecked()
        }
        # Only include `hotkey` if the user actually typed one. Old
        # configs and buttons-without-hotkeys stay shaped exactly as
        # before — no empty-string clutter in options.json.
        hotkey = self.hotkey_input.text().strip().lower() if self.hotkey_input else ""
        if hotkey:
            data["hotkey"] = hotkey
        return data

class DraggableButton(QtWidgets.QPushButton):
    def __init__(self, parent_popup, key, text):
        super().__init__(text, parent_popup)
        self.popup = parent_popup
        self.key = key
        self.drag_start_position = None
        self.setAcceptDrops(True)
        self.icon_container = None

        # Enable mouse tracking and hover events, and styled background
        self.setMouseTracking(True)
        self.setAttribute(QtCore.Qt.WA_Hover, True)
        self.setAttribute(QtCore.Qt.WA_StyledBackground, True)

        # Use a dynamic property "hover" (default False)
        self.setProperty("hover", False)

        # Set fixed size (adjust as needed)
        self.setFixedSize(36, 34)

        # Define base style using the dynamic property instead of the :hover pseudo-class
        self.base_style = f"""
            QPushButton {{
                background-color: {"#444" if colorMode=="dark" else "white"};
                border: 1px solid {"#666" if colorMode=="dark" else "#ccc"};
                border-radius: 8px;
                padding: 6px 8px;
                font-size: 12px;
                text-align: center;
                color: {"#fff" if colorMode=="dark" else "#000"};
            }}
            QPushButton[hover="true"] {{
                background-color: {"#555" if colorMode=="dark" else "#f0f0f0"};
            }}
        """
        self.setStyleSheet(self.base_style)
        logging.debug("DraggableButton initialized")

    def enterEvent(self, event):
        # Only update the hover property if NOT in edit mode.
        if not self.popup.edit_mode:
            self.setProperty("hover", True)
            self.style().unpolish(self)
            self.style().polish(self)
        super().enterEvent(event)

    def leaveEvent(self, event):
        if not self.popup.edit_mode:
            self.setProperty("hover", False)
            self.style().unpolish(self)
            self.style().polish(self)
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            if self.popup.edit_mode:
                self.drag_start_position = event.pos()
                event.accept()
                return
        super().mousePressEvent(event)
            
    def mouseMoveEvent(self, event):
        if not (event.buttons() & QtCore.Qt.LeftButton) or not self.drag_start_position:
            return

        distance = (event.pos() - self.drag_start_position).manhattanLength()
        if distance < QtWidgets.QApplication.startDragDistance():
            return

        if self.popup.edit_mode:
            drag = QtGui.QDrag(self)
            mime_data = QtCore.QMimeData()
            idx = self.popup.button_widgets.index(self)
            mime_data.setData("application/x-button-index", str(idx).encode())
            drag.setMimeData(mime_data)

            pixmap = self.grab()
            drag.setPixmap(pixmap)
            drag.setHotSpot(event.pos())

            self.drag_start_position = None
            drop_action = drag.exec_(QtCore.Qt.MoveAction)
            logging.debug(f"Drag completed with action: {drop_action}")

    def dragEnterEvent(self, event):
        if self.popup.edit_mode and event.mimeData().hasFormat("application/x-button-index"):
            event.acceptProposedAction()
            self.setStyleSheet(self.base_style + """
                QPushButton {
                    border: 2px dashed #666;
                }
            """)
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self.setStyleSheet(self.base_style)
        event.accept()

    def dropEvent(self, event):
        if not self.popup.edit_mode or not event.mimeData().hasFormat("application/x-button-index"):
            event.ignore()
            return

        source_idx = int(event.mimeData().data("application/x-button-index").data().decode())
        target_idx = self.popup.button_widgets.index(self)

        if source_idx != target_idx:
            bw = self.popup.button_widgets
            bw[source_idx], bw[target_idx] = bw[target_idx], bw[source_idx]
            self.popup.rebuild_grid_layout()
            self.popup.update_json_from_grid()

        self.setStyleSheet(self.base_style)
        event.setDropAction(QtCore.Qt.MoveAction)
        event.acceptProposedAction()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.icon_container:
            self.icon_container.setGeometry(0, 0, self.width(), self.height())

class CustomPopupWindow(QtWidgets.QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.edit_mode = False

        self.drag_label = None
        self.edit_button = None
        self.reset_button = None
        self.close_button = None
        self.list_button = None
        self.custom_input = None
        self.input_area = None
        self.has_custom_prompt = False
        self.buttons_host = None
        self.add_button = None
        
        self.button_widgets = []

        logging.debug('Initializing CustomPopupWindow')
        self.init_ui()

    def init_ui(self):
        logging.debug('Setting up CustomPopupWindow UI')
        self.setWindowFlags(QtCore.Qt.WindowStaysOnTopHint | QtCore.Qt.FramelessWindowHint)
        self.setAttribute(QtCore.Qt.WA_TranslucentBackground)
        self.setStyleSheet("QWidget#popupShell { background: transparent; }")
        self.setObjectName("popupShell")
        self.setWindowTitle(APP_DISPLAY_NAME)
        self._drag_active = False
        self._drag_offset = QtCore.QPoint()
        
        main_layout = QtWidgets.QVBoxLayout(self)
        main_layout.setContentsMargins(0,0,0,0)
        
        self.background = ThemeBackground(
            self, 
            self.app.config.get('theme','gradient'),
            is_popup=True,
            border_radius=10
        )
        main_layout.addWidget(self.background)
        
        content_layout = QtWidgets.QVBoxLayout(self.background)
        # Margin Control
        content_layout.setContentsMargins(8, 4, 8, 8)
        content_layout.setSpacing(6)
        
        # TOP BAR LAYOUT & STYLE
        top_bar = QHBoxLayout()
        top_bar.setContentsMargins(0, 0, 0, 0)
        top_bar.setSpacing(4)

        # The "Edit"/"Done" button (left), same exact size as close button
        self.edit_button = QPushButton()
        pencil_icon = resource_path(
            'icons',
            'pencil' + ('_dark' if colorMode=='dark' else '_light') + '.png'
        )
        if os.path.exists(pencil_icon):
            self.edit_button.setIcon(QtGui.QIcon(pencil_icon))
        # Reduced size to keep the popup compact.
        self.edit_button.setAccessibleName(_("Edit popup buttons"))
        self.edit_button.setFixedSize(28, 28)
        self.edit_button.setStyleSheet(f"""
            QPushButton {{
                background-color: {'#263343' if colorMode=='dark' else '#f7f9fc'};
                color: {'#ffffff' if colorMode=='dark' else '#172b4d'};
                border: 1px solid {'#8292a6' if colorMode=='dark' else '#596b80'};
                border-radius: 6px;
                padding: 0px;
                margin-top: 1px;
            }}
            QPushButton:hover {{
                background-color: {'#3a4c61' if colorMode=='dark' else '#e5edf7'};
            }}
            QPushButton:focus {{ border: 2px solid {'#f4d35e' if colorMode=='dark' else '#17437b'}; }}
            QPushButton:pressed {{ background-color: {'#18222e' if colorMode=='dark' else '#d5e2f1'}; }}
        """)
        self.edit_button.setToolTip(_("Edit popup buttons or manage pinned text"))
        self.edit_button.clicked.connect(self.show_pencil_menu)
        top_bar.addWidget(self.edit_button, 0, Qt.AlignLeft)

        self.list_button = QPushButton()
        list_icon = resource_path(
            'icons',
            'list' + ('_dark' if colorMode == 'dark' else '_light') + '.png'
        )
        if os.path.exists(list_icon):
            self.list_button.setIcon(QtGui.QIcon(list_icon))
        self.list_button.setAccessibleName(_("Choose pinned text to paste"))
        self.list_button.setFixedSize(28, 28)
        self.list_button.setStyleSheet(f"""
            QPushButton {{
                background-color: {'#263343' if colorMode=='dark' else '#f7f9fc'};
                color: {'#ffffff' if colorMode=='dark' else '#172b4d'};
                border: 1px solid {'#8292a6' if colorMode=='dark' else '#596b80'};
                border-radius: 6px;
                padding: 0px;
            }}
            QPushButton:hover {{
                background-color: {'#3a4c61' if colorMode=='dark' else '#e5edf7'};
            }}
            QPushButton:focus {{ border: 2px solid {'#f4d35e' if colorMode=='dark' else '#17437b'}; }}
        """)
        self.list_button.setToolTip(_("Choose pinned text to paste"))
        self.list_button.clicked.connect(self.show_pinned_text_picker)
        top_bar.addWidget(self.list_button, 0, Qt.AlignLeft)

        # The label "Drag to rearrange" (BOLD as requested)
        self.drag_label = QLabel("Drag to rearrange")
        self.drag_label.setStyleSheet(f"""
            color: {'#fff' if colorMode=='dark' else '#172b4d'};
            background-color: {'#263343' if colorMode=='dark' else '#f7f9fc'};
            border: 1px solid {'#8292a6' if colorMode=='dark' else '#596b80'};
            border-radius: 5px;
            font-size: 11px;
            font-weight: bold; /* <--- BOLD TEXT */
        """)
        self.drag_label.setAlignment(Qt.AlignCenter)
        self.drag_label.hide()
        # Do not let the hidden drag label consume toolbar space in normal mode.
        top_bar.addWidget(self.drag_label, 0, Qt.AlignVCenter | Qt.AlignHCenter)

        version_label = QLabel(f"v{APP_VERSION}")
        version_label.setStyleSheet(f"""
            color: {'#ffffff' if colorMode=='dark' else '#172b4d'};
            background-color: {'#263343' if colorMode=='dark' else '#f7f9fc'};
            border: 1px solid {'#8292a6' if colorMode=='dark' else '#596b80'};
            border-radius: 4px;
            font-size: 9px;
            font-weight: bold;
            padding-top: 1px;
            padding-right: 4px;
        """)
        version_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        top_bar.addWidget(version_label, 0, Qt.AlignVCenter | Qt.AlignRight)

        # The "Reset" button (edit-mode only).
        self.reset_button = QPushButton()
        reset_icon_path = resource_path(
            'icons',
            'restore' + ('_dark' if colorMode=='dark' else '_light') + '.png'
        )
        if os.path.exists(reset_icon_path):
            self.reset_button.setIcon(QtGui.QIcon(reset_icon_path))
        self.reset_button.setText("")
        self.reset_button.setAccessibleName(_("Reset popup buttons to defaults"))
        self.reset_button.setFixedSize(28, 28)
        self.reset_button.setStyleSheet(f"""
            QPushButton {{
                background-color: {'#263343' if colorMode=='dark' else '#f7f9fc'};
                color: {'#ffffff' if colorMode=='dark' else '#172b4d'};
                border: 1px solid {'#8292a6' if colorMode=='dark' else '#596b80'};
                border-radius: 6px;
                padding: 0px;
            }}
            QPushButton:hover {{
                background-color: {'#3a4c61' if colorMode=='dark' else '#e5edf7'};
            }}
            QPushButton:focus {{ border: 2px solid {'#f4d35e' if colorMode=='dark' else '#17437b'}; }}
        """)
        self.reset_button.clicked.connect(self.on_reset_clicked)
        self.reset_button.hide()
        top_bar.addWidget(self.reset_button, 0, Qt.AlignRight)

        # Close button block:
        self.close_button = QPushButton("×")
        self.close_button.setAccessibleName(_("Close popup"))
        self.close_button.setFixedSize(28, 28)
        self.close_button.setStyleSheet(f"""
            QPushButton {{
                background-color: {'#263343' if colorMode=='dark' else '#f7f9fc'};
                color: {'#ffffff' if colorMode=='dark' else '#172b4d'};
                font-size: 18px;
                font-weight: bold; /* bold text */
                border: 1px solid {'#8292a6' if colorMode=='dark' else '#596b80'};
                border-radius: 6px;
                padding: 0px;
            }}
            QPushButton:hover {{
                background-color: {'#3a4c61' if colorMode=='dark' else '#e5edf7'};
            }}
            QPushButton:focus {{ border: 2px solid {'#f4d35e' if colorMode=='dark' else '#17437b'}; }}
        """)
        self.close_button.clicked.connect(self.close)
        top_bar.addStretch(1)
        top_bar.addWidget(self.close_button, 0, Qt.AlignRight)
        self.toolbar_layout = top_bar
        content_layout.addLayout(top_bar)

        
        # Input area (hidden in edit mode)
        self.input_area = QWidget()
        self.has_custom_prompt = bool(self.app.config.get("show_custom_prompt_box", False)) and "Custom" in self.load_options()
        input_layout = QHBoxLayout(self.input_area)
        input_layout.setContentsMargins(0,0,0,0)
        input_layout.setSpacing(6)
        
        self.custom_input = QLineEdit()
        self.custom_input.setPlaceholderText(_("Describe your change..."))
        self.custom_input.setStyleSheet(f"""
            QLineEdit {{
                padding: 6px 8px;
                border: 1px solid {'#777' if colorMode=='dark' else '#ccc'};
                border-radius: 8px;
                background-color: {'#333' if colorMode=='dark' else 'white'};
                color: {'#fff' if colorMode=='dark' else '#000'};
            }}
        """)
        self.custom_input.setFixedHeight(30)
        self.custom_input.returnPressed.connect(self.on_custom_change)
        input_layout.addWidget(self.custom_input)
        
        send_btn = QPushButton()
        send_icon = resource_path(
            'icons',
            'send' + ('_dark' if colorMode=='dark' else '_light') + '.png'
        )
        if os.path.exists(send_icon):
            send_btn.setIcon(QtGui.QIcon(send_icon))
        send_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {'#2e7d32' if colorMode=='dark' else '#4CAF50'};
                border: none;
                border-radius: 8px;
                padding: 4px;
            }}
            QPushButton:hover {{
                background-color: {'#1b5e20' if colorMode=='dark' else '#45a049'};
            }}
        """)
        send_btn.setFixedSize(30, 30)
        send_btn.clicked.connect(self.on_custom_change)
        input_layout.addWidget(send_btn)
        
        content_layout.addWidget(self.input_area)
        self.input_area.setVisible(self.has_custom_prompt)

        self.build_buttons_list()
        self.rebuild_grid_layout(self.toolbar_layout)
        self.adjustSize()

        # show update notice if applicable
        if self.app.config.get("update_available", False):
            update_label = QLabel()
            update_label.setOpenExternalLinks(True)
            update_label.setText('<a href="https://github.com/theJayTea/WritingTools/releases" style="color:rgb(255, 0, 0); text-decoration: underline; font-weight: bold;">There\'s an update! :D Download now.</a>')
            update_label.setStyleSheet("margin-top: 10px;")
            update_label.setWordWrap(True)
            content_layout.addWidget(update_label, alignment=QtCore.Qt.AlignCenter)
        
        logging.debug('CustomPopupWindow UI setup complete')
        self.installEventFilter(self)
        if self.has_custom_prompt:
            QtCore.QTimer.singleShot(250, lambda: self.custom_input.setFocus())

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            pos = event.position().toPoint()
            child = self.childAt(pos)
            if child is None or child is self.background:
                self._drag_active = True
                self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_active and (event.buttons() & QtCore.Qt.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            self._drag_active = False
        super().mouseReleaseEvent(event)

    @staticmethod
    def load_options():
        options_path = os.path.join(os.path.dirname(sys.argv[0]), 'options.json')
        if os.path.exists(options_path):
            with open(options_path, 'r') as f:
                data = json.load(f)
                logging.debug('Options loaded successfully')
        else:
            logging.debug('Options file not found')

        return data

    @staticmethod
    def save_options(options):
        options_path = os.path.join(os.path.dirname(sys.argv[0]), 'options.json')
        with open(options_path, 'w') as f:
            json.dump(options, f, indent=2)

    def build_buttons_list(self):
        """
        Reads options.json, creates DraggableButton for each (except "Custom"),
        storing them in self.button_widgets in the same order as the JSON file.
        """
        self.button_widgets.clear()
        data = self.load_options()

        for k,v in data.items():
            if k == "Custom" or not v.get("visible", True):
                continue
            b = DraggableButton(self, k, k)
            b.setText("")
            b.setIconSize(QtCore.QSize(18, 18))
            b.setToolTip(k)
            if v.get("icon") == "builtin:speaker":
                b.setIcon(self.style().standardIcon(
                    QtWidgets.QStyle.StandardPixmap.SP_MediaVolume
                ))
            else:
                icon_path = resource_path(
                    v["icon"] + ('_dark' if colorMode=='dark' else '_light') + '.png'
                )
                if os.path.exists(icon_path):
                    b.setIcon(QtGui.QIcon(icon_path))

            # Tooltip surfaces the direct hotkey (if any) for discoverability.
            # Buttons without a hotkey get no tooltip — keeps things uncluttered.
            hotkey = (v.get("hotkey") or "").strip()
            if hotkey:
                b.setToolTip(f"{k} (Direct hotkey: {hotkey})")
            elif v.get("action") == "read_aloud":
                b.setToolTip("Read the selected text locally with Sarah")

            if not self.edit_mode:
                b.clicked.connect(partial(self.on_generic_instruction, k))
            self.button_widgets.append(b)

    def rebuild_grid_layout(self, parent_layout=None):
        """Rebuild the compact horizontal button row and edit controls."""
        if not parent_layout:
            parent_layout = self.background.layout()

        if self.buttons_host is not None:
            parent_layout.removeWidget(self.buttons_host)
            self.buttons_host.deleteLater()
            self.buttons_host = None

        if self.add_button is not None:
            parent_layout.removeWidget(self.add_button)
            self.add_button.deleteLater()
            self.add_button = None

        self.buttons_host = QWidget()
        self.buttons_host.setStyleSheet("background: transparent;")
        row_layout = QHBoxLayout(self.buttons_host)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(4)

        # Add buttons in a single compact row.
        for b in self.button_widgets:
            b.setFixedSize(36, 34)
            row_layout.addWidget(b)

        if not self.edit_mode:
            copy_button = QtWidgets.QToolButton()
            copy_icon = resource_path(
                'icons',
                'copy' + ('_dark' if colorMode == 'dark' else '_light') + '.png'
            )
            if os.path.exists(copy_icon):
                copy_button.setIcon(QtGui.QIcon(copy_icon))
            copy_button.setIconSize(QtCore.QSize(18, 18))
            copy_button.setToolTip(_("Copy selected text"))
            copy_button.setAccessibleName(_("Copy selected text"))
            copy_button.setFixedSize(30, 30)
            copy_button.setStyleSheet(f"""
                QToolButton {{
                    background-color: {'#263343' if colorMode=='dark' else '#f7f9fc'};
                    color: {'#ffffff' if colorMode=='dark' else '#172b4d'};
                    border: 1px solid {'#8292a6' if colorMode=='dark' else '#596b80'};
                    border-radius: 6px; padding: 3px;
                }}
                QToolButton:hover {{ background-color: {'#3a4c61' if colorMode=='dark' else '#e5edf7'}; }}
                QToolButton:focus {{ border: 2px solid {'#f4d35e' if colorMode=='dark' else '#17437b'}; }}
            """)
            copy_button.clicked.connect(lambda: self.copy_selected_text(copy_button))
            row_layout.addWidget(copy_button)

        parent_layout.addWidget(self.buttons_host, alignment=Qt.AlignLeft)
        
        # Add New button (only in edit mode)
        if self.edit_mode:
            self.add_button = QPushButton("+ Add New")
            self.add_button.setStyleSheet(f"""
                QPushButton {{
                    background-color: {'#333' if colorMode=='dark' else '#e0e0e0'};
                    border: 1px solid {'#666' if colorMode=='dark' else '#ccc'};
                    border-radius: 8px;
                    padding: 8px;
                    font-size: 14px;
                    text-align: center;
                    color: {'#fff' if colorMode=='dark' else '#000'};
                    margin-top: 6px;
                }}
                QPushButton:hover {{
                    background-color: {'#444' if colorMode=='dark' else '#d0d0d0'};
                }}
            """)
            self.add_button.clicked.connect(self.add_new_button_clicked)
            parent_layout.addWidget(self.add_button, alignment=Qt.AlignLeft)

        self.adjustSize()

    def copy_selected_text(self, button=None):
        holder = getattr(self.app, "current_text_holder", None)
        text = getattr(holder, "text", "") if holder else ""
        if text:
            QtWidgets.QApplication.clipboard().setText(text)
            if button is not None:
                button.setIconSize(QtCore.QSize(28, 28))
                button.setToolTip(_("Copied"))
                QtCore.QTimer.singleShot(180, lambda: button.setIconSize(QtCore.QSize(20, 20)))
                QtCore.QTimer.singleShot(1200, lambda: button.setToolTip(_("Copy selected text")))

    def add_edit_delete_icons(self, btn):
        """Add edit/delete icons as overlays with proper spacing."""
        if hasattr(btn, 'icon_container') and btn.icon_container:
            btn.icon_container.deleteLater()

        # Read Aloud is a built-in local action rather than an editable AI
        # prompt. It can still be dragged or hidden from Settings.
        option = self.load_options().get(btn.key, {})
        if option.get("action") == "read_aloud":
            btn.icon_container = None
            return
        
        btn.icon_container = QtWidgets.QWidget(btn)
        btn.icon_container.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, False)
        
        btn.icon_container.setGeometry(0, 0, btn.width(), btn.height())
        
        circle_style = f"""
            QPushButton {{
                background-color: {'#666' if colorMode=='dark' else '#999'};
                border-radius: 10px;
                min-width: 16px;
                min-height: 16px;
                max-width: 16px;
                max-height: 16px;
                padding: 1px;
                margin: 0px;
            }}
            QPushButton:hover {{
                background-color: {'#888' if colorMode=='dark' else '#bbb'};
            }}
        """
        
        # Create edit icon (top-left)
        edit_btn = QPushButton(btn.icon_container)
        edit_btn.setGeometry(3, 3, 16, 16)
        pencil_icon = os.path.join(os.path.dirname(sys.argv[0]),
                        'icons', 'pencil' + ('_dark' if colorMode=='dark' else '_light') + '.png')
        if os.path.exists(pencil_icon):
            edit_btn.setIcon(QtGui.QIcon(pencil_icon))
        edit_btn.setStyleSheet(circle_style)
        edit_btn.clicked.connect(partial(self.edit_button_clicked, btn))
        edit_btn.show()
        
        # Create delete icon (top-right)
        delete_btn = QPushButton(btn.icon_container)
        delete_btn.setGeometry(btn.width() - 23, 3, 16, 16)
        del_icon = os.path.join(os.path.dirname(sys.argv[0]),
                                'icons', 'cross' + ('_dark' if colorMode=='dark' else '_light') + '.png')
        if os.path.exists(del_icon):
            delete_btn.setIcon(QtGui.QIcon(del_icon))
        delete_btn.setStyleSheet(circle_style)
        delete_btn.clicked.connect(partial(self.delete_button_clicked, btn))
        delete_btn.show()
        
        btn.icon_container.raise_()
        btn.icon_container.show()

    def toggle_edit_mode(self):
        """Toggle edit mode with improved button labels and state handling."""
        self.edit_mode = not self.edit_mode
        logging.debug(f'Edit mode toggled: {self.edit_mode}')

        if self.edit_mode:
            # Switch to edit mode:
            icon_name = "check"
            # No text, just the check icon, a bit bigger:
            self.edit_button.setText("")
            self.edit_button.setFixedSize(36, 36)
            self.edit_button.setStyleSheet(f"""
                QPushButton {{
                    background-color: transparent;
                    border: none;
                    border-radius: 6px;
                    padding: 0px;
                }}
                QPushButton:hover {{
                    background-color: {'#333' if colorMode=='dark' else '#ebebeb'};
                }}
            """)
            # Hide close, show reset button & drag label
            self.close_button.hide()
            self.reset_button.show()
            self.drag_label.show()

        else:
            # Switch back to normal (non-edit) mode:
            icon_name = "pencil"
            self.edit_button.setText("")
            self.edit_button.setFixedSize(22, 22)  # Return to normal size
            # Show close, hide reset & drag label
            self.close_button.show()
            self.reset_button.hide()
            self.drag_label.hide()

            # Apply edits immediately. The old implementation opened an
            # unparented modal message box and quit the whole application.
            # Because this popup is frameless and always-on-top, that dialog
            # could be hidden behind it and make the visible window appear
            # frozen. Reloading options and hotkeys in place needs no restart.
            self.app.load_options()
            self.app.register_hotkey()


        # Update the edit button icon now that icon_name is defined
        icon_path = os.path.join(
            os.path.dirname(sys.argv[0]),
            'icons',
            f"{icon_name}_{'dark' if colorMode=='dark' else 'light'}.png"
        )
        if os.path.exists(icon_path):
            self.edit_button.setIcon(QtGui.QIcon(icon_path))

        # Toggle the main input area
        self.input_area.setVisible(not self.edit_mode and self.has_custom_prompt)

        # Update button overlays
        for btn in self.button_widgets:
            try:
                btn.clicked.disconnect()
            except:
                pass

            if not self.edit_mode:
                btn.clicked.connect(partial(self.on_generic_instruction, btn.key))
                if hasattr(btn, 'icon_container') and btn.icon_container:
                    btn.icon_container.deleteLater()
                    btn.icon_container = None
            else:
                self.add_edit_delete_icons(btn)

            btn.setStyleSheet(btn.base_style)

        # Rebuild grid layout
        self.rebuild_grid_layout(self.toolbar_layout)
        self.adjustSize()

    def show_pinned_text_library(self):
        self.app.show_settings(settings_tab="pinned_text")

    def show_pencil_menu(self):
        if self.edit_mode:
            self.toggle_edit_mode()
            return

        menu = QtWidgets.QMenu(self)
        menu.setStyleSheet(f"""
            QMenu {{
                background-color: {'#1f2937' if colorMode == 'dark' else '#ffffff'};
                color: {'#f8fafc' if colorMode == 'dark' else '#172b4d'};
                border: 1px solid {'#8292a6' if colorMode == 'dark' else '#596b80'};
                padding: 4px;
            }}
            QMenu::item {{ padding: 7px 24px; min-height: 22px; }}
            QMenu::item:selected {{
                background-color: {'#3a4c61' if colorMode == 'dark' else '#dce9f8'};
                color: {'#ffffff' if colorMode == 'dark' else '#10233c'};
            }}
            QMenu::item:disabled {{ color: {'#aeb9c7' if colorMode == 'dark' else '#64748b'}; }}
        """)
        try:
            edit_actions = menu.addAction(_("Edit popup buttons"))
            manage_pinned = menu.addAction(_("Manage pinned text"))
            open_settings = menu.addAction(_("Open main settings"))
            chosen = menu.exec(self.edit_button.mapToGlobal(self.edit_button.rect().bottomLeft()))
        finally:
            menu.deleteLater()
        if chosen is edit_actions:
            self.toggle_edit_mode()
        elif chosen is manage_pinned:
            self.show_pinned_text_library()
        elif chosen is open_settings:
            self.app.show_settings()

    def show_pinned_text_picker(self):
        menu = QtWidgets.QMenu(self)
        menu.setStyleSheet(f"""
            QMenu {{
                background-color: {'#1f2937' if colorMode == 'dark' else '#ffffff'};
                color: {'#f8fafc' if colorMode == 'dark' else '#172b4d'};
                border: 1px solid {'#8292a6' if colorMode == 'dark' else '#596b80'};
                padding: 4px;
            }}
            QMenu::item {{ padding: 7px 24px; min-height: 22px; }}
            QMenu::item:selected {{
                background-color: {'#3a4c61' if colorMode == 'dark' else '#dce9f8'};
                color: {'#ffffff' if colorMode == 'dark' else '#10233c'};
            }}
            QMenu::item:disabled {{ color: {'#aeb9c7' if colorMode == 'dark' else '#64748b'}; }}
        """)
        entries = self.load_pinned_texts()
        if not entries:
            empty_action = menu.addAction(_("No pinned text saved"))
            empty_action.setEnabled(False)
        else:
            groups = {}
            ungrouped = []
            for entry in entries:
                group = (entry.get("group") or "").strip()
                if group:
                    groups.setdefault(group, []).append(entry)
                else:
                    ungrouped.append(entry)

            def add_entry_action(target_menu, entry):
                text = " ".join((entry.get("text") or "").split())
                label = (entry.get("label") or "").strip() or text[:60] or _("(blank)")
                if len(label) > 60:
                    label = label[:60] + "..."
                action = target_menu.addAction(label)
                action.setToolTip(text)
                action.triggered.connect(
                    lambda checked=False, text=entry.get("text", ""): self.paste_pinned_text(text)
                )

            for group, group_entries in groups.items():
                group_menu = menu.addMenu(group)
                for entry in group_entries:
                    add_entry_action(group_menu, entry)
            if groups and ungrouped:
                menu.addSeparator()
            for entry in ungrouped:
                add_entry_action(menu, entry)
            menu.addSeparator()
            manage_action = menu.addAction(_("Manage pinned text..."))
            manage_action.triggered.connect(self.show_pinned_text_library)

        try:
            menu.exec(self.list_button.mapToGlobal(self.list_button.rect().bottomLeft()))
        finally:
            menu.deleteLater()

    def paste_pinned_text(self, text):
        self.hide()
        if hasattr(self.app, "_restore_target_and_paste"):
            self.app._restore_target_and_paste(text)
        else:
            QtWidgets.QApplication.clipboard().setText(text)

    @staticmethod
    def pinned_texts_path():
        base_dir = os.path.join(
            os.environ.get('LOCALAPPDATA', os.path.dirname(sys.argv[0])),
            'Writing Tools',
        )
        os.makedirs(base_dir, exist_ok=True)
        return os.path.join(base_dir, PINNED_TEXTS_FILENAME)

    @staticmethod
    def load_pinned_texts():
        path = CustomPopupWindow.pinned_texts_path()
        if not os.path.exists(path):
            return []
        try:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            if isinstance(data, list):
                return [entry for entry in data if isinstance(entry, dict) and entry.get("text")]
        except Exception:
            logging.exception("Failed to load pinned text library")
        return []

    @staticmethod
    def save_pinned_texts(entries):
        path = CustomPopupWindow.pinned_texts_path()
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(entries, f, indent=2, ensure_ascii=False)


    def on_reset_clicked(self):
        """
        Reset `options.json` to the DEFAULT_OPTIONS_JSON, then show message & restart.
        """
        confirm_box = QtWidgets.QMessageBox()
        confirm_box.setWindowTitle("Confirm Reset to Defaults & Quit?")
        confirm_box.setText("To reset the buttons to their original configuration, Writing Tools would need to quit, so you'd need to relaunch Writing Tools.exe.\nAre you sure you want to continue?")
        confirm_box.setStandardButtons(QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No)
        confirm_box.setDefaultButton(QtWidgets.QMessageBox.No)
        
        if confirm_box.exec_() == QtWidgets.QMessageBox.Yes:
            try:
                logging.debug('Resetting to default options.json')
                default_data = json.loads(DEFAULT_OPTIONS_JSON)
                self.save_options(default_data)

                # Save and quit
                self.app.load_options()
                self.close()
                QtCore.QTimer.singleShot(100, self.app.exit_app)
            
            except Exception as e:
                logging.error(f"Error resetting options.json: {e}")
                error_msg = QtWidgets.QMessageBox()
                error_msg.setWindowTitle("Error")
                error_msg.setText(f"An error occurred while resetting: {str(e)}")
                error_msg.exec_()

    def _validate_hotkey(self, hotkey, exclude_button=None):
        """
        Check a button hotkey string for validity and conflicts.

        Returns (ok, error_message). Empty hotkey is always ok — the dialog
        omits the field on save, which means "no direct hotkey for this
        button". This is also how every legacy/old options.json entry
        looks, so absence is always safe.

        `exclude_button` skips the named button when checking conflicts —
        used during edit so a button doesn't conflict with its own
        previously-saved hotkey.
        """
        if not hotkey:
            return True, None

        # Authoritative format check: try parsing it the same way the
        # listener will. Catches typos, unknown key names, missing
        # modifiers, etc. without us having to maintain a regex.
        try:
            pykeyboard.HotKey.parse(self.app._to_pynput_hotkey(hotkey))
        except Exception as e:
            return False, (
                f"'{hotkey}' isn't a valid hotkey.\n\n"
                f"Use '+' between keys, e.g. ctrl+j or ctrl+shift+p.\n"
                f"({e})"
            )

        # Conflict with the global Writing Tools shortcut. Same combination
        # can't dispatch to both the popup and a direct fire.
        global_shortcut = (self.app.config.get('shortcut') or 'ctrl+space').strip().lower()
        if hotkey == global_shortcut:
            return False, (
                f"'{hotkey}' is already used as the main Writing Tools "
                f"hotkey (set in Settings). Pick a different combination."
            )

        # Conflict with another button's hotkey.
        data = self.load_options()
        for k, v in data.items():
            if k == exclude_button:
                continue
            other = (v.get('hotkey') or '').strip().lower()
            if other and other == hotkey:
                return False, (
                    f"'{hotkey}' is already used by the '{k}' button. "
                    f"Pick a different combination."
                )

        return True, None

    @staticmethod
    def _build_button_entry(bd, existing=None):
        """
        Assemble the options.json entry for a button from dialog output.
        Preserves any non-dialog fields already on the existing entry, and
        only writes `hotkey` when the user provided one (legacy-clean).
        """
        entry = dict(existing) if existing else {}
        entry["prefix"] = bd["prefix"]
        entry["instruction"] = bd["instruction"]
        entry["icon"] = bd["icon"]
        entry["open_in_window"] = bd["open_in_window"]
        if bd.get("hotkey"):
            entry["hotkey"] = bd["hotkey"]
        else:
            # User cleared the hotkey field — drop the key so re-saving
            # doesn't leave a stale binding behind.
            entry.pop("hotkey", None)
        return entry

    def add_new_button_clicked(self):
        dialog = ButtonEditDialog(self, title="Add New Button")
        while dialog.exec_():
            bd = dialog.get_button_data()
            ok, err = self._validate_hotkey(bd.get("hotkey", ""))
            if not ok:
                QtWidgets.QMessageBox.warning(self, "Invalid hotkey", err)
                # Re-open the dialog with the user's entries preserved so
                # they can fix the hotkey instead of starting over.
                continue
            data = self.load_options()
            data[bd["name"]] = self._build_button_entry(bd)
            self.save_options(data)

            self.build_buttons_list()
            self.rebuild_grid_layout()

            self.hide()

            QtWidgets.QMessageBox.information(
                self,
                "Quitting to apply button...",
                "Writing Tools needs to relaunch to apply your fancy button & will now quit.\nPlease relaunch Writing Tools.exe to see your new button."
            )

            self.app.load_options()
            self.close()
            QtCore.QTimer.singleShot(100, self.app.exit_app)
            return


    def edit_button_clicked(self, btn):
        """User clicked the small pencil icon over a button."""
        key = btn.key
        data = self.load_options()
        bd = data[key]
        bd["name"] = key

        dialog = ButtonEditDialog(self, bd)
        while dialog.exec_():
            new_data = dialog.get_button_data()
            # Pass `exclude_button=key` so we don't flag the button's own
            # current hotkey as a conflict with itself.
            ok, err = self._validate_hotkey(new_data.get("hotkey", ""), exclude_button=key)
            if not ok:
                QtWidgets.QMessageBox.warning(self, "Invalid hotkey", err)
                continue
            data = self.load_options()
            existing = data.get(key)
            if new_data["name"] != key:
                del data[key]
            data[new_data["name"]] = self._build_button_entry(new_data, existing=existing)
            self.save_options(data)

            self.build_buttons_list()
            self.rebuild_grid_layout()

            self.hide()

            # Show message about relaunch requirement
            QtWidgets.QMessageBox.information(
                self,
                "Quitting to apply changes to this button...",
                "Writing Tools needs to relaunch to apply your changes & will now quit.\nPlease relaunch Writing Tools.exe to see your changes."
            )

            # Save and quit
            self.app.load_options()
            self.close()
            QtCore.QTimer.singleShot(100, self.app.exit_app)
            return

    def delete_button_clicked(self, btn):
        """Handle deletion of a button."""
        key = btn.key
        confirm = QtWidgets.QMessageBox()
        confirm.setWindowTitle("Confirm Delete & Quit?")
        confirm.setText(f"To delete the '{key}' button, Writing Tools would need to quit, so you'd need to relaunch Writing Tools.exe.\nAre you sure you want to continue?")
        confirm.setStandardButtons(QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No)
        confirm.setDefaultButton(QtWidgets.QMessageBox.No)
        
        if confirm.exec_() == QtWidgets.QMessageBox.Yes:
            try:
                data = self.load_options()
                del data[key]
                self.save_options(data)

                # Clean up UI elements
                for btn_ in self.button_widgets[:]:
                    if btn_.key == key:
                        if hasattr(btn_, 'icon_container') and btn_.icon_container:
                            btn_.icon_container.deleteLater()
                        btn_.deleteLater()
                        self.button_widgets.remove(btn_)
                
                self.app.load_options()
                self.close()
                QtCore.QTimer.singleShot(100, self.app.exit_app)
                
            except Exception as e:
                logging.error(f"Error deleting button: {e}")
                error_msg = QtWidgets.QMessageBox()
                error_msg.setWindowTitle("Error")
                error_msg.setText(f"An error occurred while deleting the button: {str(e)}")
                error_msg.exec_()

    def update_json_from_grid(self):
        """
        Called after a drop reorder. Reflect the new order in options.json,
        so that user's custom arrangement persists.
        """
        data = self.load_options()
        new_data = {"Custom": data["Custom"]} if "Custom" in data else {}
        for b in self.button_widgets:
            new_data[b.key] = data[b.key]
        self.save_options(new_data)

    def on_custom_change(self):
        txt = self.custom_input.text().strip()
        if txt:
            self.app.process_option('Custom', txt)
            self.close()

    def on_generic_instruction(self, instruction):
        if not self.edit_mode:
            self.app.process_option(instruction)
            self.close()

    def eventFilter(self, obj, event):
        # Hide on deactivate only if NOT in edit mode
        if event.type()==QtCore.QEvent.WindowDeactivate:
            if not self.edit_mode:
                self.hide()
                return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event):
        if event.key()==QtCore.Qt.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)
