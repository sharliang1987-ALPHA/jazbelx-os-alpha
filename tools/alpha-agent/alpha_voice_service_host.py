"""Lifecycle host for ALPHA's Guardian-authenticated voice output path."""
from __future__ import annotations
import threading
import time
from enum import Enum
from pathlib import Path
from typing import Callable
from audio_output_pump import AudioOutputPump
from alpha_voice_playback_controller import AlphaVoicePlaybackController, VoicePlaybackState
from guardian_event_adapter import GuardianEventAdapter
from guardian_ipc_server import GuardianUnixIPCServer
from guardian_tts_revocation import GuardianTTSRevocationRegistry
from guardian_snapshot_ipc_server import GuardianSnapshotUnixIPCServer
from guardian_snapshot_query_ipc import GuardianSnapshotUnixQueryServer
from guardian_snapshot_socket_directory import provision_snapshot_socket_directory
from guardian_voice_snapshot_provider import GuardianVoiceSnapshotStore
from voice_session_coordinator import VoiceSynthesisSession

class AlphaVoiceHostError(RuntimeError):
    pass

class AlphaVoiceHostState(str, Enum):
    NEW = "new"
    RUNNING = "running"
    STOPPING = "stopping"
    STOPPED = "stopped"
    FAILED = "failed"

class AlphaVoiceServiceHost:
    """Own the authenticated Guardian IPC ingress and playback controllers."""
    def __init__(self, *, socket_path: str | Path, event_adapter: GuardianEventAdapter,
                 revocation_registry: GuardianTTSRevocationRegistry, expected_uid: int,
                 allowed_gid: int | None = None,
                 on_playback_state: Callable[[str, VoicePlaybackState], None] | None = None,
                 join_timeout_seconds: float = 2.0,
                 snapshot_socket_path: str | Path | None = None,
                 snapshot_store: GuardianVoiceSnapshotStore | None = None,
                 snapshot_access_group_name: str = "alpha-guardian",
                 worker_snapshot_socket_path: str | Path | None = None,
                 worker_snapshot_expected_uid: int | None = None,
                 worker_snapshot_allowed_gid: int | None = None,
                 worker_snapshot_group_name: str = "alpha-voice"):
        if not isinstance(event_adapter, GuardianEventAdapter):
            raise TypeError("event_adapter must be a GuardianEventAdapter")
        if not isinstance(revocation_registry, GuardianTTSRevocationRegistry):
            raise TypeError("revocation_registry must be a GuardianTTSRevocationRegistry")
        if on_playback_state is not None and not callable(on_playback_state):
            raise TypeError("on_playback_state must be callable")
        if (isinstance(join_timeout_seconds, bool) or not isinstance(join_timeout_seconds, (int, float))
                or join_timeout_seconds <= 0):
            raise ValueError("join_timeout_seconds must be positive")
        if (snapshot_socket_path is None) != (snapshot_store is None):
            raise ValueError("snapshot_socket_path and snapshot_store must be provided together")
        if snapshot_store is not None and not isinstance(snapshot_store, GuardianVoiceSnapshotStore):
            raise TypeError("snapshot_store must be a GuardianVoiceSnapshotStore")
        self._socket_path = Path(socket_path)
        self._snapshot_socket_path = Path(snapshot_socket_path) if snapshot_socket_path is not None else None
        if not isinstance(snapshot_access_group_name, str) or not snapshot_access_group_name:
            raise ValueError("snapshot_access_group_name is required")
        self._snapshot_store = snapshot_store
        self._snapshot_access_group_name = snapshot_access_group_name
        worker_fields = (worker_snapshot_socket_path, worker_snapshot_expected_uid, worker_snapshot_allowed_gid)
        if any(value is not None for value in worker_fields) and not all(value is not None for value in worker_fields):
            raise ValueError("worker snapshot path, UID and GID must be provided together")
        if worker_snapshot_socket_path is not None:
            if snapshot_store is None:
                raise ValueError("worker snapshot query requires the trusted snapshot store")
            if type(worker_snapshot_expected_uid) is not int or worker_snapshot_expected_uid < 1:
                raise ValueError("worker snapshot UID must be a positive system UID")
            if type(worker_snapshot_allowed_gid) is not int or worker_snapshot_allowed_gid < 1:
                raise ValueError("worker snapshot GID must be a positive system GID")
            if not isinstance(worker_snapshot_group_name, str) or not worker_snapshot_group_name:
                raise ValueError("worker snapshot group name is required")
        self._worker_snapshot_socket_path = Path(worker_snapshot_socket_path) if worker_snapshot_socket_path is not None else None
        self._worker_snapshot_expected_uid = worker_snapshot_expected_uid
        self._worker_snapshot_allowed_gid = worker_snapshot_allowed_gid
        self._worker_snapshot_group_name = worker_snapshot_group_name
        self._adapter, self._registry = event_adapter, revocation_registry
        self._expected_uid, self._allowed_gid = expected_uid, allowed_gid
        self._on_playback_state = on_playback_state
        self._join_timeout = float(join_timeout_seconds)
        self._lock = threading.RLock()
        self._state = AlphaVoiceHostState.NEW
        self._server = None
        self._server_thread = None
        self._snapshot_server = None
        self._snapshot_server_thread = None
        self._worker_snapshot_server = None
        self._worker_snapshot_server_thread = None
        self._server_error = None
        self._controllers: dict[str, AlphaVoicePlaybackController] = {}

    @property
    def state(self):
        with self._lock:
            return self._state

    @property
    def server_error(self):
        with self._lock:
            return self._server_error

    @property
    def snapshot_provider(self):
        """Callable fail-closed Guardian snapshot source for voice response bridges."""
        if self._snapshot_store is None:
            raise AlphaVoiceHostError("Guardian snapshot IPC is not configured")
        return self._snapshot_store

    @property
    def active_playbacks(self):
        with self._lock:
            return tuple(sorted(self._controllers))

    def start(self):
        with self._lock:
            if self._state is not AlphaVoiceHostState.NEW:
                raise AlphaVoiceHostError("voice host can only be started once")
            server = GuardianUnixIPCServer(
                self._socket_path, self._adapter, expected_uid=self._expected_uid,
                allowed_gid=self._allowed_gid, on_verified_event=self._registry)
            snapshot_server = None
            worker_snapshot_server = None
            try:
                if self._snapshot_store is not None and self._allowed_gid is not None:
                    directory = provision_snapshot_socket_directory(
                        self._snapshot_socket_path.parent.parent,
                        group_name=self._snapshot_access_group_name,
                    )
                    if directory != self._snapshot_socket_path.parent:
                        raise AlphaVoiceHostError("snapshot socket path does not match the provisioned desktop UID directory")
                    if self._socket_path.parent != directory:
                        raise AlphaVoiceHostError("Guardian event and snapshot sockets must share the secured desktop directory")
                server.bind()
                if self._snapshot_store is not None:
                    snapshot_server = GuardianSnapshotUnixIPCServer(
                        self._snapshot_socket_path, self._snapshot_store,
                        expected_uid=self._expected_uid, allowed_gid=self._allowed_gid,
                        on_snapshot=self._on_guardian_snapshot)
                    snapshot_server.bind()
                if self._worker_snapshot_socket_path is not None:
                    worker_directory = provision_snapshot_socket_directory(
                        self._worker_snapshot_socket_path.parent.parent,
                        group_name=self._worker_snapshot_group_name,
                    )
                    if worker_directory != self._worker_snapshot_socket_path.parent:
                        raise AlphaVoiceHostError("worker snapshot socket path does not match the provisioned desktop UID directory")
                    worker_snapshot_server = GuardianSnapshotUnixQueryServer(
                        self._worker_snapshot_socket_path, self._snapshot_store,
                        expected_uid=self._worker_snapshot_expected_uid,
                        allowed_gid=self._worker_snapshot_allowed_gid,
                    )
                    worker_snapshot_server.bind()
            except Exception:
                server.close()
                if snapshot_server is not None:
                    snapshot_server.close()
                if worker_snapshot_server is not None:
                    worker_snapshot_server.close()
                self._state = AlphaVoiceHostState.FAILED
                raise
            self._server = server
            self._snapshot_server = snapshot_server
            self._worker_snapshot_server = worker_snapshot_server
            thread = threading.Thread(target=self._serve, name="alpha-guardian-events-ipc", daemon=True)
            self._server_thread = thread
            snapshot_thread = None
            if snapshot_server is not None:
                snapshot_thread = threading.Thread(
                    target=self._serve_snapshots, name="alpha-guardian-snapshots-ipc", daemon=True)
                self._snapshot_server_thread = snapshot_thread
            worker_snapshot_thread = None
            if worker_snapshot_server is not None:
                worker_snapshot_thread = threading.Thread(
                    target=self._serve_worker_snapshots, name="alpha-voice-worker-snapshot-query-ipc", daemon=True)
                self._worker_snapshot_server_thread = worker_snapshot_thread
            self._state = AlphaVoiceHostState.RUNNING
            try:
                thread.start()
                if snapshot_thread is not None:
                    snapshot_thread.start()
                if worker_snapshot_thread is not None:
                    worker_snapshot_thread.start()
            except Exception:
                server.close()
                if snapshot_server is not None:
                    snapshot_server.close()
                if worker_snapshot_server is not None:
                    worker_snapshot_server.close()
                self._state = AlphaVoiceHostState.FAILED
                raise

    def _on_guardian_snapshot(self, snapshot):
        """Immediately interrupt output when Guardian withdraws a required capability."""
        permitted = bool(
            snapshot.guardian_healthy
            and snapshot.user_consent
            and snapshot.speaker_permission
            and snapshot.speaker_available
            and snapshot.renderer_permission
            and snapshot.renderer_available
        )
        if permitted:
            return
        # Revoke model workers first, then stop any output pump that may be
        # blocked in a device write. Both operations are fail-closed.
        self._registry.revoke_all()
        with self._lock:
            controllers = tuple(self._controllers.values())
        for controller in controllers:
            controller.stop()

    def _serve(self):
        try:
            server = self._server
            if server is not None:
                server.serve_forever()
        except Exception as exc:
            with self._lock:
                if self._state is AlphaVoiceHostState.RUNNING:
                    self._server_error = exc
                    self._state = AlphaVoiceHostState.FAILED

    def _serve_snapshots(self):
        try:
            server = self._snapshot_server
            if server is not None:
                server.serve_forever()
        except Exception as exc:
            with self._lock:
                if self._state is AlphaVoiceHostState.RUNNING:
                    self._server_error = exc
                    self._state = AlphaVoiceHostState.FAILED

    def _serve_worker_snapshots(self):
        try:
            server = self._worker_snapshot_server
            if server is not None:
                server.serve_forever()
        except Exception as exc:
            with self._lock:
                if self._state is AlphaVoiceHostState.RUNNING:
                    self._server_error = exc
                    self._state = AlphaVoiceHostState.FAILED

    def start_playback(self, session: VoiceSynthesisSession, pump: AudioOutputPump):
        if not isinstance(session, VoiceSynthesisSession):
            raise TypeError("session must be a VoiceSynthesisSession")
        if not isinstance(pump, AudioOutputPump):
            raise TypeError("pump must be an AudioOutputPump")
        with self._lock:
            if self._state is not AlphaVoiceHostState.RUNNING:
                raise AlphaVoiceHostError("Guardian voice host is not running")
            if self._snapshot_store is not None:
                try:
                    self._snapshot_store()
                except Exception as exc:
                    raise AlphaVoiceHostError("trusted Guardian snapshot is unavailable") from exc
            session_id = session.session_id
            if session_id in self._controllers:
                raise AlphaVoiceHostError("playback already exists for this session")
            def state_changed(state):
                if state in {VoicePlaybackState.COMPLETED, VoicePlaybackState.STOPPED,
                             VoicePlaybackState.FAILED, VoicePlaybackState.CLOSED}:
                    with self._lock:
                        self._controllers.pop(session_id, None)
                if self._on_playback_state is not None:
                    try:
                        self._on_playback_state(session_id, state)
                    except Exception:
                        pass
            controller = AlphaVoicePlaybackController(
                on_state=state_changed, revocation_registry=self._registry)
            self._controllers[session_id] = controller
            try:
                controller.start(session, pump)
            except Exception:
                self._controllers.pop(session_id, None)
                raise
            return controller

    def stop_playback(self, session_id: str) -> bool:
        """Stop one host-owned playback controller without exposing its registry."""
        if not isinstance(session_id, str) or not session_id:
            raise ValueError("session_id is required")
        with self._lock:
            controller = self._controllers.get(session_id)
        if controller is None:
            return False
        return controller.stop()

    def close(self):
        with self._lock:
            if self._state in {AlphaVoiceHostState.STOPPED, AlphaVoiceHostState.STOPPING}:
                return
            self._state = AlphaVoiceHostState.STOPPING
            server, thread = self._server, self._server_thread
            snapshot_server, snapshot_thread = self._snapshot_server, self._snapshot_server_thread
            worker_snapshot_server, worker_snapshot_thread = self._worker_snapshot_server, self._worker_snapshot_server_thread
            controllers = tuple(self._controllers.values())
        deadline = time.monotonic() + self._join_timeout
        if server is not None:
            server.close()
        if snapshot_server is not None:
            snapshot_server.close()
        if worker_snapshot_server is not None:
            worker_snapshot_server.close()
        for controller in controllers:
            controller.close()
        workers_stopped = all(
            controller.wait(timeout=max(0.0, deadline - time.monotonic()))
            for controller in controllers
        )
        for worker_thread in (thread, snapshot_thread, worker_snapshot_thread):
            if worker_thread is not None and worker_thread is not threading.current_thread():
                worker_thread.join(timeout=max(0.0, deadline - time.monotonic()))
        with self._lock:
            self._controllers.clear()
            server_stopped = all(t is None or not t.is_alive() for t in (thread, snapshot_thread, worker_snapshot_thread))
            if not workers_stopped or not server_stopped:
                self._server_error = AlphaVoiceHostError("voice host workers did not stop before timeout")
                self._state = AlphaVoiceHostState.FAILED
            else:
                self._state = AlphaVoiceHostState.STOPPED

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *_args):
        self.close()
