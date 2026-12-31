import importlib.util
import threading
import time
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / 'alpha-layer/config/includes.chroot/usr/lib/alpha/alpha_voice_ui_controller.py'
spec = importlib.util.spec_from_file_location('alpha_voice_ui_controller', SOURCE)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class Root:
    def __init__(self): self.callbacks = []
    def after(self, delay, callback): self.callbacks.append(callback)

class Runtime:
    def __init__(self): self.started = False; self.closed = False; self.calls = []
    def start(self): self.started = True
    def speak(self, text, *, speak_requested): self.calls.append((text, speak_requested)); return 'session-1'
    def close(self): self.closed = True

class Tests(unittest.TestCase):
    def wait(self, predicate):
        end = time.monotonic() + 2
        while time.monotonic() < end:
            if predicate(): return
            time.sleep(.005)
        self.fail('background operation timed out')

    def test_start_speak_close(self):
        root, runtime = Root(), Runtime()
        controller = module.AlphaVoiceUiController(root, runtime)
        ready, spoken = threading.Event(), threading.Event()
        self.assertTrue(controller.start_async(ready.set, self.fail))
        self.wait(lambda: bool(root.callbacks))
        self.assertTrue(controller.ready)
        root.callbacks.pop(0)()
        self.assertTrue(ready.is_set())
        self.assertTrue(controller.speak_async('Hola', lambda _sid: spoken.set(), self.fail))
        self.wait(lambda: bool(root.callbacks))
        root.callbacks.pop(0)()
        self.assertTrue(spoken.is_set())
        self.assertEqual(runtime.calls, [('Hola', True)])
        self.assertTrue(controller.close_async())
        self.wait(lambda: runtime.closed)
        self.assertFalse(controller.speak_async('No', lambda _sid: None, self.fail))

    def test_start_failure_fails_closed(self):
        class Broken(Runtime):
            def start(self): raise RuntimeError('Guardian unavailable')
        root = Root(); errors = []
        controller = module.AlphaVoiceUiController(root, Broken())
        controller.start_async(lambda: self.fail('unexpected ready'), errors.append)
        self.wait(lambda: bool(root.callbacks))
        root.callbacks.pop(0)()
        self.assertEqual(errors, ['Guardian unavailable'])
        self.assertFalse(controller.ready)

if __name__ == '__main__': unittest.main(verbosity=2)
