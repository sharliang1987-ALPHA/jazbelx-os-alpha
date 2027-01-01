from __future__ import annotations
import threading
from typing import Callable

class AlphaVoiceUiController:
    def __init__(self, root, runtime):
        for method in ('start', 'speak', 'close'):
            if not callable(getattr(runtime, method, None)):
                raise TypeError('runtime must expose ' + method + '()')
        self._root, self._runtime = root, runtime
        self._lock = threading.RLock()
        self._closed = False
        self._ready = False
        self._starting = False
        self._closing = False

    @property
    def ready(self):
        with self._lock:
            return self._ready and not self._closed

    def _post(self, callback, *args):
        with self._lock:
            if self._closed:
                return
        try:
            self._root.after(0, lambda: callback(*args))
        except Exception:
            pass

    def start_async(self, on_ready, on_error):
        with self._lock:
            if self._closed or self._starting or self._ready:
                return False
            self._starting = True
        def run():
            try:
                self._runtime.start()
            except Exception as exc:
                with self._lock:
                    self._starting = False
                self._post(on_error, str(exc))
                return
            with self._lock:
                self._starting = False
                if self._closed:
                    close_now = True
                else:
                    self._ready = True
                    close_now = False
            if close_now:
                try: self._runtime.close()
                except Exception: pass
                return
            self._post(on_ready)
        threading.Thread(target=run, name='alpha-voice-start', daemon=True).start()
        return True

    @property
    def output_capable(self):
        with self._lock:
            if self._closed or not self._ready:
                return False
        return bool(getattr(self._runtime, "output_capable", False))

    def set_consent_async(self, enabled, on_success, on_error):
        if type(enabled) is not bool:
            raise ValueError("enabled must be boolean")
        with self._lock:
            if self._closed or not self._ready:
                return False
        method = "grant_consent" if enabled else "revoke_consent"
        action = getattr(self._runtime, method, None)
        if not callable(action):
            self._post(on_error, "Guardian consent control is unavailable.")
            return False
        def run():
            try:
                action()
            except Exception as exc:
                self._post(on_error, str(exc))
                return
            self._post(on_success, enabled)
        threading.Thread(target=run, name="alpha-voice-consent", daemon=True).start()
        return True

    def speak_async(self, text, on_started, on_error):
        with self._lock:
            if self._closed or not self._ready:
                return False
        def run():
            try:
                session_id = self._runtime.speak(text, speak_requested=True)
            except Exception as exc:
                self._post(on_error, str(exc))
                return
            self._post(on_started, session_id)
        threading.Thread(target=run, name='alpha-voice-speak', daemon=True).start()
        return True

    def close_async(self, on_closed=None):
        with self._lock:
            if self._closed or self._closing:
                return False
            self._closed = True
            self._ready = False
            self._closing = True
        def run():
            try: self._runtime.close()
            finally:
                with self._lock: self._closing = False
                if on_closed is not None:
                    try: self._root.after(0, on_closed)
                    except Exception: pass
        threading.Thread(target=run, name='alpha-voice-close', daemon=True).start()
        return True
