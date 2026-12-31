"""Optional offline voice interface for the native ALPHA desktop assistant.

Dependencies are deliberately optional: vosk, sounddevice and espeak-ng.
This module never executes spoken text as a shell command.
"""
from __future__ import annotations

import json
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable


class VoiceError(RuntimeError):
    """Raised when the optional voice stack cannot be initialized."""


class AlphaVoice:
    def __init__(
        self,
        on_command: Callable[[str], None],
        on_status: Callable[[str], None] | None = None,
        model_path: str = "/usr/share/alpha/voice-model",
        wake_word: str = "alpha",
        sample_rate: int = 16000,
    ):
        self.on_command = on_command
        self.on_status = on_status or (lambda _status: None)
        self.model_path = Path(model_path)
        self.wake_word = wake_word.casefold()
        self.sample_rate = sample_rate
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._active = False
        self._armed = False
        self._armed_at = 0.0

    @property
    def active(self) -> bool:
        with self._lock:
            return self._active

    def start(self) -> None:
        with self._lock:
            if self._active:
                return
            if not self.model_path.is_dir():
                raise VoiceError(f"No se encontró el modelo Vosk: {self.model_path}")
            self._stop.clear()
            self._active = True
            self._thread = threading.Thread(target=self._listen, name="alpha-voice", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        self._stop.set()
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=max(0.1, timeout))
        with self._lock:
            self._active = False
            self._thread = None

    def speak(self, text: str) -> bool:
        """Speak a response using espeak-ng; return False if unavailable."""
        message = str(text).strip()
        if not message:
            return False
        try:
            result = subprocess.run(
                ["espeak-ng", "-v", "es", "--", message[:1200]],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, timeout=30, check=False,
            )
            return result.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    def _listen(self) -> None:
        try:
            from vosk import KaldiRecognizer, Model
            import sounddevice as sd
        except ImportError as exc:
            self._set_inactive()
            self.on_status(f"Voz no disponible: falta dependencia opcional ({exc.name})")
            return

        try:
            model = Model(str(self.model_path))
            recognizer = KaldiRecognizer(model, self.sample_rate)
            recognizer.SetWords(False)
            self.on_status("Escuchando «Alpha»…")
            with sd.RawInputStream(
                samplerate=self.sample_rate, blocksize=8000, dtype="int16",
                channels=1, callback=None,
            ) as stream:
                while not self._stop.is_set():
                    audio, overflowed = stream.read(4000)
                    if overflowed:
                        self.on_status("Aviso: el micrófono perdió algunos datos de audio.")
                    if recognizer.AcceptWaveform(bytes(audio)):
                        self._consume(recognizer.Result())
                    else:
                        self._consume_partial(recognizer.PartialResult())
        except Exception as exc:  # device and model errors must not kill the desktop
            self.on_status(f"Error de voz: {exc}")
        finally:
            self._set_inactive()
            self.on_status("Escucha detenida.")

    def _consume_partial(self, payload: str) -> None:
        # Partial text is intentionally ignored to avoid acting on unstable words.
        return

    def _consume(self, payload: str) -> None:
        try:
            text = str(json.loads(payload).get("text", "")).strip()
        except (ValueError, TypeError, AttributeError):
            return
        if not text:
            return
        if self._armed and time.monotonic() - self._armed_at > 8.0:
            self._armed = False
        words = text.split()
        try:
            index = next(i for i, word in enumerate(words) if word.strip(".,!?;:¿¡").casefold() == self.wake_word)
        except StopIteration:
            if not self._armed:
                return
            command = text
            self._armed = False
        else:
            command = " ".join(words[index + 1:]).strip(" ,.!?;:")
            if not command:
                self._armed = True
                self._armed_at = time.monotonic()
                self.on_status("Te escucho. Di tu orden.")
                return
        self.on_command(command)

    def _set_inactive(self) -> None:
        with self._lock:
            self._active = False
