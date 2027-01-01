"""Persistent, fail-closed PCM worker runtime for the future local ASR pipeline."""
from __future__ import annotations

import threading
from typing import Callable

from guardian_pcm_stream_receiver import GuardianPCMStreamReceiver


class GuardianPCMWorkerError(RuntimeError):
    """PCM worker failed or was stopped."""


class GuardianPCMWorker:
    """Consume authenticated PCM frames without retaining audio or granting access.

    The frame consumer is the integration seam for a future VAD/ASR pipeline.
    The worker itself owns the receiver lifecycle, applies bounded frame
    delivery, and closes the stream on consumer failure or stop.
    """

    def __init__(
        self,
        receiver: GuardianPCMStreamReceiver,
        frame_consumer: Callable[[object], None],
        *,
        max_frames: int | None = None,
    ):
        if not isinstance(receiver, GuardianPCMStreamReceiver):
            raise TypeError("receiver must be GuardianPCMStreamReceiver")
        if not callable(frame_consumer):
            raise TypeError("frame_consumer must be callable")
        if max_frames is not None and (type(max_frames) is not int or max_frames < 1):
            raise ValueError("max_frames must be a positive integer")
        self._receiver = receiver
        self._consumer = frame_consumer
        self._max_frames = max_frames
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._running = False
        self._closed = False
        self._frames_processed = 0

    @property
    def frames_processed(self) -> int:
        with self._lock:
            return self._frames_processed

    @property
    def running(self) -> bool:
        with self._lock:
            return self._running and not self._closed

    def run(self) -> int:
        with self._lock:
            if self._closed:
                raise GuardianPCMWorkerError("PCM worker is closed")
            if self._running:
                raise GuardianPCMWorkerError("PCM worker is already running")
            self._running = True
        try:
            while not self._stop.is_set():
                if self._max_frames is not None and self.frames_processed >= self._max_frames:
                    break
                frame = self._receiver.read_frame()
                if self._stop.is_set():
                    break
                self._consumer(frame)
                with self._lock:
                    self._frames_processed += 1
            return self.frames_processed
        except Exception as exc:
            self._receiver.close()
            if isinstance(exc, GuardianPCMWorkerError):
                raise
            raise GuardianPCMWorkerError("PCM worker terminated after stream or consumer failure") from exc
        finally:
            self._receiver.close()
            with self._lock:
                self._running = False
                self._closed = True

    def stop(self) -> None:
        self._stop.set()
        self._receiver.close()

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
        self.stop()
