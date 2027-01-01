"""Compose the Guardian lifecycle snapshot adapter with the IPC publisher."""
from __future__ import annotations

from guardian_lifecycle_snapshot_adapter import GuardianLifecycleSnapshotAdapter
from guardian_snapshot_ipc_publisher import GuardianSnapshotUnixPublisher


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

    def publish_current(self) -> int:
        snapshot = self._adapter.build_snapshot()
        return self._publisher.publish(snapshot)
