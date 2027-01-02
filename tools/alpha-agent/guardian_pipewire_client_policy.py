"""Trusted PipeWire client identity contract for ALPHA microphone isolation.

This is the testable policy boundary consumed by the future WirePlumber hook.
It is not itself a PipeWire enforcement plugin. Only pipewire.sec.* properties
are accepted as client identity; application-supplied labels are ignored.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Any

from guardian_voice_gate import GuardianVoiceGate, GuardianVoiceSnapshot, VoiceAction


class PipeWireClientPolicyError(PermissionError):
    """A PipeWire client could not be trusted or authorized."""


@dataclass(frozen=True)
class PipeWireClientIdentity:
    uid: int
    gid: int
    pid: int | None = None

    @classmethod
    def from_properties(cls, properties: Mapping[str, Any]) -> "PipeWireClientIdentity":
        if not isinstance(properties, Mapping):
            raise PipeWireClientPolicyError("PipeWire client properties are unavailable")
        uid = properties.get("pipewire.sec.uid")
        gid = properties.get("pipewire.sec.gid")
        if isinstance(uid, str) and uid.isascii() and uid.isdecimal():
            uid = int(uid)
        if isinstance(gid, str) and gid.isascii() and gid.isdecimal():
            gid = int(gid)
        if type(uid) is not int or uid < 0 or type(gid) is not int or gid < 0:
            raise PipeWireClientPolicyError("trusted PipeWire peer credentials are missing")
        pid = properties.get("pipewire.sec.pid")
        if isinstance(pid, str) and pid.isascii() and pid.isdecimal():
            pid = int(pid)
        if pid is not None and (type(pid) is not int or pid < 1):
            raise PipeWireClientPolicyError("trusted PipeWire peer PID is malformed")
        return cls(uid=uid, gid=gid, pid=pid)


class GuardianPipeWireClientPolicy:
    """Allow audio only to the isolated ALPHA voice worker with fresh Guardian authority."""

    def __init__(self, *, voice_worker_uid: int, gate: GuardianVoiceGate):
        if type(voice_worker_uid) is not int or voice_worker_uid < 1:
            raise ValueError("voice_worker_uid must be a positive system UID")
        if not isinstance(gate, GuardianVoiceGate):
            raise TypeError("gate must be a GuardianVoiceGate")
        self._voice_uid = voice_worker_uid
        self._gate = gate

    @property
    def voice_worker_uid(self) -> int:
        return self._voice_uid

    def authorize_capture(self, properties: Mapping[str, Any], action: VoiceAction | str,
                          snapshot: GuardianVoiceSnapshot, *, expected_uid: int,
                          expected_pid: int) -> bool:
        """Authorize one capture process, not every app sharing the desktop UID.

        expected_pid must come from a trusted, live Guardian/launcher binding for
        this session generation. Never derive it from application.* properties.
        This is a policy primitive; WirePlumber enforcement is still required.
        """
        if type(expected_uid) is not int or expected_uid < 1:
            raise PipeWireClientPolicyError("trusted capture UID is invalid")
        if type(expected_pid) is not int or expected_pid < 1:
            raise PipeWireClientPolicyError("trusted capture PID is invalid")
        identity = PipeWireClientIdentity.from_properties(properties)
        if identity.uid != expected_uid or identity.pid != expected_pid:
            raise PipeWireClientPolicyError("PipeWire client is not the Guardian-bound capture process")
        try:
            return self._gate.authorize(action, snapshot)
        except Exception as exc:
            raise PipeWireClientPolicyError("Guardian denied PipeWire capture access") from exc

    def authorize(self, properties: Mapping[str, Any], action: VoiceAction | str,
                  snapshot: GuardianVoiceSnapshot) -> bool:
        identity = PipeWireClientIdentity.from_properties(properties)
        if identity.uid != self._voice_uid:
            raise PipeWireClientPolicyError("PipeWire client is not the isolated ALPHA voice worker")
        try:
            return self._gate.authorize(action, snapshot)
        except Exception as exc:
            raise PipeWireClientPolicyError("Guardian denied PipeWire audio access") from exc
