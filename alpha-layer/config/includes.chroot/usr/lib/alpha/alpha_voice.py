"""Optional offline voice interface with explicit audio-device preflight and lifecycle checks."""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable


class VoiceError(RuntimeError):
    """Raised when the optional voice stack cannot be initialized."""


# Process-wide ownership prevents overlapping capture streams when recovery
# creates a replacement AlphaVoice instance before an old worker has exited.
_AUDIO_OWNER_LOCK = threading.Lock()


def probe_audio_input(sounddevice) -> dict:
    """Inspect the default capture device without recording or opening the microphone."""
    try:
        device = sounddevice.query_devices(kind="input")
    except Exception as exc:
        raise VoiceError(f"No se pudo consultar el micrófono: {exc}") from exc
    if not device or int(device.get("max_input_channels", 0)) < 1:
        raise VoiceError("No hay un dispositivo de entrada de audio disponible.")
    return {
        "name": str(device.get("name", "Micrófono predeterminado")),
        "channels": int(device.get("max_input_channels", 0)),
        "default_sample_rate": float(device.get("default_samplerate", 0) or 0),
    }


class AlphaVoice:
    def __init__(
        self,
        on_command: Callable[[str], None],
        on_status: Callable[[str], None] | None = None,
        model_path: str = "/usr/share/alpha/voice-model",
        wake_word: str = "alpha",
        sample_rate: int = 16000,
        startup_timeout: float = 12.0,
        health_path: str | None = None,
    ):
        self.on_command = on_command
        self.on_status = on_status or (lambda _status: None)
        self.model_path = Path(model_path)
        self.wake_word = wake_word.casefold()
        self.sample_rate = sample_rate
        self.startup_timeout = max(1.0, float(startup_timeout))
        runtime_dir = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
        self.health_path = Path(health_path) if health_path else runtime_dir / "alpha" / "voice-health.json"
        self._last_heartbeat = 0.0
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.RLock()
        self._active = False
        self._startup_error: str | None = None
        self._armed = False
        self._armed_at = 0.0
        self._device_info: dict | None = None
        self._stream = None
        self._shutdown_requested = False

    @property
    def active(self) -> bool:
        with self._lock:
            return self._active and self._thread is not None and self._thread.is_alive()

    @property
    def device_info(self) -> dict | None:
        with self._lock:
            return dict(self._device_info) if self._device_info else None

    def start(self) -> None:
        with self._lock:
            if self._shutdown_requested:
                raise VoiceError("El servicio de voz fue cerrado permanentemente.")
            if self.active:
                return
            if self._thread is not None and self._thread.is_alive():
                raise VoiceError("El servicio de voz anterior todavía está finalizando.")
            if not self.model_path.is_dir():
                raise VoiceError(f"No se encontró el modelo Vosk: {self.model_path}")
            try:
                import sounddevice as sd
                import vosk  # noqa: F401
            except ImportError as exc:
                raise VoiceError(f"Falta una dependencia opcional de voz: {exc.name}") from exc
            self._device_info = probe_audio_input(sd)
            self._write_health("starting", "Preparando captura de audio")
            self._stop.clear()
            self._ready.clear()
            self._startup_error = None
            self._thread = threading.Thread(
                target=self._listen, args=(sd,), name="alpha-voice", daemon=True
            )
            self._thread.start()

        if not self._ready.wait(self.startup_timeout):
            self._abort_startup_worker()
            raise VoiceError("El micrófono no pudo iniciar dentro del tiempo límite.")
        if self._startup_error:
            reason = self._startup_error
            self._abort_startup_worker()
            raise VoiceError(reason)
        if not self.active:
            self._abort_startup_worker()
            raise VoiceError("El servicio de escucha terminó durante el arranque.")
        self.on_status(f"Micrófono listo: {self._device_info['name']}. Escuchando «Alpha»…")

    def _abort_startup_worker(self) -> None:
        """Stop and join a worker whose startup handshake did not complete."""
        self._stop.set()
        with self._lock:
            stream = self._stream
            thread = self._thread
        if stream is not None:
            try:
                stream.abort()
            except Exception:
                pass
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        if thread and not thread.is_alive():
            with self._lock:
                if self._thread is thread:
                    self._thread = None
                self._active = False
                self._stream = None

    def stop(self, timeout: float = 5.0) -> None:
        # Serialize the stop request and resource snapshot with start(): if a
        # start is in progress, it must publish its worker before stop inspects it.
        with self._lock:
            self._stop.set()
            thread = self._thread
            stream = self._stream
        self._write_health("stopping", "Desactivación solicitada")
        if stream is not None:
            try:
                stream.abort()
            except Exception:
                pass
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=max(0.1, timeout))
        if thread and thread.is_alive():
            raise VoiceError("El hilo de captura no se detuvo; Guardian debe mantenerlo en observación.")
        with self._lock:
            if self._thread is thread:
                self._active = False
                self._thread = None
                self._stream = None
            self._armed = False

    def shutdown(self, timeout: float = 5.0) -> None:
        """Permanently close this voice controller and prevent future starts."""
        with self._lock:
            self._shutdown_requested = True
            self._stop.set()
        self.stop(timeout=timeout)

    def speak(self, text: str) -> bool:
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

    def _listen(self, sd) -> None:
        ready = False
        owner_acquired = _AUDIO_OWNER_LOCK.acquire(blocking=False)
        try:
            if not owner_acquired:
                raise VoiceError("El micrófono ya está siendo utilizado por otro worker de ALPHA.")
            from vosk import KaldiRecognizer, Model
            model = Model(str(self.model_path))
            recognizer = KaldiRecognizer(model, self.sample_rate)
            recognizer.SetWords(False)
            stream = sd.RawInputStream(
                samplerate=self.sample_rate, blocksize=8000, dtype="int16",
                channels=1, callback=None,
            )
            with self._lock:
                self._stream = stream
            with stream:
                with self._lock:
                    self._active = True
                ready = True
                self._write_health("active", "Captura de audio activa")
                self._ready.set()
                while not self._stop.is_set():
                    audio, overflowed = stream.read(4000)
                    now = time.monotonic()
                    if now - self._last_heartbeat >= 5.0:
                        self._write_health("active", "Captura de audio activa")
                        self._last_heartbeat = now
                    if overflowed:
                        self.on_status("Aviso: el micrófono perdió algunos datos de audio.")
                    if recognizer.AcceptWaveform(bytes(audio)):
                        self._consume(recognizer.Result())
        except Exception as exc:
            message = f"Error de voz: {exc}"
            if not ready:
                self._startup_error = message
            else:
                self._write_health("error", message)
                self.on_status(message)
        finally:
            self._stop.set()
            with self._lock:
                self._active = False
                self._stream = None
            self._ready.set()
            if owner_acquired:
                _AUDIO_OWNER_LOCK.release()
            self._write_health("stopped", "Captura detenida")
            self.on_status("Escucha detenida.")

    def _write_health(self, state: str, detail: str) -> None:
        """Publish a small, private session heartbeat for Guardian observability."""
        try:
            self.health_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            payload = {
                "state": state,
                "detail": str(detail)[:240],
                "pid": os.getpid(),
                "updated_at": time.time(),
            }
            temporary = self.health_path.with_suffix(".tmp")
            temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            os.chmod(temporary, 0o600)
            temporary.replace(self.health_path)
        except OSError:
            # Voice remains usable if the optional Guardian heartbeat cannot be written.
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
            index = next(i for i, word in enumerate(words)
                         if word.strip(".,!?;:¿¡").casefold() == self.wake_word)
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
