"""Windows WAV playback and persistent output selection without extra packages.

Endpoint IDs are opaque Windows IDs, not waveOut indices or display names. They
survive device reordering and reconnection, but driver reinstallation can change
them. See Microsoft's "Endpoint ID Strings" and "Device Roles for Legacy Windows
Multimedia Applications" documentation. The latter documents byte-sized buffers
and size_t for DRV_QUERYFUNCTIONINSTANCEIDSIZE.

MCI's documented waveaudio "set <alias> output <integer>" selects a waveOut
device. "set <alias> any output" restores the default mapper.
https://learn.microsoft.com/en-us/windows/win32/multimedia/set
"""

from __future__ import annotations

import ctypes
import logging
import math
import os
import queue
import struct
import sys
import tempfile
import threading
import time
import uuid
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO


# mmddk.h: DRV_RESERVED + 17 and DRV_RESERVED + 18, respectively.
_DRV_QUERYFUNCTIONINSTANCEID = 0x0811
_DRV_QUERYFUNCTIONINSTANCEIDSIZE = 0x0812


class _WAVEOUTCAPSW(ctypes.Structure):
    _fields_ = [
        ("wMid", ctypes.c_uint16),
        ("wPid", ctypes.c_uint16),
        ("vDriverVersion", ctypes.c_uint32),
        ("szPname", ctypes.c_wchar * 32),
        ("dwFormats", ctypes.c_uint32),
        ("wChannels", ctypes.c_uint16),
        ("wReserved1", ctypes.c_uint16),
        ("dwSupport", ctypes.c_uint32),
    ]


@dataclass(frozen=True)
class AudioOutput:
    """A connected render endpoint and its current, nonpersistent waveOut index."""

    id: str
    name: str
    device_index: int


def _require_windows() -> None:
    if sys.platform != "win32":
        raise RuntimeError("Audio output selection and WAV playback require Windows.")


def _get_winmm() -> Any:
    _require_windows()
    winmm = ctypes.windll.winmm
    winmm.waveOutGetNumDevs.argtypes = []
    winmm.waveOutGetNumDevs.restype = ctypes.c_uint
    winmm.waveOutGetDevCapsW.argtypes = [
        ctypes.c_size_t, ctypes.POINTER(_WAVEOUTCAPSW), ctypes.c_uint
    ]
    winmm.waveOutGetDevCapsW.restype = ctypes.c_uint
    winmm.waveOutMessage.argtypes = [
        ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_size_t
    ]
    winmm.waveOutMessage.restype = ctypes.c_uint
    winmm.waveOutGetErrorTextW.argtypes = [
        ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_uint
    ]
    winmm.waveOutGetErrorTextW.restype = ctypes.c_uint
    winmm.mciSendStringW.argtypes = [
        ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_void_p
    ]
    winmm.mciSendStringW.restype = ctypes.c_uint
    winmm.mciGetErrorStringW.argtypes = [
        ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_uint
    ]
    winmm.mciGetErrorStringW.restype = ctypes.c_int
    return winmm


def _check_wave_result(winmm: Any, error: int, operation: str) -> None:
    if error:
        message = ctypes.create_unicode_buffer(256)
        winmm.waveOutGetErrorTextW(error, message, len(message))
        raise RuntimeError(
            f"Cannot {operation}: {message.value or f'Windows audio error {error}'}. "
            "Reconnect the output and refresh audio outputs in Settings."
        )


def list_audio_outputs() -> list[AudioOutput]:
    """Enumerate connected waveOut render endpoints, excluding WAVE_MAPPER.

    Native enumeration or endpoint-ID failures are errors, never name/index
    fallbacks. Friendly names can be identical or truncated by WAVEOUTCAPSW;
    only the full endpoint ID is suitable for saving in settings.
    """
    winmm = _get_winmm()
    outputs: list[AudioOutput] = []
    seen: set[str] = set()
    for index in range(winmm.waveOutGetNumDevs()):
        caps = _WAVEOUTCAPSW()
        _check_wave_result(
            winmm,
            winmm.waveOutGetDevCapsW(index, ctypes.byref(caps), ctypes.sizeof(caps)),
            f"query audio output {index}",
        )
        byte_count = ctypes.c_size_t()
        _check_wave_result(
            winmm,
            winmm.waveOutMessage(
                index,
                _DRV_QUERYFUNCTIONINSTANCEIDSIZE,
                ctypes.addressof(byte_count),
                0,
            ),
            f"query the endpoint ID size for audio output {index}",
        )
        wchar_size = ctypes.sizeof(ctypes.c_wchar)
        if (
            byte_count.value < 2 * wchar_size
            or byte_count.value % wchar_size
            or byte_count.value > 1024 * 1024
        ):
            raise RuntimeError(
                f"Windows returned an invalid endpoint ID size for audio output {index}. "
                "Refresh audio outputs in Settings."
            )
        endpoint = ctypes.create_unicode_buffer(byte_count.value // wchar_size)
        _check_wave_result(
            winmm,
            winmm.waveOutMessage(
                index,
                _DRV_QUERYFUNCTIONINSTANCEID,
                ctypes.addressof(endpoint),
                byte_count.value,
            ),
            f"query the endpoint ID for audio output {index}",
        )
        endpoint_id = endpoint.value
        if not endpoint_id or endpoint[-1] != "\0" or endpoint_id.casefold() in seen:
            raise RuntimeError(
                f"Windows returned an invalid or duplicate endpoint ID for audio output {index}. "
                "Reconnect the output and refresh audio outputs in Settings."
            )
        seen.add(endpoint_id.casefold())
        outputs.append(AudioOutput(endpoint_id, caps.szPname, index))
    return outputs


def resolve_audio_output(output_id: str) -> AudioOutput | None:
    """Resolve a saved endpoint on every play; an empty ID means Windows default."""
    if output_id == "":
        return None
    for output in list_audio_outputs():
        if output.id.casefold() == output_id.casefold():
            return output
    raise RuntimeError(
        "The selected audio output is not connected or is no longer available. "
        "Reconnect it, refresh audio outputs in Settings, and select an available output."
    )


class WindowsWavePlayer:
    """Windows WAV player with queued pause/seek controls.

    Open, poll is_finished(), and finally stop() on the same worker thread. A
    stop from another thread cancels playback state; the owner must then poll
    or stop to release native resources, as MCI aliases are thread-owned.
    """

    def __init__(self) -> None:
        self.alias = f"writingtoolswave{os.getpid()}{uuid.uuid4().hex}"
        self._lock = threading.RLock()
        self._open = False
        self._paused = False
        self._owner_thread_id: int | None = None
        self._control_requests: queue.Queue[dict[str, Any]] = queue.Queue()

    def _command(self, command: str, result_size: int = 0) -> str:
        winmm = _get_winmm()
        buffer = ctypes.create_unicode_buffer(result_size) if result_size else None
        error = winmm.mciSendStringW(command, buffer, result_size, None)
        if error:
            message = ctypes.create_unicode_buffer(256)
            winmm.mciGetErrorStringW(error, message, len(message))
            raise RuntimeError(f"Windows audio control failed: {message.value or error}")
        return buffer.value if buffer is not None else ""

    def play(self, audio_path: Path, output_id: str = "") -> None:
        _require_windows()
        with self._lock:
            if self._owner_thread_id not in (None, threading.get_ident()):
                raise RuntimeError("Windows audio playback must be opened on its owner thread.")
            self.stop()
            output = resolve_audio_output(output_id)
            self._owner_thread_id = threading.get_ident()
            try:
                self._command(
                    f'open "{audio_path.resolve()}" type waveaudio alias {self.alias}'
                )
                self._open = True
                routing = (
                    f"output {output.device_index}" if output is not None else "any output"
                )
                self._command(f"set {self.alias} {routing}")
                self._command(f"set {self.alias} time format milliseconds")
                self._command(f"play {self.alias}")
                self._paused = False
            except BaseException:
                self.stop()
                raise

    def stop(self) -> None:
        with self._lock:
            is_owner = self._owner_thread_id in (None, threading.get_ident())
            if is_owner:
                # Clean up even after a failed open or stale state.
                for command in (
                    f"stop {self.alias}",
                    f"reset {self.alias}",
                    f"close {self.alias}",
                ):
                    try:
                        self._command(command)
                    except Exception:
                        logging.debug(
                            "Windows MCI cleanup command failed: %s", command, exc_info=True
                        )
                self._owner_thread_id = None
            self._open = False
            self._paused = False
            self._finish_pending_controls_locked()

    def toggle_pause(self) -> bool:
        with self._lock:
            if not self._open:
                return False
            if self._owner_thread_id == threading.get_ident():
                return self._toggle_pause_locked()
        return bool(self._submit_control("toggle_pause", default=False))

    def seek_relative(self, milliseconds: int) -> None:
        with self._lock:
            if not self._open:
                return
            if self._owner_thread_id == threading.get_ident():
                self._seek_relative_locked(milliseconds)
                return
        self._submit_control("seek_relative", milliseconds)

    def is_finished(self) -> bool:
        with self._lock:
            if self._owner_thread_id not in (None, threading.get_ident()):
                raise RuntimeError("Windows audio playback must be polled on its owner thread.")
            self._process_control_requests_locked()
            if not self._open:
                if self._owner_thread_id is not None:
                    self.stop()
                return True
            return self._command(f"status {self.alias} mode", 64).lower() == "stopped"

    def _toggle_pause_locked(self) -> bool:
        mode = self._command(f"status {self.alias} mode", 64).lower()
        if mode == "paused" or self._paused:
            self._command(f"play {self.alias}")
            self._paused = False
        elif mode == "playing":
            self._command(f"pause {self.alias}")
            self._paused = True
        return self._paused

    def _seek_relative_locked(self, milliseconds: int) -> None:
        position = int(self._command(f"status {self.alias} position", 64))
        length = int(self._command(f"status {self.alias} length", 64))
        target = max(0, min(length, position + milliseconds))
        self._command(f"seek {self.alias} to {target}")
        # Seeking stops MCI. Restart and restore pause so it is not seen as EOF.
        self._command(f"play {self.alias}")
        if self._paused:
            self._command(f"pause {self.alias}")

    def _submit_control(
        self, action: str, value: int | None = None, default: bool | None = None
    ) -> bool | None:
        request = {
            "action": action,
            "value": value,
            "event": threading.Event(),
            "result": default,
            "error": None,
        }
        with self._lock:
            if not self._open:
                return default
            self._control_requests.put(request)
        if not request["event"].wait(timeout=1.0):
            logging.error("Timed out waiting for Windows playback control: %s", action)
            return default
        if request["error"] is not None:
            raise request["error"]
        return request["result"]

    def _process_control_requests_locked(self) -> None:
        while True:
            try:
                request = self._control_requests.get_nowait()
            except queue.Empty:
                return
            try:
                if not self._open:
                    request["result"] = False
                elif request["action"] == "toggle_pause":
                    request["result"] = self._toggle_pause_locked()
                elif request["action"] == "seek_relative":
                    self._seek_relative_locked(int(request["value"]))
            except Exception as exc:
                request["error"] = exc
            finally:
                request["event"].set()

    def _finish_pending_controls_locked(self) -> None:
        while True:
            try:
                request = self._control_requests.get_nowait()
            except queue.Empty:
                return
            request["result"] = False
            request["event"].set()


def _write_test_wave(stream: BinaryIO) -> None:
    sample_rate = 22050
    tone_frames = sample_rate // 2
    fade_frames = sample_rate // 100
    frames = bytearray()
    for frequency in (440, 660):
        for index in range(tone_frames):
            envelope = min(1.0, index / fade_frames, (tone_frames - 1 - index) / fade_frames)
            sample = round(
                32767 * 0.18 * envelope * math.sin(2 * math.pi * frequency * index / sample_rate)
            )
            frames.extend(struct.pack("<h", sample))
    with wave.open(stream, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(frames)


def play_test_sound(output_id: str = "") -> None:
    """Synchronously play a quiet, offline one-second two-tone endpoint test.

    Keep the WAV path short for legacy MCI and clean it up after playback.
    """
    _require_windows()
    resolve_audio_output(output_id)
    player = WindowsWavePlayer()
    with tempfile.TemporaryDirectory(prefix="wt-") as directory:
        audio_path = Path(directory) / "chime.wav"
        try:
            with audio_path.open("xb") as stream:
                _write_test_wave(stream)
            player.play(audio_path, output_id)
            deadline = time.monotonic() + 5.0
            while not player.is_finished():
                if time.monotonic() >= deadline:
                    raise RuntimeError("Windows audio output test timed out. Refresh outputs in Settings.")
                time.sleep(0.02)
        finally:
            player.stop()
