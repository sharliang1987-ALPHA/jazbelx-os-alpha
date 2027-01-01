"""Guardian-frame to VAD-gated streaming ASR pipeline."""
from __future__ import annotations

from alpha_energy_vad import AlphaEnergyVAD
from alpha_sherpa_streaming_asr import ASRTranscriptUpdate
from guardian_pcm_transport_protocol import GuardianPCMFrame

class AlphaVoiceInputPipelineError(RuntimeError):
    pass

class AlphaVoiceInputPipeline:
    """Gate ASR with VAD and discard sub-threshold noise and revoked sessions."""
    def __init__(self, asr, *, vad=None, on_transcript=None):
        if not callable(getattr(asr, "accept_frame", None)) or not all(
            callable(getattr(asr, name, None)) for name in ("finish_utterance", "reset", "close")
        ):
            raise TypeError("asr must implement accept_frame, finish_utterance, reset and close")
        if vad is not None and not isinstance(vad, AlphaEnergyVAD):
            raise TypeError("vad must be AlphaEnergyVAD")
        if on_transcript is not None and not callable(on_transcript):
            raise TypeError("on_transcript must be callable")
        self._asr = asr
        self._vad = vad or AlphaEnergyVAD()
        self._on_transcript = on_transcript
        self._closed = False
        self._asr_context = None

    @property
    def active(self):
        return self._vad.active

    def _publish(self, update, updates):
        if update is None:
            return
        if not isinstance(update, ASRTranscriptUpdate):
            raise AlphaVoiceInputPipelineError("ASR returned an invalid transcript update")
        updates.append(update)
        if self._on_transcript is not None:
            self._on_transcript(update)

    def process_frame(self, frame: GuardianPCMFrame):
        if self._closed:
            raise AlphaVoiceInputPipelineError("voice input pipeline is closed")
        if not isinstance(frame, GuardianPCMFrame):
            raise AlphaVoiceInputPipelineError("input must be a GuardianPCMFrame")
        if frame.channels != 1 or frame.sample_rate_hz != 16000:
            raise AlphaVoiceInputPipelineError("voice pipeline requires mono PCM16LE at 16000 Hz")
        identity = (frame.session_id, frame.generation)
        was_active = self._vad.active
        same_active_context = was_active and self._asr_context == identity
        updates = []
        try:
            if same_active_context:
                partial = self._asr.accept_frame(frame)
            else:
                partial = None
                if self._asr_context is not None and self._asr_context != identity:
                    self._asr.reset()
                    self._asr_context = None
            segment = self._vad.process(frame)
            if self._vad.active and not same_active_context:
                self._asr.reset()
                self._asr_context = identity
                partial = None
                for buffered_frame in self._vad.active_frames:
                    partial = self._asr.accept_frame(buffered_frame)
            if segment is not None:
                if segment.speech_frames and self._asr_context == identity:
                    final = self._asr.finish_utterance()
                    self._publish(final, updates)
                else:
                    self._asr.reset()
                self._asr_context = None
                return tuple(updates)
            if self._vad.active and self._asr_context == identity:
                if (self._vad.last_frame_speech
                        and self._vad.speech_duration_ms >= self._vad.min_speech_duration_ms):
                    self._publish(partial, updates)
            elif not self._vad.active and self._asr_context is not None:
                self._asr.reset()
                self._asr_context = None
            return tuple(updates)
        except Exception as exc:
            self.reset()
            if isinstance(exc, AlphaVoiceInputPipelineError):
                raise
            raise AlphaVoiceInputPipelineError("voice input pipeline failed closed") from exc

    def reset(self):
        self._vad.reset()
        self._asr.reset()
        self._asr_context = None

    def close(self):
        if self._closed:
            return
        self.reset()
        self._asr.close()
        self._closed = True
