import socket
import threading
import time
import unittest

from alpha_energy_vad import AlphaEnergyVAD
from alpha_sherpa_streaming_asr import ASRTranscriptUpdate
from alpha_voice_input_pipeline import AlphaVoiceInputPipeline
from alpha_guardian_pcm_input_runtime import AlphaGuardianPCMInputRuntime, AlphaGuardianPCMInputRuntimeError
from guardian_pcm_transport_protocol import GuardianPCMFrame, encode_pcm_frame
from guardian_voice_gate import GuardianVoiceGate, GuardianVoiceSnapshot

class FakeASR:
    def __init__(self): self.frames=[]; self.closed=False
    def accept_frame(self, frame):
        self.frames.append(frame)
        return ASRTranscriptUpdate(frame.session_id, frame.generation, "spoken", False, len(self.frames)*10)
    def finish_utterance(self): return None
    def reset(self): self.frames.clear()
    def close(self): self.closed=True

class AlphaGuardianPCMInputRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.now=time.monotonic_ns()//1_000_000
        self.snapshot=GuardianVoiceSnapshot(True,True,True,True,True,True,True,True,self.now,4)
        self.gate=GuardianVoiceGate(clock_ms=lambda:self.now,max_snapshot_age_ms=5000)
        self.asr=FakeASR()
        self.updates=[]
        self.pipeline=AlphaVoiceInputPipeline(self.asr,vad=AlphaEnergyVAD(
            start_rms=500,stop_rms=250,silence_duration_ms=20,pre_roll_ms=0,
            min_speech_ms=10,max_utterance_ms=500),on_transcript=self.updates.append)
        self.left,self.right=socket.socketpair()
        self.runtime=AlphaGuardianPCMInputRuntime(socket_path="/unused/pcm.sock",
            expected_broker_uid=__import__("os").geteuid(),session_id="session-1",generation=4,
            snapshot_provider=lambda:self.snapshot,gate=self.gate,pipeline=self.pipeline,
            connection_factory=lambda:self.left,clock_ms=lambda:self.now,max_age_ms=5000,
            read_timeout_seconds=0.05,max_frames=2)

    def tearDown(self):
        self.runtime.close()
        self.left.close()
        self.right.close()

    def test_authenticates_and_processes_frames_through_pipeline(self):
        self.now=time.monotonic_ns()//1_000_000
        self.snapshot=GuardianVoiceSnapshot(True,True,True,True,True,True,True,True,self.now,4)
        errors=[]
        thread=threading.Thread(target=lambda: self._run(errors))
        thread.start()
        time.sleep(0.03)
        for sequence in range(2):
            self.now=time.monotonic_ns()//1_000_000
            frame=GuardianPCMFrame("session-1",4,sequence,self.now,16000,1,
                (900).to_bytes(2,"little",signed=True)*160)
            self.right.sendall(encode_pcm_frame(frame))
        thread.join(1)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors,[])
        self.assertEqual(len(self.updates),2)
        self.assertTrue(all(update.session_id == "session-1" for update in self.updates))

    def _run(self,errors):
        try: self.runtime.run()
        except Exception as exc: errors.append(exc)

    def test_denied_guardian_never_connects(self):
        self.snapshot=GuardianVoiceSnapshot(True,False,True,True,True,True,True,True,self.now,4)
        called=[]
        runtime=AlphaGuardianPCMInputRuntime(socket_path="/unused/pcm.sock",
            expected_broker_uid=__import__("os").geteuid(),session_id="session-1",generation=4,
            snapshot_provider=lambda:self.snapshot,gate=self.gate,pipeline=self.pipeline,
            connection_factory=lambda:called.append(True),clock_ms=lambda:self.now)
        with self.assertRaisesRegex(AlphaGuardianPCMInputRuntimeError,"denied"): runtime.run()
        self.assertEqual(called,[])

    def test_generation_change_fails_closed_during_stream(self):
        self.snapshot=GuardianVoiceSnapshot(True,True,True,True,True,True,True,True,self.now,4)
        errors=[]
        thread=threading.Thread(target=lambda:self._run(errors))
        thread.start(); time.sleep(0.03)
        self.snapshot=GuardianVoiceSnapshot(True,True,True,True,True,True,True,True,
            time.monotonic_ns()//1_000_000,5)
        self.right.sendall(encode_pcm_frame(GuardianPCMFrame("session-1",4,0,
            time.monotonic_ns()//1_000_000,16000,1,(900).to_bytes(2,"little",signed=True)*160)))
        thread.join(1)
        self.assertFalse(thread.is_alive())
        self.assertTrue(errors)
        self.assertEqual(self.asr.frames,[])

if __name__=="__main__": unittest.main()
