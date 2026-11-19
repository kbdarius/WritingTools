import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from azure_speech import AzureSpeechService


class AzureAudioOutputTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.config = {
            "azure_speech": {"key": "test-key", "region": "eastus"},
            "read_aloud_output_device": "headset-id",
        }
        with (
            patch("azure_speech.WindowsWavePlayer"),
            patch("azure_speech.SpeechMetricsRecorder"),
            patch.object(AzureSpeechService, "_cleanup_stale_audio"),
            patch("azure_speech.sys.platform", "win32"),
        ):
            self.service = AzureSpeechService(self.config)
        self.service.audio_dir = Path(self.directory.name)
        self.service.metrics.new_record.return_value = {}
        self.service._synthesize = Mock(return_value={"headers_ms": 1.0, "download_ms": 1.0})
        self.service._audio_duration = Mock(return_value=1.0)
        self.service._player.is_finished.return_value = True

    def test_speak_routes_every_sentence_to_the_saved_device(self):
        with (
            patch("azure_speech.resolve_audio_output") as resolve,
            patch("azure_speech.sys.platform", "win32"),
            patch.object(self.service, "_chunk_text", return_value=["Hello."]),
        ):
            self.service.speak("Hello.")
        resolve.assert_called_once_with("headset-id")
        self.service._player.play.assert_called_once()
        self.assertEqual(self.service._player.play.call_args.kwargs, {"output_id": "headset-id"})
        self.assertEqual(self.service.metrics.append.call_args.args[0]["outcome"], "completed")

    def test_missing_device_stops_before_spending_azure_characters(self):
        error = Mock()
        with (
            patch("azure_speech.resolve_audio_output", side_effect=RuntimeError("Headset unavailable")),
            patch("azure_speech.sys.platform", "win32"),
            self.assertLogs(level="ERROR"),
        ):
            self.service.speak("Hello.", error_callback=error)
        self.service._synthesize.assert_not_called()
        self.service._player.play.assert_not_called()
        error.assert_called_once_with("Headset unavailable")

    def test_device_removed_after_synthesis_is_reported_without_fallback(self):
        error = Mock()
        self.service._player.play.side_effect = RuntimeError("Headset disconnected")
        with (
            patch("azure_speech.resolve_audio_output"),
            patch("azure_speech.sys.platform", "win32"),
            patch.object(self.service, "_chunk_text", return_value=["Hello."]),
            self.assertLogs(level="ERROR"),
        ):
            self.service.speak("Hello.", error_callback=error)
        error.assert_called_once_with("Headset disconnected")
        self.assertEqual(self.service._player.play.call_count, 1)
        self.assertEqual(self.service.metrics.append.call_args.args[0]["outcome"], "error")

    def test_voice_test_uses_unsaved_device_and_removes_temporary_audio(self):
        path = self.service.audio_dir / "connection-test.wav"
        self.service._synthesize.side_effect = lambda *args: path.touch()
        with (
            patch("azure_speech.WindowsWavePlayer") as player_class,
            patch("azure_speech.resolve_audio_output") as resolve,
            patch("azure_speech.sys.platform", "win32"),
        ):
            player_class.return_value.is_finished.return_value = True
            self.service.test_connection("test-key", "eastus", output_id="unsaved-id")
        resolve.assert_called_once_with("unsaved-id")
        player_class.return_value.play.assert_called_once_with(path, output_id="unsaved-id")
        player_class.return_value.stop.assert_called_once_with()
        self.assertFalse(path.exists())
        self.assertEqual(self.config["read_aloud_output_device"], "headset-id")

    def test_voice_test_defaults_to_saved_output_and_explicit_empty_means_mapper(self):
        with (
            patch("azure_speech.WindowsWavePlayer") as player_class,
            patch("azure_speech.resolve_audio_output") as resolve,
            patch("azure_speech.sys.platform", "win32"),
        ):
            player_class.return_value.is_finished.return_value = True
            self.service.test_connection("test-key", "eastus")
            self.service.test_connection("test-key", "eastus", output_id="")
        self.assertEqual([call.args[0] for call in resolve.call_args_list], ["headset-id", ""])
        self.assertEqual(
            [call.kwargs["output_id"] for call in player_class.return_value.play.call_args_list],
            ["headset-id", ""],
        )

    def test_voice_test_missing_device_does_not_synthesize_or_play(self):
        with (
            patch("azure_speech.WindowsWavePlayer") as player_class,
            patch("azure_speech.resolve_audio_output", side_effect=RuntimeError("Headset unavailable")),
            patch("azure_speech.sys.platform", "win32"),
        ):
            with self.assertRaisesRegex(RuntimeError, "Headset unavailable"):
                self.service.test_connection("test-key", "eastus")
        self.service._synthesize.assert_not_called()
        player_class.assert_not_called()


if __name__ == "__main__":
    unittest.main()
