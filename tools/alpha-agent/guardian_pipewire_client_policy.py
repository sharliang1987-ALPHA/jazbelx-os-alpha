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
        return cls(uid=uid, gid=gid)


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

    def authorize(self, properties: Mapping[str, Any], action: VoiceAction | str,
                  snapshot: GuardianVoiceSnapshot) -> bool:
        identity = PipeWireClientIdentity.from_properties(properties)
        if identity.uid != self._voice_uid:
            raise PipeWireClientPolicyError("PipeWire client is not the isolated ALPHA voice worker")
        try:
            return self._gate.authorize(action, snapshot)
        except Exception as exc:
            raise PipeWireClientPolicyError("Guardian denied PipeWire audio access") from exc
