# Alpha Mobile Shell
Interfaz móvil nativa para el ecosistema JAZBELX OS, construida con Rust y Slint.
## Objetivo
Proporcionar una extensión ligera y de alto rendimiento del Alpha Agent (Debian) hacia dispositivos móviles Android (Moto G05 ARM64), actuando como panel de control y sentidos remotos.
## Build
```bash
cargo ndk -t arm64-v8a -o jniLibs build apk
cargo ndk -t arm64-v8a apk run
```
