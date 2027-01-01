"""One-request ALPHA TTS worker process. No playback or device access."""
from __future__ import annotations
import argparse, os, socket, sys
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from tts_contract import SynthesisRequest
from tts_provider_adapters import PiperTTSProvider, VoxCPM2TTSProvider
from tts_worker_protocol import TTSProtocolError, decode_request, encode_audio_chunk, read_frame, write_frame


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--socket-fd", type=int, required=True)
    parser.add_argument("--provider-id", choices=("piper-tts", "voxcpm2"), required=True)
    parser.add_argument("--model-path", required=True)
    args = parser.parse_args()
    if args.socket_fd < 0 or not os.path.isabs(args.model_path):
        return 64
    channel = socket.socket(fileno=args.socket_fd)
    provider = None
    try:
        request = decode_request(read_frame(channel))
        if request.provider_id != args.provider_id:
            return 65
        if args.provider_id == "piper-tts":
            provider = PiperTTSProvider.load_local(args.model_path)
        else:
            provider = VoxCPM2TTSProvider.load_local(args.model_path)
        metadata, chunks = provider.synthesize(SynthesisRequest(request.request_id, request.text))
        if metadata.request_id != request.request_id or metadata.provider_id != args.provider_id:
            return 66
        for chunk in chunks:
            write_frame(channel, encode_audio_chunk(chunk))
        return 0
    except (OSError, ValueError, RuntimeError, TTSProtocolError):
        return 70
    finally:
        close = getattr(provider, "close", None)
        if callable(close):
            close()
        channel.close()


if __name__ == "__main__":
    raise SystemExit(main())
