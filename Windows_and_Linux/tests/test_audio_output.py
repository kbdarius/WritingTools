import ctypes
import struct
import threading
import unittest
import wave
from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import Any, BinaryIO
from unittest.mock import Mock, patch

import audio_output
from audio_output import (
    AudioOutput,
    WindowsWavePlayer,
    list_audio_outputs,
    play_test_sound,
    resolve_audio_output,
)


class FakeWinMM:
    def __init__(self) -> None:
        self.devices = [
            ("Speakers (Identical USB Audio)", "{0.0.0.00000000}.endpoint-speakers"),
            ("Speakers (Identical USB Audio)", "{0.0.0.00000000}.endpoint-headset"),
        ]
        self.fail_caps: int | None = None
        self.fail_message: int | None = None
        self.invalid_size: int | None = None
        self.fail_command: str | None = None
        self.commands: list[str] = []
        self.command_threads: list[int] = []
        self.queries: list[tuple[int, int, int]] = []
        self.mode = "playing"
        self.position = 400
        self.length = 1000

    def waveOutGetNumDevs(self) -> int:
        return len(self.devices)

    def waveOutGetDevCapsW(self, index: int, caps: Any, size: int) -> int:
        if index == self.fail_caps:
            return 6
        assert size == ctypes.sizeof(audio_output._WAVEOUTCAPSW)
        caps._obj.szPname = self.devices[index][0][:31]
        return 0

    def waveOutMessage(self, index: int, message: int, data: int, size: int) -> int:
        self.queries.append((index, message, size))
        if message == self.fail_message:
            return 8
        endpoint = self.devices[index][1]
        byte_count = (len(endpoint) + 1) * ctypes.sizeof(ctypes.c_wchar)
        if message == 0x0812:
            ctypes.c_size_t.from_address(data).value = (
                byte_count if self.invalid_size is None else self.invalid_size
            )
        elif message == 0x0811:
            assert size == byte_count
            buffer = (ctypes.c_wchar * (size // ctypes.sizeof(ctypes.c_wchar))).from_address(data)
            buffer.value = endpoint
        else:
            raise AssertionError(f"Unexpected waveOutMessage: {message}")
        return 0

    def waveOutGetErrorTextW(self, error: int, buffer: Any, size: int) -> int:
        buffer.value = f"native wave error {error}"
        return 0

    def mciSendStringW(self, command: str, buffer: Any, size: int, callback: Any) -> int:
        self.commands.append(command)
        self.command_threads.append(threading.get_ident())
        if self.fail_command and command.startswith(self.fail_command):
            return 42
        if command.startswith("status "):
            if command.endswith(" mode"):
                buffer.value = self.mode
            elif command.endswith(" position"):
                buffer.value = str(self.position)
            elif command.endswith(" length"):
                buffer.value = str(self.length)
            else:
                raise AssertionError(command)
        elif command.startswith("pause "):
            self.mode = "paused"
        elif command.startswith("play "):
            self.mode = "playing"
        elif command.startswith("seek "):
            self.mode = "stopped"
        elif command.startswith("stop "):
            self.mode = "stopped"
        return 0

    def mciGetErrorStringW(self, error: int, buffer: Any, size: int) -> int:
        buffer.value = f"native MCI error {error}"
        return 1


class _NativeAudioTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.native = FakeWinMM()
        self.platform_patch = patch.object(audio_output.sys, "platform", "win32")
        self.native_patch = patch("audio_output._get_winmm", return_value=self.native)
        self.platform_patch.start()
        self.native_patch.start()
        self.addCleanup(self.platform_patch.stop)
        self.addCleanup(self.native_patch.stop)


class AudioOutputTests(_NativeAudioTestCase):
    def test_audio_output_is_frozen(self) -> None:
        output = AudioOutput("endpoint", "Speakers", 0)
        with self.assertRaises(FrozenInstanceError):
            output.name = "Changed"  # type: ignore[misc]

    def test_lists_render_devices_with_complete_unique_endpoint_ids(self) -> None:
        self.native.devices[0] = (
            "Speakers (Identical USB Audio)",
            "endpoint-" + "a" * 300,
        )
        outputs = list_audio_outputs()
        self.assertEqual(len(outputs), 2)
        self.assertEqual(outputs[0].name, outputs[1].name)
        self.assertNotEqual(outputs[0].id, outputs[1].id)
        self.assertEqual(outputs[0].id, "endpoint-" + "a" * 300)
        self.assertEqual([output.device_index for output in outputs], [0, 1])
        self.assertEqual(
            [(index, message) for index, message, _ in self.native.queries],
            [(0, 0x0812), (0, 0x0811), (1, 0x0812), (1, 0x0811)],
        )
        self.assertNotIn(0xFFFFFFFF, [index for index, _, _ in self.native.queries])

    def test_no_connected_devices_is_an_empty_list(self) -> None:
        self.native.devices = []
        self.assertEqual(list_audio_outputs(), [])

    def test_native_caps_error_is_not_silently_ignored(self) -> None:
        self.native.fail_caps = 1
        with self.assertRaisesRegex(RuntimeError, "native wave error 6.*Settings"):
            list_audio_outputs()

    def test_endpoint_query_errors_are_not_replaced_by_index_ids(self) -> None:
        for message in (0x0812, 0x0811):
            with self.subTest(message=message):
                self.native.fail_message = message
                with self.assertRaisesRegex(RuntimeError, "native wave error 8.*Settings"):
                    list_audio_outputs()

    def test_invalid_endpoint_sizes_are_rejected(self) -> None:
        for size in (0, 1, 1024 * 1024 + 2):
            with self.subTest(size=size):
                self.native.invalid_size = size
                with self.assertRaisesRegex(RuntimeError, "invalid endpoint ID size"):
                    list_audio_outputs()

    def test_empty_or_duplicate_endpoint_ids_are_rejected(self) -> None:
        for second_id in ("", self.native.devices[0][1].upper()):
            with self.subTest(endpoint=second_id):
                self.native.devices[1] = ("Speakers", second_id)
                with self.assertRaisesRegex(RuntimeError, "invalid.*endpoint ID"):
                    list_audio_outputs()

    def test_saved_endpoint_resolves_after_device_reorder(self) -> None:
        saved = list_audio_outputs()[0]
        self.native.devices.reverse()
        current = resolve_audio_output(saved.id)
        self.assertEqual(current.id, saved.id)
        self.assertEqual(current.device_index, 1)

    def test_default_does_not_enumerate_or_require_a_connected_device(self) -> None:
        self.native.fail_caps = 0
        self.assertIsNone(resolve_audio_output(""))
        self.assertEqual(self.native.queries, [])

    def test_absent_selected_endpoint_explains_how_to_recover(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "Reconnect.*refresh.*Settings"):
            resolve_audio_output("missing")


class NativePrototypeTests(unittest.TestCase):
    def test_native_prototypes_use_pointer_sized_handles_and_parameters(self) -> None:
        native = Mock()
        with (
            patch.object(audio_output.sys, "platform", "win32"),
            patch.object(ctypes, "windll", Mock(winmm=native), create=True),
        ):
            self.assertIs(audio_output._get_winmm(), native)
        self.assertEqual(native.waveOutGetDevCapsW.argtypes[0], ctypes.c_size_t)
        self.assertEqual(
            native.waveOutMessage.argtypes,
            [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_size_t],
        )
        self.assertEqual(native.mciSendStringW.argtypes[-1], ctypes.c_void_p)
        self.assertEqual(native.waveOutGetNumDevs.restype, ctypes.c_uint)
        self.assertEqual(ctypes.sizeof(ctypes.c_size_t), ctypes.sizeof(ctypes.c_void_p))
        if ctypes.sizeof(ctypes.c_wchar) == 2:
            self.assertEqual(ctypes.sizeof(audio_output._WAVEOUTCAPSW), 84)

    def test_non_windows_enumeration_and_playback_raise_clear_errors(self) -> None:
        with patch.object(audio_output.sys, "platform", "linux"):
            for operation in (
                list_audio_outputs,
                lambda: WindowsWavePlayer().play(Path("unused.wav")),
                play_test_sound,
            ):
                with self.subTest(operation=operation):
                    with self.assertRaisesRegex(RuntimeError, "require Windows"):
                        operation()


class WindowsWavePlayerTests(_NativeAudioTestCase):
    def test_aliases_are_unique_between_instances(self) -> None:
        self.assertNotEqual(WindowsWavePlayer().alias, WindowsWavePlayer().alias)

    def test_explicit_output_is_routed_before_playing(self) -> None:
        player = WindowsWavePlayer()
        player.play(Path("voice.wav"), self.native.devices[1][1])
        route = f"set {player.alias} output 1"
        start = f"play {player.alias}"
        self.assertIn(route, self.native.commands)
        self.assertLess(self.native.commands.index(route), self.native.commands.index(start))
        self.assertIn(f"set {player.alias} time format milliseconds", self.native.commands)
        player.stop()

    def test_default_uses_documented_mapper_command(self) -> None:
        player = WindowsWavePlayer()
        player.play(Path("voice.wav"))
        route = f"set {player.alias} any output"
        self.assertIn(route, self.native.commands)
        self.assertLess(
            self.native.commands.index(route),
            self.native.commands.index(f"play {player.alias}"),
        )
        self.assertEqual(self.native.queries, [])
        player.stop()

    def test_each_play_resolves_the_selected_endpoint_again(self) -> None:
        player = WindowsWavePlayer()
        selected_id = self.native.devices[0][1]
        player.play(Path("voice.wav"), selected_id)
        self.native.devices.reverse()
        player.play(Path("voice.wav"), selected_id)
        self.assertIn(f"set {player.alias} output 0", self.native.commands)
        self.assertIn(f"set {player.alias} output 1", self.native.commands)
        player.stop()

    def test_missing_selected_output_never_opens_or_plays_default(self) -> None:
        player = WindowsWavePlayer()
        with self.assertRaisesRegex(RuntimeError, "not connected"):
            player.play(Path("voice.wav"), "missing")
        self.assertFalse(any(command.startswith("open ") for command in self.native.commands))
        self.assertFalse(any(command.startswith("play ") for command in self.native.commands))
        self.assertFalse(player._open)
        self.assertIsNone(player._owner_thread_id)

    def test_open_routing_format_and_play_errors_close_and_release_the_alias(self) -> None:
        for failed_step in ("open ", "set {alias} output ", "set {alias} time ", "play "):
            with self.subTest(failed_step=failed_step):
                player = WindowsWavePlayer()
                self.native.commands.clear()
                self.native.fail_command = failed_step.format(alias=player.alias)
                with self.assertRaisesRegex(RuntimeError, "native MCI error 42"):
                    player.play(Path("voice.wav"), self.native.devices[0][1])
                self.assertEqual(
                    self.native.commands[-3:],
                    [f"stop {player.alias}", f"reset {player.alias}", f"close {player.alias}"],
                )
                self.assertFalse(player._open)
                self.assertFalse(player._paused)
                self.assertIsNone(player._owner_thread_id)
                if not failed_step.startswith("play "):
                    self.assertNotIn(f"play {player.alias}", self.native.commands)

    def test_pause_resume_and_seek_preserve_paused_state_and_clamp(self) -> None:
        player = WindowsWavePlayer()
        player.play(Path("voice.wav"))
        self.assertTrue(player.toggle_pause())
        player.seek_relative(5000)
        self.assertEqual(
            self.native.commands[-3:],
            [f"seek {player.alias} to 1000", f"play {player.alias}", f"pause {player.alias}"],
        )
        self.assertFalse(player.toggle_pause())
        player.seek_relative(-5000)
        self.assertEqual(
            self.native.commands[-2:],
            [f"seek {player.alias} to 0", f"play {player.alias}"],
        )
        self.assertFalse(player.is_finished())
        self.native.mode = "stopped"
        self.assertTrue(player.is_finished())
        player.stop()

    def test_stop_releases_native_alias_even_when_open_flag_is_stale(self) -> None:
        player = WindowsWavePlayer()
        player._owner_thread_id = threading.get_ident()
        player.stop()
        self.assertEqual(
            self.native.commands,
            [f"stop {player.alias}", f"reset {player.alias}", f"close {player.alias}"],
        )

    def test_foreign_thread_controls_are_executed_by_owner_polling(self) -> None:
        player = WindowsWavePlayer()
        player.play(Path("voice.wav"))
        owner = threading.get_ident()
        enqueued = threading.Event()
        original_put = player._control_requests.put
        results: list[Any] = []

        def signal_put(request: Any) -> None:
            original_put(request)
            enqueued.set()

        def request_controls() -> None:
            results.append(player.toggle_pause())

        with patch.object(player._control_requests, "put", side_effect=signal_put):
            worker = threading.Thread(target=request_controls)
            worker.start()
            try:
                self.assertTrue(enqueued.wait(1.0))
                self.assertFalse(player.is_finished())
            finally:
                worker.join(2.0)
        self.assertFalse(worker.is_alive())
        self.assertEqual(results, [True])
        self.assertEqual(set(self.native.command_threads), {owner})
        player.stop()

    def test_foreign_stop_is_closed_by_the_next_owner_poll(self) -> None:
        player = WindowsWavePlayer()
        player.play(Path("voice.wav"))
        self.native.commands.clear()
        worker = threading.Thread(target=player.stop)
        worker.start()
        worker.join(2.0)
        self.assertFalse(worker.is_alive())
        self.assertEqual(self.native.commands, [])
        self.assertTrue(player.is_finished())
        self.assertEqual(
            self.native.commands,
            [f"stop {player.alias}", f"reset {player.alias}", f"close {player.alias}"],
        )
        self.assertIsNone(player._owner_thread_id)

    def test_foreign_thread_seek_is_executed_by_owner_polling(self) -> None:
        player = WindowsWavePlayer()
        player.play(Path("voice.wav"))
        enqueued = threading.Event()
        original_put = player._control_requests.put

        def signal_put(request: Any) -> None:
            original_put(request)
            enqueued.set()

        with patch.object(player._control_requests, "put", side_effect=signal_put):
            worker = threading.Thread(target=player.seek_relative, args=(250,))
            worker.start()
            try:
                self.assertTrue(enqueued.wait(1.0))
                self.assertFalse(player.is_finished())
            finally:
                worker.join(2.0)
        self.assertFalse(worker.is_alive())
        self.assertIn(f"seek {player.alias} to 650", self.native.commands)
        self.assertEqual(set(self.native.command_threads), {threading.get_ident()})
        player.stop()

    def test_foreign_thread_cannot_reopen_or_poll_an_owned_alias(self) -> None:
        player = WindowsWavePlayer()
        player.play(Path("voice.wav"))
        errors: list[RuntimeError] = []
        commands_before = len(self.native.commands)

        def invalid_operations() -> None:
            for operation in (player.is_finished, lambda: player.play(Path("other.wav"))):
                try:
                    operation()
                except RuntimeError as error:
                    errors.append(error)

        worker = threading.Thread(target=invalid_operations)
        worker.start()
        worker.join(2.0)
        self.assertFalse(worker.is_alive())
        self.assertEqual(len(errors), 2)
        self.assertTrue(all("owner thread" in str(error) for error in errors))
        self.assertEqual(len(self.native.commands), commands_before)
        self.assertTrue(player._open)
        player.stop()

    def test_stop_releases_waiting_controls(self) -> None:
        player = WindowsWavePlayer()
        event = threading.Event()
        request = {"event": event, "result": None}
        player._control_requests.put(request)
        player.stop()
        self.assertTrue(event.is_set())
        self.assertFalse(request["result"])


class TestSoundTests(_NativeAudioTestCase):
    def test_real_wav_is_one_second_moderate_volume_two_tone_pcm(self) -> None:
        observed_paths: list[Path] = []
        original_play = WindowsWavePlayer.play

        def inspect_and_play(
            player: WindowsWavePlayer, path: Path, output_id: str = ""
        ) -> None:
            observed_paths.append(path)
            with wave.open(str(path), "rb") as wav:
                self.assertEqual(wav.getcomptype(), "NONE")
                self.assertEqual(wav.getnchannels(), 1)
                self.assertEqual(wav.getsampwidth(), 2)
                rate = wav.getframerate()
                count = wav.getnframes()
                self.assertAlmostEqual(count / rate, 1.0)
                samples = struct.unpack(f"<{count}h", wav.readframes(count))
            peak = max(abs(sample) for sample in samples)
            self.assertGreater(peak, 32767 * 0.10)
            self.assertLess(peak, 32767 * 0.20)
            for half, frequency in enumerate((440, 660)):
                section = samples[half * (count // 2):(half + 1) * (count // 2)]
                crossings = sum(
                    first <= 0 < second for first, second in zip(section, section[1:])
                )
                self.assertAlmostEqual(crossings / 0.5, frequency, delta=4)
                self.assertEqual(section[0], 0)
                self.assertEqual(section[-1], 0)
            original_play(player, path, output_id)
            self.native.mode = "stopped"

        selected_id = self.native.devices[1][1]
        with patch.object(WindowsWavePlayer, "play", new=inspect_and_play):
            play_test_sound(selected_id)
        self.assertEqual(len(observed_paths), 1)
        self.assertEqual(observed_paths[0].name, "chime.wav")
        self.assertFalse(observed_paths[0].parent.exists())
        self.assertTrue(any(command.endswith(" output 1") for command in self.native.commands))
        self.assertTrue(self.native.commands[-1].startswith("close "))

    def test_missing_endpoint_is_validated_before_creating_a_tone(self) -> None:
        with patch("audio_output._write_test_wave") as write_wave:
            with self.assertRaisesRegex(RuntimeError, "not connected"):
                play_test_sound("missing")
        write_wave.assert_not_called()
        self.assertEqual(self.native.commands, [])

    def test_routing_failure_removes_wav_and_closes_player(self) -> None:
        paths: list[Path] = []
        original_write = audio_output._write_test_wave

        def track_write(stream: BinaryIO) -> None:
            paths.append(Path(stream.name))
            original_write(stream)

        self.native.fail_command = "set "
        with patch("audio_output._write_test_wave", side_effect=track_write):
            with self.assertRaisesRegex(RuntimeError, "native MCI error 42"):
                play_test_sound(self.native.devices[0][1])
        self.assertEqual(len(paths), 1)
        self.assertFalse(paths[0].exists())
        self.assertTrue(self.native.commands[-1].startswith("close "))
        self.assertFalse(any(command.startswith("play ") for command in self.native.commands))

    def test_test_sound_waits_synchronously_and_uses_same_default_player(self) -> None:
        with (
            patch.object(WindowsWavePlayer, "is_finished", side_effect=[False, False, True]),
            patch("audio_output.time.sleep") as sleep,
        ):
            play_test_sound()
        self.assertEqual(sleep.call_count, 2)
        self.assertTrue(any(command.endswith(" any output") for command in self.native.commands))
        self.assertTrue(self.native.commands[-1].startswith("close "))

    def test_timeout_removes_wav_and_closes_player(self) -> None:
        paths: list[Path] = []
        original_write = audio_output._write_test_wave

        def track_write(stream: BinaryIO) -> None:
            paths.append(Path(stream.name))
            original_write(stream)

        with (
            patch("audio_output._write_test_wave", side_effect=track_write),
            patch.object(WindowsWavePlayer, "is_finished", return_value=False),
            patch("audio_output.time.monotonic", side_effect=[100.0, 106.0]),
        ):
            with self.assertRaisesRegex(RuntimeError, "timed out"):
                play_test_sound()
        self.assertFalse(paths[0].exists())
        self.assertTrue(self.native.commands[-1].startswith("close "))

    def test_wave_write_failure_still_removes_partial_file(self) -> None:
        paths: list[Path] = []

        def broken_write(stream: BinaryIO) -> None:
            paths.append(Path(stream.name))
            stream.write(b"partial WAV")
            raise OSError("disk write failed")

        with patch("audio_output._write_test_wave", side_effect=broken_write):
            with self.assertRaisesRegex(OSError, "disk write failed"):
                play_test_sound()
        self.assertFalse(paths[0].exists())
        self.assertTrue(self.native.commands[-1].startswith("close "))

    def test_disconnection_after_validation_removes_wav_without_default_playback(self) -> None:
        paths: list[Path] = []
        original_write = audio_output._write_test_wave
        selected_id = self.native.devices[0][1]

        def disconnect_while_writing(stream: BinaryIO) -> None:
            paths.append(Path(stream.name))
            original_write(stream)
            self.native.devices = []

        with patch("audio_output._write_test_wave", side_effect=disconnect_while_writing):
            with self.assertRaisesRegex(RuntimeError, "not connected"):
                play_test_sound(selected_id)
        self.assertFalse(paths[0].exists())
        self.assertFalse(any(command.startswith("open ") for command in self.native.commands))
        self.assertFalse(any(command.startswith("play ") for command in self.native.commands))


if __name__ == "__main__":
    unittest.main()
