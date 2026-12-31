# ALPHA offline voice setup

Voice is an optional desktop capability. It is not installed in the minimal OS image by default.

## Runtime dependencies

- Python package: `vosk`
- Python package: `sounddevice`
- OS package: `espeak-ng`
- A Vosk Spanish acoustic model installed at `/usr/share/alpha/voice-model`

Install the Python packages in the system Python environment used by the desktop assistant. Install the audio backend and microphone permissions using the distribution package manager. The Vosk model must be unpacked as a directory at the configured path; do not put an archive there.

## Resource policy

Do not install PyTorch or a neural language model to enable speech recognition. Vosk is an independent speech-to-text component. The ALPHA runtime remains the authority that processes recognized text. The wake word is not speaker authentication.

## Current limitations

The listener uses a blocking audio stream in a daemon thread. Microphone device selection, acoustic calibration, background-noise rejection, model packaging, and physical-device testing remain pending. Do not describe voice activation as production-ready until these tests pass.
