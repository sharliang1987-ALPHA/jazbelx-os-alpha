"""Compose the Guardian lifecycle snapshot adapter with the IPC publisher."""
from __future__ import annotations

from pathlib import Path

from guardian_lifecycle_snapshot_adapter import GuardianLifecycleSnapshotAdapter
from guardian_snapshot_ipc_publisher import GuardianSnapshotUnixPublisher
from guardian_snapshot_sequence_store import FileGuardianSequenceProvider


class GuardianSnapshotPublicationService:
    """Build and publish one current snapshot, returning only acknowledged sequence."""

    def __init__(
        self,
        adapter: GuardianLifecycleSnapshotAdapter,
        publisher: GuardianSnapshotUnixPublisher,
    ) -> None:
        if not isinstance(adapter, GuardianLifecycleSnapshotAdapter):
            raise TypeError("adapter must be a GuardianLifecycleSnapshotAdapter")
        if not isinstance(publisher, GuardianSnapshotUnixPublisher):
            raise TypeError("publisher must be a GuardianSnapshotUnixPublisher")
        self._adapter = adapter
        self._publisher = publisher

    @classmethod
    def from_persistent_state(
        cls,
        adapter: GuardianLifecycleSnapshotAdapter,
        socket_path: str | Path,
        sequence_state_path: str | Path,
        *,
        expected_peer_uid: int | None = None,
        timeout_seconds: float = GuardianSnapshotUnixPublisher.TIMEOUT_SECONDS,
    ) -> "GuardianSnapshotPublicationService":
        """Assemble a publisher with a durable sequence store.

        The caller must provision sequence_state_path's parent directory for
        the Guardian service identity before starting the service.
        """
        sequence_provider = FileGuardianSequenceProvider(sequence_state_path)
        publisher = GuardianSnapshotUnixPublisher(
            socket_path,
            sequence_provider,
            expected_peer_uid=expected_peer_uid,
            timeout_seconds=timeout_seconds,
        )
        return cls(adapter, publisher)

    def publish_current(self) -> int:
        snapshot = self._adapter.build_snapshot()
        return self._publisher.publish(snapshot)
