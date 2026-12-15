"""Bounded subprocess transport candidate for ALPHA MEMORY stdio v1."""
import json
import os
import selectors
import signal
import subprocess
import time

class MemoryTransportError(RuntimeError):
    """Fail-closed transport or framing error."""

def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result

def _reject_constant(value):
    raise ValueError("non-standard JSON constant")

def invoke_engine(executable, request_bytes, *, home, timeout=8.0, max_output=1_048_576):
    if not isinstance(request_bytes, bytes) or len(request_bytes) > 1_048_576:
        raise MemoryTransportError("request exceeds limit")
    if not request_bytes.endswith(b"\n") or request_bytes.count(b"\n") != 1:
        raise MemoryTransportError("request must be exactly one newline-delimited frame")
    if not isinstance(executable, str) or not os.path.isabs(executable):
        raise MemoryTransportError("engine path must be absolute")
    if not isinstance(home, str) or not os.path.isabs(home) or not os.path.isdir(home):
        raise MemoryTransportError("HOME must be an existing absolute directory")
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0:
        raise MemoryTransportError("timeout must be positive")
    if not isinstance(max_output, int) or isinstance(max_output, bool) or max_output <= 0:
        raise MemoryTransportError("max_output must be positive")
    env = {"PATH": "/usr/bin:/bin", "HOME": home, "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}
    try:
        proc = subprocess.Popen([executable], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, shell=False, close_fds=True, env=env, bufsize=0,
            start_new_session=True)
    except OSError as exc:
        raise MemoryTransportError("engine launch failed") from exc
    selector = selectors.DefaultSelector()
    output = bytearray()
    sent = 0
    stdin_open = True
    stdout_open = True
    deadline = time.monotonic() + timeout
    try:
        os.set_blocking(proc.stdin.fileno(), False)
        os.set_blocking(proc.stdout.fileno(), False)
        selector.register(proc.stdout, selectors.EVENT_READ, "stdout")
        selector.register(proc.stdin, selectors.EVENT_WRITE, "stdin")
        while stdout_open:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise MemoryTransportError("engine timed out")
            events = selector.select(remaining)
            if not events:
                raise MemoryTransportError("engine timed out")
            for key, _ in events:
                if key.data == "stdin":
                    try:
                        count = os.write(proc.stdin.fileno(), request_bytes[sent:sent + 65536])
                        sent += count
                    except OSError:
                        selector.unregister(proc.stdin)
                        proc.stdin.close()
                        stdin_open = False
                        continue
                    if sent == len(request_bytes):
                        selector.unregister(proc.stdin)
                        proc.stdin.close()
                        stdin_open = False
                else:
                    chunk = os.read(proc.stdout.fileno(), 65536)
                    if not chunk:
                        selector.unregister(proc.stdout)
                        proc.stdout.close()
                        stdout_open = False
                        continue
                    if len(output) + len(chunk) > max_output:
                        raise MemoryTransportError("engine output exceeds limit")
                    output.extend(chunk)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise MemoryTransportError("engine timed out")
        try:
            exit_code = proc.wait(timeout=remaining)
        except subprocess.TimeoutExpired as exc:
            raise MemoryTransportError("engine timed out") from exc
        if exit_code != 0:
            raise MemoryTransportError("engine exited unsuccessfully")
        if sent != len(request_bytes):
            raise MemoryTransportError("engine closed stdin before request was delivered")
        try:
            decoded = output.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise MemoryTransportError("engine returned invalid UTF-8") from exc
        if not decoded.endswith("\n"):
            raise MemoryTransportError("engine response frame is incomplete")
        frames = decoded.splitlines()
        if len(frames) != 1 or not frames[0].strip():
            raise MemoryTransportError("engine must return exactly one response frame")
        try:
            response = json.loads(frames[0], object_pairs_hook=_unique_object, parse_constant=_reject_constant)
        except (json.JSONDecodeError, ValueError) as exc:
            raise MemoryTransportError("engine returned invalid strict JSON") from exc
        if not isinstance(response, dict):
            raise MemoryTransportError("engine response must be a JSON object")
        return response
    except Exception:
        # The group can outlive its leader while a descendant keeps stdout open.
        # Kill the session group even when proc.poll() already reports an exit.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except OSError:
            if proc.poll() is None:
                proc.kill()
        try:
            proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            pass
        raise
    finally:
        selector.close()
        if stdin_open:
            proc.stdin.close()
        if stdout_open:
            proc.stdout.close()
