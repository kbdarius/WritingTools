import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtWidgets
from PySide6.QtGui import QAccessible

from ui.AudioOutputWidget import AudioOutputWidget
from ui.SettingsWindow import SettingsWindow


def immediate_thread(**kwargs):
    return SimpleNamespace(start=lambda: kwargs["target"]())


class AudioOutputSettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        self.devices = [
            SimpleNamespace(id="speakers-id", name="Desk speakers", device_index=0),
            SimpleNamespace(id="headset-id", name="USB headset", device_index=1),
        ]
        self.config = {
            "read_aloud_output_device": "speakers-id",
            "read_aloud_output_name": "Desk speakers",
        }
        self.stop = Mock()
        self.enumerate_patch = patch(
            "ui.AudioOutputWidget.list_audio_outputs", return_value=self.devices
        )
        self.enumerate = self.enumerate_patch.start()
        self.addCleanup(self.enumerate_patch.stop)
        self.widget = AudioOutputWidget(self.config, self.stop)
        self.addCleanup(self.widget.close)

    def test_restores_saved_selection_and_exposes_named_keyboard_controls(self):
        self.assertEqual(self.widget.selected_id(), "speakers-id")
        self.assertEqual(self.widget.selected_name(), "Desk speakers")
        self.assertEqual(self.widget.output_dropdown.itemData(0), "")
        self.assertEqual(self.widget.output_dropdown.itemText(0), "Windows default output")
        self.assertEqual(self.widget.output_dropdown.accessibleName(), "Audio output")
        label = next(
            item for item in self.widget.findChildren(QtWidgets.QLabel)
            if item.buddy() is self.widget.output_dropdown
        )
        self.assertIn("&", label.text())
        self.assertIn(
            "Desk speakers",
            QAccessible.queryAccessibleInterface(self.widget.status).text(QAccessible.Text.Name),
        )
        self.assertTrue(self.widget.test_button.isEnabled())

    def test_refresh_preserves_unsaved_endpoint_id_after_reordering(self):
        self.widget.output_dropdown.setCurrentIndex(2)
        self.enumerate.return_value = list(reversed(self.devices))
        self.widget.refresh()
        self.assertEqual(self.widget.selected_id(), "headset-id")
        self.assertEqual(self.widget.output_dropdown.currentIndex(), 1)
        self.assertEqual(self.config["read_aloud_output_device"], "speakers-id")

    def test_disconnected_selection_is_not_replaced_by_default(self):
        self.widget.output_dropdown.setCurrentIndex(2)
        self.enumerate.return_value = [self.devices[0]]
        for _ in range(2):
            self.widget.refresh()
            self.assertEqual(self.widget.selected_id(), "headset-id")
            self.assertEqual(self.widget.selected_name(), "USB headset")
            self.assertEqual(self.widget.output_dropdown.currentText(), "USB headset (unavailable)")
            self.assertFalse(self.widget.test_button.isEnabled())
            self.assertIn("unavailable", self.widget.status.text())
        self.enumerate.return_value = self.devices
        self.widget.refresh()
        self.assertEqual(self.widget.selected_id(), "headset-id")
        self.assertTrue(self.widget.test_button.isEnabled())

    def test_enumeration_error_and_no_devices_are_explicit(self):
        self.enumerate.side_effect = RuntimeError("Device enumeration failed")
        with self.assertLogs(level="ERROR"):
            self.widget.refresh()
        self.assertIn("Device enumeration failed", self.widget.status.text())
        self.assertFalse(self.widget.test_button.isEnabled())
        self.assertEqual(self.widget.selected_id(), "speakers-id")
        self.enumerate.side_effect = None
        self.enumerate.return_value = []
        self.widget.refresh()
        self.assertIn("No audio outputs found", self.widget.status.text())

    def test_test_sound_uses_unsaved_selection_without_saving_or_network(self):
        self.widget.output_dropdown.setCurrentIndex(2)
        states = []
        self.widget.test_running_changed.connect(states.append)
        with (
            patch("ui.AudioOutputWidget.threading.Thread", side_effect=immediate_thread),
            patch("ui.AudioOutputWidget.play_test_sound") as play,
        ):
            self.widget.test_output()
        self.stop.assert_called_once_with()
        play.assert_called_once_with("headset-id")
        self.assertEqual(states, [True, False])
        self.assertFalse(self.widget.is_testing())
        self.assertTrue(self.widget.output_dropdown.isEnabled())
        self.assertIn("USB headset", self.widget.status.text())
        self.assertIn("If you heard", self.widget.status.text())
        self.assertEqual(self.config["read_aloud_output_device"], "speakers-id")

    def test_test_sound_failure_is_reported_and_controls_recover(self):
        with (
            patch("ui.AudioOutputWidget.threading.Thread", side_effect=immediate_thread),
            patch("ui.AudioOutputWidget.play_test_sound", side_effect=RuntimeError("Headset disconnected")),
            self.assertLogs(level="ERROR"),
        ):
            self.widget.test_output()
        self.assertIn("Headset disconnected", self.widget.status.text())
        self.assertFalse(self.widget.is_testing())
        self.assertTrue(self.widget.refresh_button.isEnabled())

    def test_reset_recovers_selected_headset_when_it_returns(self):
        self.widget.output_dropdown.setCurrentIndex(2)
        self.enumerate.return_value = [self.devices[0]]
        self.widget.refresh()
        self.assertFalse(self.widget.test_button.isEnabled())

        def reconnect():
            self.stop.assert_called_once_with()
            self.enumerate.return_value = list(reversed(self.devices))
            return True

        with (
            patch("ui.AudioOutputWidget.threading.Thread", side_effect=immediate_thread),
            patch("ui.AudioOutputWidget.cycle_bluetooth", side_effect=reconnect) as cycle,
            patch("ui.AudioOutputWidget.time.sleep"),
            patch("ui.AudioOutputWidget.play_test_sound") as play,
        ):
            self.widget.reset_button.click()
        self.stop.assert_called_once_with()
        cycle.assert_called_once_with()
        play.assert_called_once_with("headset-id")
        self.assertEqual(self.widget.selected_id(), "headset-id")
        self.assertEqual(self.config["read_aloud_output_device"], "speakers-id")
        self.assertIn("Audio reopened on USB headset", self.widget.status.text())
        self.assertTrue(self.widget.reset_button.isEnabled())

    def test_reset_does_not_play_on_default_when_headset_is_missing(self):
        self.widget.output_dropdown.setCurrentIndex(2)
        self.enumerate.return_value = [self.devices[0]]
        with (
            patch("ui.AudioOutputWidget.threading.Thread", side_effect=immediate_thread),
            patch("ui.AudioOutputWidget.cycle_bluetooth", return_value=False),
            patch("ui.AudioOutputWidget.play_test_sound") as play,
            self.assertLogs(level="ERROR"),
        ):
            self.widget.reset_button.click()
        self.stop.assert_called_once_with()
        play.assert_not_called()
        self.assertEqual(self.widget.selected_id(), "headset-id")
        self.assertIn("unavailable", self.widget.status.text())

    def test_reset_reports_bluetooth_restore_failure_without_playing(self):
        with (
            patch("ui.AudioOutputWidget.threading.Thread", side_effect=immediate_thread),
            patch("ui.AudioOutputWidget.cycle_bluetooth", side_effect=RuntimeError(
                "Could not turn Bluetooth back on. Turn it on in Windows Settings."
            )),
            patch("ui.AudioOutputWidget.play_test_sound") as play,
            self.assertLogs(level="ERROR"),
        ):
            self.widget.reset_button.click()
        play.assert_not_called()
        self.assertIn("Turn it on in Windows Settings", self.widget.status.text())
        self.assertTrue(self.widget.reset_button.isEnabled())

    def test_other_connection_test_blocks_audio_test_without_stopping_speech(self):
        self.widget._can_test = lambda: False
        with patch("ui.AudioOutputWidget.play_test_sound") as play:
            self.widget.test_output()
        self.stop.assert_not_called()
        play.assert_not_called()
        self.assertIn("Wait", self.widget.status.text())

    def test_default_choice_is_restored_for_new_config(self):
        widget = AudioOutputWidget({}, self.stop)
        self.addCleanup(widget.close)
        self.assertEqual(widget.selected_id(), "")
        self.assertTrue(widget.test_button.isEnabled())

    def test_voice_test_routes_to_the_unsaved_output(self):
        app = SimpleNamespace(azure_speech=Mock(), cancel_read_aloud=Mock())
        window = SimpleNamespace(
            _validation_in_progress=False,
            app=app,
            audio_output=self.widget,
            azure_speech_key_input=Mock(),
            azure_speech_region_input=Mock(),
            azure_voice_dropdown=Mock(),
            azure_test_button=Mock(),
            save_button=Mock(),
            validation_label=Mock(),
            azure_test_finished=Mock(),
        )
        window.azure_speech_key_input.text.return_value = "test-key"
        window.azure_speech_region_input.text.return_value = "eastus"
        window.azure_voice_dropdown.currentData.return_value = "en-US-AvaNeural"
        window.azure_voice_dropdown.currentText.return_value = "Ava"
        self.widget.output_dropdown.setCurrentIndex(2)
        with patch("ui.SettingsWindow.threading.Thread", side_effect=immediate_thread):
            SettingsWindow.test_azure_speech(window)
        app.azure_speech.test_connection.assert_called_once_with(
            "test-key", "eastus", "en-US-AvaNeural", output_id="headset-id"
        )
        app.cancel_read_aloud.assert_called_once_with()
        self.assertFalse(self.widget.isEnabled())
        window.azure_test_finished.emit.assert_called_once_with(
            True, "Ava test completed successfully."
        )

    def test_apply_settings_persists_selected_id_and_name(self):
        provider = SimpleNamespace(provider_name="Example", save_config=Mock(), load_config=Mock())
        app = SimpleNamespace(
            config={},
            providers=[provider],
            save_options=Mock(),
            set_read_aloud_rate=Mock(),
            register_hotkey=Mock(),
        )
        window = SimpleNamespace(
            app=app,
            providers_only=False,
            shortcut_input=Mock(),
            fast_track_dropdown=Mock(),
            gradient_radio=Mock(),
            review_before_insert_checkbox=Mock(),
            custom_prompt_checkbox=None,
            read_aloud_provider_dropdown=Mock(),
            audio_output=self.widget,
            read_aloud_speed_dropdown=Mock(),
            azure_speech_key_input=Mock(),
            azure_speech_region_input=Mock(),
            azure_voice_dropdown=Mock(),
            natural_reading_checkbox=Mock(),
            provider_dropdown=Mock(),
            close=Mock(),
        )
        window.provider_dropdown.currentIndex.return_value = 0
        window.provider_dropdown.currentText.return_value = "Example"
        self.widget.output_dropdown.setCurrentIndex(2)
        SettingsWindow._apply_settings(window, {})
        self.assertEqual(app.config["read_aloud_output_device"], "headset-id")
        self.assertEqual(app.config["read_aloud_output_name"], "USB headset")
        provider.save_config.assert_called_once_with()
        reopened = AudioOutputWidget(app.config, self.stop)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.selected_id(), "headset-id")


if __name__ == "__main__":
    unittest.main()
