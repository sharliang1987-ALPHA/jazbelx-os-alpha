"""Fail-closed composition root for ALPHA desktop voice output.

Voice is enabled only when an administrator explicitly configures a local
Piper model, the isolated worker dependency exists, PipeWire is installed, and
the Guardian service/group are present. No permission is inferred here.
"""
from __future__ import annotations

import configparser
import grp
import importlib.util
import os
import pwd
import shutil
import time
from pathlib import Path

from alpha_voice_runtime import AlphaVoiceRuntime
from alpha_voice_service_host import AlphaVoiceServiceHost
from audio_expression_bridge import AudioExpressionBridge
from audio_output_pump import AudioOutputPump, PCMOutputFormat
from alpha_expression_runtime import AlphaExpressionRuntime
from guardian_event_adapter import GuardianEventAdapter
from guardian_session_request_client import GuardianSessionRequestClient
from guardian_tts_revocation import GuardianTTSRevocationRegistry
from guardian_voice_gate import GuardianVoiceGate, VoiceAction
from guardian_voice_snapshot_provider import GuardianVoiceSnapshotStore
from pipewire_pcm_sink import PipeWirePCMSink
from tts_worker_supervisor import TTSWorkerConfig, TTSWorkerSupervisor
from voice_session_coordinator import VoiceSessionCoordinator


DEFAULT_CONFIG = Path("/etc/alpha/voice.conf")
WORKER_SCRIPT = Path("/usr/lib/alpha/tts_worker_process.py")
GUARDIAN_SOCKET = Path("/run/alpha-guardian/session.sock")
SNAPSHOT_BASE = Path("/run/alpha-voice")


class AlphaVoiceBootstrapError(RuntimeError):
    """The installed desktop voice runtime cannot be safely composed."""


def resolve_guardian_service_identity(*, desktop_uid: int | None = None) -> tuple[int, int]:
    """Resolve the dedicated Guardian UID/GID; never assume numeric identities."""
    if desktop_uid is None:
        desktop_uid = os.getuid()
    if type(desktop_uid) is not int or desktop_uid < 0:
        raise AlphaVoiceBootstrapError("UID de escritorio inválido.")
    try:
        group = grp.getgrnam("alpha-guardian")
        account = pwd.getpwnam("alpha-guardian")
    except KeyError as exc:
        raise AlphaVoiceBootstrapError("No existe la identidad de servicio alpha-guardian.") from exc
    guardian_uid, guardian_gid = account.pw_uid, group.gr_gid
    if (type(guardian_uid) is not int or guardian_uid < 0
            or type(guardian_gid) is not int or guardian_gid < 0
            or guardian_uid == desktop_uid or account.pw_gid != guardian_gid):
        raise AlphaVoiceBootstrapError("La identidad de Guardian no está aislada del usuario de escritorio.")
    return guardian_uid, guardian_gid



def resolve_voice_worker_identity(*, desktop_uid: int | None = None) -> tuple[int, int]:
    """Resolve and validate the dedicated non-login alpha-voice identity."""
    if desktop_uid is None:
        desktop_uid = os.getuid()
    if type(desktop_uid) is not int or desktop_uid < 0:
        raise AlphaVoiceBootstrapError("UID de escritorio inválido.")
    try:
        group = grp.getgrnam("alpha-voice")
        account = pwd.getpwnam("alpha-voice")
    except KeyError as exc:
        raise AlphaVoiceBootstrapError("No existe la identidad de servicio alpha-voice.") from exc
    if (type(account.pw_uid) is not int or account.pw_uid < 1
            or type(group.gr_gid) is not int or group.gr_gid < 1
            or account.pw_uid == desktop_uid
            or account.pw_gid != group.gr_gid
            or account.pw_dir != "/nonexistent"
            or account.pw_shell != "/usr/sbin/nologin"):
        raise AlphaVoiceBootstrapError("La identidad alpha-voice no cumple el contrato de aislamiento.")
    try:
        privileged = {grp.getgrnam(name).gr_gid for name in ("audio", "alpha-guardian")}
    except KeyError as exc:
        raise AlphaVoiceBootstrapError("No se pudieron verificar los grupos privilegiados de audio.") from exc
    if account.pw_gid in privileged:
        raise AlphaVoiceBootstrapError("alpha-voice no puede usar un grupo privilegiado como grupo primario.")
    for entry in grp.getgrall():
        if entry.gr_gid in privileged and account.pw_name in entry.gr_mem:
            raise AlphaVoiceBootstrapError("alpha-voice pertenece a un grupo privilegiado.")
    return account.pw_uid, group.gr_gid


def create_voice_runtime(config_path: str | Path = DEFAULT_CONFIG) -> AlphaVoiceRuntime:
    config = configparser.ConfigParser(interpolation=None)
    path = Path(config_path)
    if not config.read(path):
        raise AlphaVoiceBootstrapError("No existe /etc/alpha/voice.conf; voz local permanece deshabilitada.")
    if not config.has_section("voice"):
        raise AlphaVoiceBootstrapError("La configuración [voice] no existe.")
    section = config["voice"]
    if section.getboolean("enabled", fallback=False) is not True:
        raise AlphaVoiceBootstrapError("La voz local no está habilitada por configuración.")
    provider_id = section.get("provider_id", fallback="piper-tts").strip()
    if provider_id != "piper-tts":
        raise AlphaVoiceBootstrapError("El proveedor configurado no está habilitado para el escritorio.")
    model_path = Path(section.get("model_path", fallback="").strip())
    if not model_path.is_absolute() or not model_path.is_file() or model_path.suffix.lower() != ".onnx":
        raise AlphaVoiceBootstrapError("El modelo Piper local debe ser un archivo ONNX existente.")
    sample_rate = section.getint("sample_rate_hz", fallback=22050)
    channels = section.getint("channels", fallback=1)
    try:
        audio_format = PCMOutputFormat(sample_rate_hz=sample_rate, channels=channels)
    except ValueError as exc:
        raise AlphaVoiceBootstrapError("Formato PCM configurado no compatible.") from exc
    if not WORKER_SCRIPT.is_file():
        raise AlphaVoiceBootstrapError("No está instalado el proceso aislado de TTS.")
    if importlib.util.find_spec("piper_tts") is None:
        raise AlphaVoiceBootstrapError("Piper no está instalado en el intérprete del worker.")
    if shutil.which("/usr/bin/pw-cat") is None:
        raise AlphaVoiceBootstrapError("PipeWire pw-cat no está disponible.")
    guardian_uid, guardian_gid = resolve_guardian_service_identity()
    voice_uid, voice_gid = resolve_voice_worker_identity()
    uid = os.getuid()
    user_socket_dir = SNAPSHOT_BASE / str(uid)
    snapshot_path = user_socket_dir / "guardian-snapshot.sock"
    event_path = user_socket_dir / "guardian-events.sock"
    worker_snapshot_path = Path("/run/alpha-voice-worker") / str(uid) / "guardian-snapshot.sock"
    clock_ms = lambda: time.monotonic_ns() // 1_000_000
    store = GuardianVoiceSnapshotStore(
        expected_uid=guardian_uid, clock_ms=clock_ms, max_age_ms=1500
    )
    gate = GuardianVoiceGate(clock_ms=clock_ms, max_snapshot_age_ms=1500)
    expression = AlphaExpressionRuntime(
        lambda plan: gate.authorize_expression_plan(plan, store()),
        clock_ms=clock_ms,
    )
    expression.transition("initializing")
    expression.transition("ready")
    expression_bridge = AudioExpressionBridge(expression, clock_ms=clock_ms)
    event_adapter = GuardianEventAdapter(
        gate, expression_bridge, clock_ms=clock_ms, expected_source="guardian-daemon"
    )
    registry = GuardianTTSRevocationRegistry()
    host = AlphaVoiceServiceHost(
        socket_path=event_path,
        snapshot_socket_path=snapshot_path,
        snapshot_store=store,
        event_adapter=event_adapter,
        revocation_registry=registry,
        expected_uid=guardian_uid,
        allowed_gid=guardian_gid,
        snapshot_access_group_name="alpha-guardian",
        worker_snapshot_socket_path=worker_snapshot_path,
        worker_snapshot_expected_uid=voice_uid,
        worker_snapshot_allowed_gid=voice_gid,
        worker_snapshot_group_name="alpha-voice",
    )
    worker_config = TTSWorkerConfig(
        provider_id=provider_id,
        model_path=str(model_path),
        worker_script=str(WORKER_SCRIPT),
    )

    def worker_factory():
        return TTSWorkerSupervisor({provider_id: worker_config})

    coordinator = VoiceSessionCoordinator(
        gate, registry, worker_factory, store, clock_ms=clock_ms
    )

    def output_pump_factory():
        sink = PipeWirePCMSink(audio_format)
        def authorize(_session_id):
            try:
                return gate.authorize(VoiceAction.SPEAK, store())
            except Exception:
                return False
        return AudioOutputPump(sink, authorize, audio_format=audio_format)

    authority = GuardianSessionRequestClient(GUARDIAN_SOCKET)
    return AlphaVoiceRuntime(
        host=host,
        coordinator=coordinator,
        output_pump_factory=output_pump_factory,
        provider_id=provider_id,
        session_authority=authority,
    )
