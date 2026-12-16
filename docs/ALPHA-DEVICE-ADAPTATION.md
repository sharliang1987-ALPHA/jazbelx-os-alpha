# ALPHA OS — Device Adaptation Architecture

**Status:** approved engineering target; implementation is incremental.
**Scope:** desktop/laptop, tablet and mobile companion experiences.
**Principle:** one Alpha platform and identity, with device-specific interaction surfaces.

## 1. Objective

ALPHA must inspect the device environment at runtime and select an appropriate interaction profile and resource policy. It must not assume that every device has a keyboard, mouse, touchscreen, camera, microphone, GPU, battery, network connection or the same amount of memory.

Device detection is advisory and capability-based. A missing or unreadable hardware signal must never prevent boot or make the core OS unusable. Alpha must use conservative defaults when information is unavailable.

## 2. Product surfaces

| Surface | Primary interaction | Required adaptation |
|---|---|---|
| Desktop / laptop | keyboard, pointer, multi-window | full workspace, shortcuts, resizable panels, docking and external displays |
| Tablet | touch first; optional keyboard/pointer | large hit targets, adaptive navigation, split panes when space permits, portrait/landscape layouts |
| Mobile companion | touch first, constrained screen and power | compact navigation, notifications, session status, project/conversation access and approval/rejection of pending actions |
| Foldable / convertible | touch plus changing posture | re-evaluate layout on resize, rotation and posture changes without losing the active task |

The initial ALPHA OS image remains Debian amd64. Android/iOS mobile support is a companion client using the shared API contract; it is not represented as a native mobile OS image.

## 3. Shared Device Capability Profile

Create a versioned, privacy-conscious profile exposed through a local device-capability service and the common API.

Required fields:
- schema_version and profile_timestamp;
- device_class: desktop, laptop, tablet, mobile, convertible or unknown;
- architecture and OS/runtime identity;
- CPU logical core count and supported instruction features where safely discoverable;
- total and available memory;
- storage capacity/free space, without exposing file contents;
- graphics adapter/driver and acceleration availability where discoverable;
- display count, logical resolution, scale factor and orientation where available;
- input capabilities: keyboard, pointer, touch, stylus and game controller;
- battery presence, charge state and power-source state where available;
- connectivity state and metered status where available;
- camera, microphone, speaker and biometric capability presence only, never capture data during inventory;
- capability confidence and source for each detected value.

Do not collect serial numbers, MAC addresses, IMEI, precise location, user files, contact lists or biometric samples. Device identity and pairing credentials are separate security concerns and must not be included in this profile.

## 4. Adaptation engine

The adaptation engine consumes the capability profile and produces a presentation profile plus a resource policy.

### Presentation profile
- navigation mode: workspace, adaptive tablet, compact mobile;
- input mode: pointer, touch, keyboard-plus-touch;
- density: compact, comfortable, touch;
- layout: single pane, split pane, multi-window;
- orientation and resize response;
- accessibility preferences and system scaling.

### Resource policy
- AI execution: disabled, remote opt-in, small local model, accelerated local model;
- concurrency and background task limits;
- animation/effects budget;
- memory cache limits;
- update/download behavior on metered networks and low battery;
- thermal/power-aware task scheduling when trustworthy telemetry exists.

No large model, background download, cloud provider, camera, microphone or location access may be enabled merely because hardware supports it. Capability does not equal consent.

## 5. Shared ALPHA ASSISTANT contract

Desktop and mobile use the same authenticated Session Gateway and versioned API:
- GET /v1/device/status — authorized capability summary and connection state;
- GET /v1/projects — projects visible to the signed-in user;
- GET /v1/conversations?project_id=... — authorized conversation list;
- POST /v1/conversations — create a conversation;
- POST /v1/conversations/{id}/messages — send a message and receive stream events;
- GET /v1/approvals — actions awaiting human approval;
- POST /v1/approvals/{id}/decision — explicit approve/reject decision;
- POST /v1/devices/pair — one-time, expiring pairing flow.

Mobile is a companion control surface, not a privileged remote shell. It may review context and approve only the exact action, target and scope shown in the approval request. It cannot silently grant permanent permissions or inherit desktop administrator privileges.

## 6. Pairing, identity and transport security

- Pair with a short-lived, single-use code; never pair by scanning an unauthenticated permanent secret.
- Use TLS for network transport and authenticated sessions.
- Store mobile credentials in the platform secure storage.
- Allow per-device revocation and session expiry.
- Apply separate scopes for read, conversation, notification and approval capabilities.
- Require fresh confirmation for sensitive approvals; display action, resource, risk and expiration.
- Do not expose Jan or local model endpoints directly to the LAN.
- Offline changes must be queued as data only. Never replay pending commands, installs, deployments or destructive actions automatically after reconnect.

## 7. Implementation sequence

### D0 — Capability detection foundation
Implement a Linux capability collector using documented system interfaces. Emit a stable JSON profile. Missing permissions or missing files return unknown/null, not fatal errors. Add deterministic fixture-based unit tests.

### D1 — Desktop and laptop adaptation
Connect the profile to ALPHA ASSISTANT and the desktop shell. Add resize-aware layouts, input-mode detection, display scaling and laptop power awareness. Preserve keyboard and pointer access.

### D2 — Tablet experience
Deliver a touch-first adaptive interface with portrait/landscape support, large targets, responsive navigation and optional split view. Validate touch, stylus, keyboard and pointer combinations.

### D3 — Mobile companion
Implement the mobile client against the shared API. Start with sign-in/pairing, session status, projects, conversations, notifications and exact-scope approvals. Keep the mobile app independent of the Linux desktop UI toolkit.

### D4 — Cross-device continuity
Synchronize authorized project/conversation state, device presence and user preferences. Resolve conflicts explicitly; never auto-execute queued actions.

### D5 — Resource adaptation
Tune model selection, concurrency, caching, graphics effects and background work using measured device capabilities and thermal/power state. Publish measured hardware tiers rather than invented minimum requirements.

## 8. Acceptance tests

- Unknown or inaccessible hardware attributes never crash boot, login or Assistant startup.
- Desktop remains fully usable with keyboard and pointer.
- Touchscreen-only tablet can navigate and complete core Assistant tasks.
- Portrait/landscape rotation and window resizing preserve conversation state and unsent text.
- Mobile pairing expires, is single-use and can be revoked.
- A mobile device cannot approve an action outside the exact scope shown to the user.
- Losing network does not lose local work or trigger queued actions on reconnection.
- Low battery, low memory and metered connectivity reduce optional background work without disabling essential OS functions.
- Device inventory does not collect identifiers or sensor data beyond capability presence.
- CI tests run against synthetic profiles for desktop, laptop, tablet, mobile and unknown hardware.

## 9. Current status and boundaries

The existing platform architecture already defines ALPHA MOBILE as a future companion client and documents the shared API, pairing and approval contract. The current desktop Assistant is a Tkinter application with a fixed initial window size and is not yet a responsive multi-form-factor shell. The mobile application, capability collector, adaptation engine, device revocation flow and cross-device synchronization are not yet implemented.

This document defines the implementation target; it does not claim these capabilities are already available. The first implementation milestone is D0, followed by desktop integration. Tablet and mobile are then built against the same versioned contract.
