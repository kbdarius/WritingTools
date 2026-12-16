"""Device selection and a local, credential-free audio check."""

import logging
import threading
import time

import darkdetect
from PySide6 import QtCore, QtWidgets
from PySide6.QtGui import QAccessible, QAccessibleAnnouncementEvent

from aiprovider import NoWheelComboBox
from audio_output import list_audio_outputs, play_test_sound
from bluetooth_reset import bluetooth_is_enabled, set_bluetooth_enabled

_ = lambda x: x


class AudioStatusLabel(QtWidgets.QLabel):
    def setText(self, text):
        if text != self.text():
            super().setText(text)
            self.setAccessibleName(_("Audio output status: ") + text)

    def announce(self, text):
        self.setText(text)
        QAccessible.updateAccessibility(QAccessibleAnnouncementEvent(self, text))


class AudioOutputWidget(QtWidgets.QWidget):
    test_finished = QtCore.Signal(bool, str)
    test_running_changed = QtCore.Signal(bool)
    reset_progress = QtCore.Signal(str)
    reset_devices = QtCore.Signal(object)

    def __init__(self, config, stop_speech, parent=None, can_test=None):
        super().__init__(parent)
        self._stop_speech = stop_speech
        self._can_test = can_test or (lambda: True)
        self._testing = False
        self._resetting = False
        self._restore_reset_focus = False
        self._devices = []
        self._saved_id = config.get("read_aloud_output_device", "")
        self._saved_name = config.get("read_aloud_output_name", "")
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        label = QtWidgets.QLabel(_("&Audio output:"))
        self.output_dropdown = NoWheelComboBox()
        self.output_dropdown.setAccessibleName(_("Audio output"))
        self.output_dropdown.setSizeAdjustPolicy(
            QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.output_dropdown.setMinimumContentsLength(20)
        self.output_dropdown.setToolTip(
            _("Use Windows default, or keep Read Aloud on one specific headset or speaker.")
        )
        label.setBuddy(self.output_dropdown)
        layout.addWidget(label)
        layout.addWidget(self.output_dropdown)
        buttons = QtWidgets.QHBoxLayout()
        self.refresh_button = QtWidgets.QPushButton(_("Refresh audio outputs"))
        self.refresh_button.clicked.connect(self.refresh)
        buttons.addWidget(self.refresh_button)
        self.test_button = QtWidgets.QPushButton(_("Test audio output"))
        self.test_button.setToolTip(
            _("Play a short local chime on the selected output. No internet or speech credits needed.")
        )
        self.test_button.clicked.connect(self.test_output)
        buttons.addWidget(self.test_button)
        layout.addLayout(buttons)
        self.reset_button = QtWidgets.QPushButton(_("Reset Bluetooth and Read Aloud audio"))
        self.reset_button.setAccessibleDescription(
            _("Briefly disconnect Bluetooth accessories, then reopen the selected audio output.")
        )
        self.reset_button.clicked.connect(self.reset_output)
        layout.addWidget(self.reset_button)
        dark = darkdetect.isDark()
        surface, ink = ("#303b49", "#f5f8ff") if dark else ("#f0f5fc", "#192f49")
        hover = "#414f61" if dark else "#dfeaf9"
        for button in (self.refresh_button, self.test_button, self.reset_button):
            primary = button is self.reset_button
            button.setStyleSheet(f"""
                QPushButton {{
                    background-color: {'#175eb1' if primary else surface};
                    color: {'white' if primary else ink};
                    border: 2px solid {'#538ecb' if primary else '#71839a'};
                    border-radius: 6px; padding: 8px 12px; font-weight: 600;
                }}
                QPushButton:hover {{ background-color: {'#124b90' if primary else hover}; }}
                QPushButton:focus {{ border-color: {'#f4d35e' if primary or dark else '#17437b'}; }}
                QPushButton:disabled {{
                    background-color: {'#292d33' if dark else '#edf0f4'};
                    color: {'#a7b0be' if dark else '#5c6875'}; border-color: #8794a4;
                }}
            """)
        reset_note = QtWidgets.QLabel(_("Reset briefly disconnects all Bluetooth accessories."))
        reset_note.setWordWrap(True)
        layout.addWidget(reset_note)
        self.status = AudioStatusLabel()
        self.status.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
            | QtCore.Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        self.status.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        layout.addWidget(self.status)
        note = QtWidgets.QLabel(
            _("Test uses the selection above before saving and stops any active Read Aloud. "
              "If you hear the chime in the right headset or speakers, save Settings to use "
              "that output for Read Aloud. Windows default follows your Windows sound setting. "
              "A disconnected specific device will report an error instead of using another output.")
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        self.output_dropdown.currentIndexChanged.connect(self._selection_changed)
        self.test_finished.connect(self._finish_test)
        self.reset_progress.connect(self.status.announce)
        self.reset_devices.connect(self._show_reset_devices)
        self.refresh(initial=True)

    def selected_id(self):
        return self.output_dropdown.currentData() or ""

    def selected_name(self):
        return (
            self.output_dropdown.currentData(QtCore.Qt.ItemDataRole.UserRole + 1)
            or self.output_dropdown.currentText()
        )

    def is_testing(self):
        return self._testing

    def refresh(self, checked=False, *, initial=False):
        if self._testing:
            return
        output_id = self._saved_id if initial else self.selected_id()
        output_name = self._saved_name if initial else self.selected_name()
        self._devices = []
        error = ""
        try:
            self._devices = list_audio_outputs()
        except (OSError, RuntimeError) as exc:
            logging.error("Could not list audio outputs: %s", exc, exc_info=True)
            error = _("Could not list audio outputs: %s") % exc
        blocker = QtCore.QSignalBlocker(self.output_dropdown)
        self.output_dropdown.clear()
        self.output_dropdown.addItem(_("Windows default output"), "")
        for device in self._devices:
            self.output_dropdown.addItem(device.name, device.id)
        index = self.output_dropdown.findData(output_id)
        if index < 0:
            name = output_name or _("Saved audio output")
            self.output_dropdown.addItem(_("%s (unavailable)") % name, output_id)
            index = self.output_dropdown.count() - 1
            self.output_dropdown.setItemData(
                index, name, QtCore.Qt.ItemDataRole.UserRole + 1
            )
        self.output_dropdown.setCurrentIndex(index)
        del blocker
        self._selection_changed()
        if error:
            self.status.setText(error + _("\nConnect a headset or speaker, then refresh."))
        elif not self._devices:
            self.status.setText(_("No audio outputs found. Connect a headset or speaker, then refresh."))

    def _selection_changed(self):
        output_id = self.selected_id()
        available = bool(self._devices) and (
            not output_id or any(device.id == output_id for device in self._devices)
        )
        self.test_button.setEnabled(available and not self._testing)
        if not available:
            self.status.setText(
                _("The selected output is unavailable. Reconnect it and refresh, or choose another output.")
            )
        else:
            self.status.setText(
                _("Selected: %s. Test this output before saving.") % self.selected_name()
            )

    def test_output(self):
        self._check_output(reset=False)

    def reset_output(self):
        self._check_output(reset=True)

    def _check_output(self, *, reset):
        if self._testing or (not reset and not self.test_button.isEnabled()):
            return
        if not self._can_test():
            self.status.announce(_("Wait for the current connection test to finish, then try again."))
            return
        output_id = self.selected_id()
        output_name = self.selected_name()
        if reset:
            selection = self._choose_reset_output()
            if selection is None:
                return
            output_id, output_name = selection
            if not output_id:
                self.status.announce(_("Choose a specific headset or speaker before starting Bluetooth recovery."))
                return
            chosen_index = self.output_dropdown.findData(output_id)
            if chosen_index >= 0:
                self.output_dropdown.setCurrentIndex(chosen_index)
        try:
            self._stop_speech()
        except Exception as exc:
            logging.error("Could not stop Read Aloud: %s", exc, exc_info=True)
            self.status.announce(_("Could not stop Read Aloud: %s") % exc)
            return
        self._testing = True
        self._resetting = reset
        self._restore_reset_focus = reset and self.reset_button.hasFocus()
        self.output_dropdown.setEnabled(False)
        self.refresh_button.setEnabled(False)
        self.test_button.setEnabled(False)
        self.reset_button.setEnabled(False)
        self.status.announce(
            _("Starting Bluetooth recovery for %s…") % output_name
            if reset else _("Playing a short chime on %s...") % output_name
        )
        self.test_running_changed.emit(True)

        def worker():
            try:
                if reset:
                    self._recover_bluetooth_output(output_id, output_name, attempt=1)
                    message = _("The test sound played on %s. Tell me whether you heard it.") % output_name
                    self.test_finished.emit(True, message)
                    return
                play_test_sound(output_id)
                success = True
                message = _(
                    "Test sound finished on %s. If you heard the chime in the correct output, save Settings."
                ) % output_name
            except Exception as exc:
                logging.error("Audio output test failed: %s", exc, exc_info=True)
                success = False
                message = (_("Audio reset failed: %s") if reset else
                           _("Audio output test failed: %s")) % exc
            try:
                self.test_finished.emit(success, message)
            except RuntimeError:
                logging.debug("Settings closed before the audio output test finished")

        threading.Thread(target=worker, daemon=True, name="WritingToolsAudioTest").start()

    def _choose_reset_output(self):
        try:
            devices = list_audio_outputs()
        except (OSError, RuntimeError) as exc:
            self.status.announce(_("Could not list audio outputs: %s") % exc)
            return None
        if not devices:
            self.status.announce(_("No connected audio outputs found. Connect the headset and refresh before recovery."))
            return None

        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle(_("Choose the headset or speaker to recover"))
        dialog.setModal(True)
        layout = QtWidgets.QVBoxLayout(dialog)
        prompt = QtWidgets.QLabel(_(
            "Select the exact headset or sound output you want Writing Tools to find again. "
            "Bluetooth will briefly disconnect all Bluetooth accessories."
        ))
        prompt.setWordWrap(True)
        layout.addWidget(prompt)
        combo = QtWidgets.QComboBox(dialog)
        combo.setAccessibleName(_("Output to recover"))
        combo.setAccessibleDescription(_(
            "Select the output to recover. Continuing briefly disconnects every Bluetooth accessory."
        ))
        combo.setMinimumWidth(340)
        prompt.setBuddy(combo)
        for device in devices:
            combo.addItem(device.name, device.id)
        selected = self.selected_id()
        selected_index = combo.findData(selected)
        combo.setCurrentIndex(selected_index if selected_index >= 0 else 0)
        layout.addWidget(combo)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel,
            parent=dialog,
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return None
        return combo.currentData(), combo.currentText()

    def _recover_bluetooth_output(self, output_id, output_name, *, attempt):
        slower = attempt > 1
        off_wait = 7 if slower else 3
        poll_interval = 3 if slower else 1.5
        if not bluetooth_is_enabled():
            raise RuntimeError(_("Bluetooth is already off. Turn it on in Windows, refresh audio outputs, then retry."))
        bluetooth_may_be_off = True
        try:
            self.reset_progress.emit(_("Turning Bluetooth off for %s…") % output_name)
            set_bluetooth_enabled(False)
            disconnect_deadline = time.monotonic() + 30
            consecutive_missing = 0
            first_disconnect_poll = True
            while time.monotonic() < disconnect_deadline:
                time.sleep(off_wait if first_disconnect_poll else poll_interval)
                first_disconnect_poll = False
                devices = list_audio_outputs()
                self.reset_devices.emit(devices)
                if any(device.id.casefold() == output_id.casefold() for device in devices):
                    consecutive_missing = 0
                    self.reset_progress.emit(_("Waiting for %s to disappear from audio outputs…") % output_name)
                else:
                    consecutive_missing += 1
                if consecutive_missing >= 2:
                    self.reset_progress.emit(_("%s is no longer listed. Turning Bluetooth back on…") % output_name)
                    break
            if consecutive_missing < 2:
                raise RuntimeError(_("Windows still lists %s after Bluetooth was turned off. Recovery stopped before testing.") % output_name)

            set_bluetooth_enabled(True)
            bluetooth_may_be_off = False
            self.reset_progress.emit(_("Bluetooth is back on. Waiting for %s to appear in audio outputs…") % output_name)
            reconnect_deadline = time.monotonic() + 90
            consecutive_matches = 0
            while time.monotonic() < reconnect_deadline:
                time.sleep(poll_interval)
                devices = list_audio_outputs()
                self.reset_devices.emit(devices)
                if any(device.id.casefold() == output_id.casefold() for device in devices):
                    consecutive_matches += 1
                    if consecutive_matches >= 2:
                        break
                else:
                    consecutive_matches = 0
            if consecutive_matches < 2:
                raise RuntimeError(_("%s did not return to audio outputs within 90 seconds.") % output_name)
            self.reset_progress.emit(_("%s is available. Playing the test sound…") % output_name)
            play_test_sound(output_id)
        finally:
            if bluetooth_may_be_off:
                set_bluetooth_enabled(True)

    @QtCore.Slot(object)
    def _show_reset_devices(self, devices):
        output_id = self.selected_id()
        output_name = self.selected_name()
        self._devices = devices
        blocker = QtCore.QSignalBlocker(self.output_dropdown)
        self.output_dropdown.clear()
        self.output_dropdown.addItem(_("Windows default output"), "")
        for device in devices:
            self.output_dropdown.addItem(device.name, device.id)
        index = self.output_dropdown.findData(output_id)
        if index < 0:
            self.output_dropdown.addItem(_("%s (not currently available)") % output_name, output_id)
            index = self.output_dropdown.count() - 1
            self.output_dropdown.setItemData(index, output_name, QtCore.Qt.ItemDataRole.UserRole + 1)
        self.output_dropdown.setCurrentIndex(index)
        del blocker

    @QtCore.Slot(bool, str)
    def _finish_test(self, success, message):
        was_reset = self._resetting
        self._testing = False
        self.output_dropdown.setEnabled(True)
        self.refresh_button.setEnabled(True)
        self.reset_button.setEnabled(True)
        if was_reset:
            self.refresh()
        else:
            self._selection_changed()
        self._resetting = False
        if self._restore_reset_focus and self.status.hasFocus():
            self.reset_button.setFocus()
        self._restore_reset_focus = False
        self.status.announce(message)
        self.test_running_changed.emit(False)
        if was_reset and success:
            heard = QtWidgets.QMessageBox.question(
                self,
                _("Did you hear the test sound?"),
                _("Did you hear the test sound in %s?") % self.selected_name(),
                QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
                QtWidgets.QMessageBox.StandardButton.No,
            )
            if heard == QtWidgets.QMessageBox.StandardButton.Yes:
                self.status.announce(_("Great. Bluetooth recovery is complete. Save Settings if you want Read Aloud to use this output, then try it again."))
            else:
                retry = QtWidgets.QMessageBox.question(
                    self,
                    _("Try a slower Bluetooth recovery?"),
                    _("Would you like to repeat the recovery with longer waits between disconnecting, reconnecting, and refreshing audio outputs?"),
                    QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
                    QtWidgets.QMessageBox.StandardButton.No,
                )
                if retry == QtWidgets.QMessageBox.StandardButton.Yes:
                    self._start_slow_retry()
                else:
                    self.status.announce(_("Recovery stopped. You can run it again when you are ready."))

    def _start_slow_retry(self):
        output_id = self.selected_id()
        output_name = self.selected_name()
        if not output_id:
            self.status.announce(_("The selected audio output is no longer available. Refresh and select it before retrying."))
            return
        try:
            self._stop_speech()
        except Exception as exc:
            logging.error("Could not stop Read Aloud before retry: %s", exc, exc_info=True)
            self.status.announce(_("Could not stop Read Aloud: %s") % exc)
            return
        self._testing = True
        self._resetting = True
        self.output_dropdown.setEnabled(False)
        self.refresh_button.setEnabled(False)
        self.test_button.setEnabled(False)
        self.reset_button.setEnabled(False)
        self.test_running_changed.emit(True)
        self.status.announce(_("Repeating recovery with longer waits for %s…") % output_name)

        def worker():
            try:
                self._recover_bluetooth_output(output_id, output_name, attempt=2)
                self.test_finished.emit(True, _("The test sound played on %s. Tell me whether you heard it.") % output_name)
            except Exception as exc:
                logging.error("Slow Bluetooth audio recovery failed: %s", exc, exc_info=True)
                self.test_finished.emit(False, _("Audio recovery failed: %s") % exc)

        threading.Thread(target=worker, daemon=True, name="WritingToolsAudioRetry").start()
