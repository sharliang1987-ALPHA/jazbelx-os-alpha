"""Composition root for the ALPHA Guardian desktop-session authority.

This service composes the existing lifecycle, logind resolver, authenticated
session-request socket, and liveness monitor. It does not grant audio consent,
start the voice host, or enforce PipeWire permissions.
"""
from __future__ import annotations

import threading
import time
from enum import Enum
from pathlib import Path
from typing import Callable

from guardian_authority_lifecycle import (
    GuardianAuthorityLifecycle,
    GuardianLifecycleError,
    GuardianLifecycleState,
)
from guardian_logind_session_resolver import LogindPeerSessionResolver
from guardian_session_binding_coordinator import GuardianSessionBindingCoordinator
from guardian_session_liveness_monitor import GuardianSessionLivenessMonitor
from guardian_lifecycle_snapshot_adapter import (
    GuardianLifecycleSnapshotAdapter,
    GuardianOSPermissionEvidence,
)
from guardian_snapshot_publication_service import GuardianSnapshotPublicationService
from pipewire_capability_probe import (
    PipeWireCapabilityProbe,
    PipeWireCapabilityState,
    PipeWireDeviceState,
)
from guardian_session_request_ipc_server import GuardianSessionRequestUnixServer


class GuardianAuthorityServiceState(str, Enum):
    NEW = "new"
    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"
    STOPPED = "stopped"
    FAILED = "failed"


class GuardianAuthorityServiceError(RuntimeError):
    """The composed Guardian authority service could not start or stop safely."""


class _UnavailablePipeWireProbe(PipeWireCapabilityProbe):
    """Guardian system service cannot inspect a user's PipeWire session."""

    def inspect(self):
        unavailable = PipeWireDeviceState(False, 0)
        return PipeWireCapabilityState(unavailable, unavailable)


class GuardianAuthorityService:
    """Own and supervise the desktop session authority's component lifecycle.

    UID, GID, socket path, and durable generation path are deployment inputs.
    This class deliberately does not guess account IDs or provision directories.
    """

    def __init__(
        self,
        *,
        socket_path: str | Path,
        generation_state_path: str | Path,
        expected_uid: int,
        allowed_gid: int,
        resolver=None,
        monitor_interval_seconds: float = 0.5,
        snapshot_socket_path: str | Path | None = None,
        snapshot_sequence_state_path: str | Path | None = None,
        permission_provider: Callable[[object], GuardianOSPermissionEvidence] | None = None,
        device_probe: PipeWireCapabilityProbe | None = None,
    ) -> None:
        if type(expected_uid) is not int or expected_uid < 0:
            raise ValueError("expected_uid must be a non-negative integer")
        if type(allowed_gid) is not int or allowed_gid < 0:
            raise ValueError("allowed_gid must be a non-negative integer")
        self._socket_path = socket_path
        self._generation_state_path = str(generation_state_path)
        self._expected_uid = expected_uid
        self._allowed_gid = allowed_gid
        self._resolver = resolver if resolver is not None else LogindPeerSessionResolver()
        if not callable(getattr(self._resolver, "resolve", None)):
            raise TypeError("resolver must provide resolve(peer_pid, peer_uid)")
        if (snapshot_socket_path is None) != (snapshot_sequence_state_path is None):
            raise ValueError("snapshot socket and sequence state paths must be provided together")
        self._snapshot_socket_path = snapshot_socket_path
        self._snapshot_sequence_state_path = snapshot_sequence_state_path
        if permission_provider is not None and not callable(permission_provider):
            raise TypeError("permission_provider must be callable")
        if device_probe is not None and not isinstance(device_probe, PipeWireCapabilityProbe):
            raise TypeError("device_probe must be a PipeWireCapabilityProbe")
        # Production defaults remain fail-closed. Trusted platform adapters may
        # be injected by the composition root once their OS enforcement is proven.
        self._permission_provider = permission_provider or (
            lambda _snapshot: GuardianOSPermissionEvidence(False, False, False)
        )
        self._device_probe = device_probe or _UnavailablePipeWireProbe()
        self._snapshot_publication = None
        self._snapshot_publication_error = None
        self._monitor_interval = monitor_interval_seconds
        self._lock = threading.RLock()
        self._state = GuardianAuthorityServiceState.NEW
        self._lifecycle = None
        self._coordinator = None
        self._server = None
        self._monitor = None
        self._server_thread = None
        self._server_error = None
        self._server_ready = threading.Event()
        self._server_terminated = threading.Event()

    @property
    def state(self):
        with self._lock:
            return self._state

    @property
    def lifecycle_snapshot(self):
        with self._lock:
            lifecycle = self._lifecycle
        return None if lifecycle is None else lifecycle.snapshot()

    @property
    def snapshot_publication_error(self):
        with self._lock:
            return self._snapshot_publication_error

    @property
    def server_error(self):
        with self._lock:
            return self._server_error

    def start(self) -> None:
        with self._lock:
            if self._state is not GuardianAuthorityServiceState.NEW:
                raise GuardianAuthorityServiceError("service can only be started once")
            self._state = GuardianAuthorityServiceState.STARTING

        lifecycle = None
        server = None
        monitor = None
        thread = None
        try:
            lifecycle = GuardianAuthorityLifecycle.from_persistent_generation_state(
                self._generation_state_path
            )
            with self._lock:
                self._lifecycle = lifecycle
            lifecycle.start()
            lifecycle.mark_ready()
            publication = None
            if self._snapshot_socket_path is not None:
                adapter = GuardianLifecycleSnapshotAdapter(
                    lifecycle,
                    self._permission_provider,
                    self._device_probe,
                    lambda: time.monotonic_ns() // 1_000_000,
                )
                publication = GuardianSnapshotPublicationService.from_persistent_state(
                    adapter,
                    self._snapshot_socket_path,
                    self._snapshot_sequence_state_path,
                    expected_peer_uid=self._expected_uid,
                )
                with self._lock:
                    self._snapshot_publication = publication
            coordinator = GuardianSessionBindingCoordinator(
                lifecycle, self._resolver, on_snapshot=self._publish_lifecycle_snapshot
            )
            server = GuardianSessionRequestUnixServer(
                self._socket_path,
                coordinator,
                expected_uid=self._expected_uid,
                allowed_gid=self._allowed_gid,
            )
            server.bind()
            thread = threading.Thread(
                target=self._serve,
                args=(server,),
                name="alpha-guardian-session-ipc",
                daemon=True,
            )
            thread.start()
            if not self._server_ready.wait(timeout=1.0):
                raise GuardianAuthorityServiceError("IPC server thread did not become ready")
            with self._lock:
                if self._server_error is not None or self._server_terminated.is_set():
                    raise GuardianAuthorityServiceError("IPC server terminated during startup")
            if publication is not None:
                self._try_publish_snapshot()
            monitor = GuardianSessionLivenessMonitor(
                coordinator,
                lambda: server.active_peer,
                interval_seconds=self._monitor_interval,
                on_session_lost=server.clear_active_peer,
            )
            monitor.start()
            with self._lock:
                self._lifecycle = lifecycle
                self._coordinator = coordinator
                self._server = server
                self._server_thread = thread
                self._monitor = monitor
                self._state = GuardianAuthorityServiceState.RUNNING
        except Exception as exc:
            if monitor is not None:
                try:
                    monitor.stop()
                except Exception:
                    pass
            if server is not None:
                server.close()
            if thread is not None and thread is not threading.current_thread():
                thread.join(timeout=2.0)
            if lifecycle is not None:
                try:
                    snapshot = lifecycle.snapshot()
                    if snapshot.state not in {
                        GuardianLifecycleState.STOPPED,
                        GuardianLifecycleState.FAILED,
                        GuardianLifecycleState.STOPPING,
                    }:
                        lifecycle.crashed("authority_service_start_failed")
                except Exception:
                    pass
            with self._lock:
                self._state = GuardianAuthorityServiceState.FAILED
                self._server_error = exc
            raise GuardianAuthorityServiceError(
                "Guardian authority service failed to start"
            ) from exc

    def _publish_lifecycle_snapshot(self, _snapshot) -> None:
        self._try_publish_snapshot()

    def _try_publish_snapshot(self) -> None:
        with self._lock:
            publication = self._snapshot_publication
        if publication is None:
            return
        try:
            publication.publish_current()
        except Exception as exc:
            # Missing desktop ingress is expected before the user session starts.
            # Keep authority transitions committed; voice remains fail-closed.
            with self._lock:
                self._snapshot_publication_error = exc
        else:
            with self._lock:
                self._snapshot_publication_error = None

    def _serve(self, server) -> None:
        self._server_ready.set()
        try:
            server.serve_forever()
        except Exception as exc:
            with self._lock:
                self._server_error = exc
                if self._state is GuardianAuthorityServiceState.RUNNING:
                    self._state = GuardianAuthorityServiceState.FAILED
        finally:
            self._server_terminated.set()

    def close(self) -> None:
        with self._lock:
            if self._state in {
                GuardianAuthorityServiceState.STOPPED,
                GuardianAuthorityServiceState.NEW,
            }:
                if self._state is GuardianAuthorityServiceState.NEW:
                    self._state = GuardianAuthorityServiceState.STOPPED
                return
            if self._state is GuardianAuthorityServiceState.STOPPING:
                return
            self._state = GuardianAuthorityServiceState.STOPPING
            monitor, server, thread = (
                self._monitor, self._server, self._server_thread
            )
            coordinator, lifecycle = self._coordinator, self._lifecycle

        errors = []
        if monitor is not None:
            try:
                monitor.stop()
            except Exception as exc:
                errors.append(exc)
        if coordinator is not None:
            try:
                coordinator.session_lost("authority_service_stopping")
            except GuardianLifecycleError:
                pass
            except Exception as exc:
                errors.append(exc)
        if server is not None:
            try:
                server.close()
            except Exception as exc:
                errors.append(exc)
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)
            if thread.is_alive():
                errors.append(GuardianAuthorityServiceError("IPC server thread did not stop"))

        if lifecycle is not None:
            try:
                snapshot = lifecycle.snapshot()
                if snapshot.state not in {
                    GuardianLifecycleState.STOPPED,
                    GuardianLifecycleState.FAILED,
                }:
                    lifecycle.stop()
                    lifecycle.mark_stopped()
            except Exception as exc:
                errors.append(exc)

        with self._lock:
            self._state = (
                GuardianAuthorityServiceState.FAILED
                if errors else GuardianAuthorityServiceState.STOPPED
            )
            if errors and self._server_error is None:
                self._server_error = errors[0]
        if errors:
            raise GuardianAuthorityServiceError(
                "Guardian authority service did not shut down cleanly"
            ) from errors[0]

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *_args):
        self.close()
