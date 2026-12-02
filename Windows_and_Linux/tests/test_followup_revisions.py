import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtWidgets

from WritingToolApp import FOLLOWUP_SYSTEM_INSTRUCTION, WritingToolApp
from ui.ResponseWindow import ResponseWindow


class FakeSignal:
    def __init__(self):
        self.callbacks = []
        self.emitted = []

    def connect(self, callback):
        self.callbacks.append(callback)

    def disconnect(self, callback):
        if callback in self.callbacks:
            self.callbacks.remove(callback)

    def emit(self, *args):
        self.emitted.append(args)


class ImmediateThread:
    def __init__(self, target, **_kwargs):
        self.target = target

    def start(self):
        self.target()


class RecordingProvider:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def get_response(self, instruction, messages, return_response=False):
        self.calls.append((instruction, messages, return_response))
        return self.response


class FollowupRevisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def test_response_window_records_revision_feedback_once(self):
        calls = []
        app = SimpleNamespace(
            followup_response_signal=FakeSignal(),
            followup_error_signal=FakeSignal(),
            process_followup_question=lambda window, message: calls.append((window, message)),
            show_settings=lambda: None,
        )
        window = ResponseWindow(app, title="Rewrite Result")
        self.addCleanup(window.close)
        window.chat_history = [
            {"role": "user", "content": "Rewrite the original."},
            {"role": "assistant", "content": "The current rewrite."},
        ]

        window.input_field.setText("Make it less heated and remove the number.")
        window.send_message()

        self.assertEqual(
            window.chat_history[-1],
            {"role": "user", "content": "Make it less heated and remove the number."},
        )
        self.assertEqual(len(window.chat_history), 3)
        self.assertEqual(calls, [(window, "Make it less heated and remove the number.")])

    def test_request_revises_latest_response_without_duplicate_feedback(self):
        provider = RecordingProvider("The complete revised response.")
        app = SimpleNamespace(
            current_provider=provider,
            followup_response_signal=FakeSignal(),
            followup_error_signal=FakeSignal(),
            show_message_signal=FakeSignal(),
            _prepare_followup_history=WritingToolApp._prepare_followup_history,
        )
        response_window = SimpleNamespace(chat_history=[
            {"role": "user", "content": "Rewrite the original."},
            {"role": "assistant", "content": "The current rewrite."},
            {"role": "user", "content": "Make it less heated."},
        ])

        with patch("WritingToolApp.threading.Thread", ImmediateThread):
            WritingToolApp.process_followup_question(app, response_window, "Make it less heated.")

        instruction, messages, return_response = provider.calls[0]
        self.assertEqual(instruction, FOLLOWUP_SYSTEM_INSTRUCTION)
        self.assertIn("return the complete revised response only", instruction)
        self.assertEqual(
            [message for message in messages if message["content"] == "Make it less heated."],
            [{"role": "user", "content": "Make it less heated."}],
        )
        self.assertTrue(return_response)
        self.assertEqual(app.followup_response_signal.emitted, [("The complete revised response.",)])
        self.assertEqual(app.followup_error_signal.emitted, [])
        self.assertEqual(len(response_window.chat_history), 3)

    def test_empty_provider_result_is_visible_and_keeps_previous_response(self):
        provider = RecordingProvider("")
        app = SimpleNamespace(
            current_provider=provider,
            followup_response_signal=FakeSignal(),
            followup_error_signal=FakeSignal(),
            show_message_signal=FakeSignal(),
            _prepare_followup_history=WritingToolApp._prepare_followup_history,
        )
        history = [
            {"role": "user", "content": "Rewrite the original."},
            {"role": "assistant", "content": "The current rewrite."},
            {"role": "user", "content": "Make it less heated."},
        ]
        response_window = SimpleNamespace(chat_history=list(history))

        with patch("WritingToolApp.threading.Thread", ImmediateThread):
            WritingToolApp.process_followup_question(app, response_window, "Make it less heated.")

        self.assertEqual(app.followup_response_signal.emitted, [])
        self.assertEqual(
            app.followup_error_signal.emitted,
            [("The AI did not return a revised response. Your previous response is unchanged.",)],
        )
        self.assertEqual(response_window.chat_history, history)


if __name__ == "__main__":
    unittest.main()
