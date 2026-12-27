# ALPHA — voice-first interaction and autonomous environment control v1

Status: architecture requirement and acceptance contract. ALPHA is intended to have broad, extensible work capabilities with risk-based permissions. Voice capture, speech recognition, speech synthesis, mobile client, and autonomous OS action integration are not implemented or validated by this document.

## Product decision

ALPHA is voice-first across desktop and mobile. Text remains available as a secondary channel for editing, code, logs, long-form output, accessibility, and noisy/private environments. The primary interaction loop is spoken conversation.

The user expects ALPHA to control the computer or phone environment autonomously. Autonomy means the agent can understand goals, plan, select permitted tools, execute bounded tasks, observe results, recover from safe failures, and report progress. It does not mean unrestricted root access or implicit permission from a spoken command.

## Voice architecture

### ALPHA VOICE
- Microphone capture with explicit user-visible listening state.
- Speech-to-text (STT) with streaming partial and final transcripts.
- Text-to-speech (TTS) with interruptible playback.
- Voice activity detection and end-of-utterance detection.
- Push-to-talk, hands-free session, mute, stop-speaking, and privacy controls.
- Echo cancellation / noise handling where device support exists.
- Language and voice selection; Spanish is a first-class supported interaction language.
- Conversation continuity when switching between desktop and mobile, subject to authenticated account/session synchronization.
- Text fallback and transcript review/editing.

### ALPHA AGENT
- Maintains the active project identity and conversation state.
- Supports barge-in: user can interrupt ALPHA while it speaks.
- Can acknowledge a request, execute a bounded plan, and provide spoken progress/status updates.
- Distinguishes a command from background speech or uncertain transcription. Destructive or consequential requests require a clear confirmation step.
- Reports what it heard when recognition confidence is low; asks only for clarification that changes the action.

### ALPHA ACTION
- Extensible tool/capability registry with typed input/output contracts; it is not a closed task allowlist.
- Capability discovery, composition, and controlled tool development for legitimate tasks, with provenance and tests.
- Goal decomposition, dependency ordering, bounded retries, timeouts, cancellation, and result verification.
- Routine reversible actions run autonomously inside pre-authorized scope; sensitive actions trigger a narrow permission/confirmation check.
- Runs through the approved Runtime and permission broker; no direct bypass of those controls.
- Reports task state and audit events to Command Center and voice channel.
- Supports desktop and mobile capabilities through separate platform adapters; never assumes a desktop API exists on a phone.

### ALPHA GUARD
- Separates identity, authentication, authorization, approval, and audit.
- Spoken identity alone is not authentication.
- A voice request does not mint permissions or elevate privilege.
- Low-risk reversible tasks may run automatically when covered by a pre-authorized policy.
- High-impact actions (deletion, external publication/messages, purchases/payments, account/security changes, privileged system changes, or irreversible operations) require an explicit, scoped confirmation and valid authorization.
- Confirmation is bound to the exact action, target, and relevant content; it expires and cannot be reused.
- User can stop or revoke an active task. The system must expose a visible and audible stop/status affordance.

## Capability model and autonomy

ALPHA is not designed around a small, permanently closed catalog of tasks. Its capabilities must be extensible so it can select, combine, develop, test, and improve the tools needed to complete legitimate work efficiently across the environments it is authorized to use.

"Broad capability" means:
- no arbitrary restriction to a fixed set of conversation topics, project types, or predefined workflows;
- ability to plan multi-step work, discover available tools, compose existing capabilities, and propose or develop new tools;
- ability to create and revise code, images, video, documents, and other project artifacts when the corresponding engines and resources are available;
- ability to operate desktop and mobile environments through platform-specific adapters;
- ability to verify results, recover from safe failures, and report actual completion status.

It does not mean physically unlimited resources, guaranteed access to every device API, unrestricted root privileges, or permission to affect other people or external systems without authorization. Platform limits, available hardware, model quality, network access, licensing, and explicit user permissions remain real constraints.

Routine, low-risk, reversible operations inside an authorized workspace should proceed autonomously without asking the user to approve every small step. ALPHA should request approval only when the operation crosses a defined sensitive-action boundary or when scope is ambiguous.

### Risk-based permission levels

1. **Routine autonomy:** read and organize approved project data, create/edit files in granted workspaces, run approved tests, generate project assets, and manage reversible internal tasks.
2. **Scoped elevated action:** install software, change system configuration, access sensitive personal data, modify security settings, or act outside the normal workspace only under a specific grant appropriate to the impact.
3. **Explicit confirmation:** deletion or irreversible modification, external publication or messaging, purchases/payments, account/security changes, disclosure or transfer of sensitive data, privileged system changes, or actions affecting third parties.
4. **Denied:** bypass platform security, conceal activity, persist covertly, evade revocation, or exceed granted capabilities.

Every permission grant must define the principal, capability, resource/target, permitted operation, limits, duration/expiry, and revocation method. High-impact approval is bound to the exact action and target, expires, and cannot be reused. Spoken identity alone is not authentication.

The default is least privilege, not least capability: ALPHA should have broad ability to reason and work, while the authority of each consequential action is independently checked. The user should not have to confirm every harmless step, but must retain visibility, cancellation, and revocation.

## Desktop and mobile parity

- Shared identity, project memory, task history, and conversation continuity.
- Platform-specific capability adapters and permission prompts.
- Android/iOS microphone, accessibility, background execution, file, notification, and device-control limits must be represented accurately.
- A phone cannot be treated as a fully privileged desktop. OS restrictions and manufacturer policies remain authoritative.
- Network loss must not corrupt memory or leave ambiguous task state. Queue only tasks explicitly designed for offline operation.

## Background operation and transparency

- Listening state is explicit and user-controlled; no hidden recording.
- Background task activity is visible in Command Center and a mobile activity surface.
- Spoken summaries can be enabled, muted, or interrupted.
- Each task records request origin, active project, selected capability, permission decision, approval reference if any, start/end, outcome, and errors. Do not log raw audio by default.
- Provide a persistent stop/cancel control and clear indication when a task is waiting for approval.

## Acceptance tests

- Complete a Spanish voice round-trip on desktop: microphone -> streaming transcript -> Agent response -> spoken audio.
- Complete the same round-trip on a supported mobile device.
- Interrupt TTS with a new spoken request and cancel active playback.
- Switch desktop to mobile and continue the same authenticated project conversation without mixing project histories.
- Demonstrate low-risk pre-authorized task execution with audit and result verification.
- Demonstrate that a destructive or consequential voice request waits for exact scoped confirmation.
- Reject ambiguous speech for consequential actions and ask for clarification.
- Stop an executing task and verify cancellation is reported accurately.
- Verify that no raw audio is persisted by default.
- Test offline behavior and recovery without duplicate execution.
- Verify all tool execution remains mediated by Runtime and Permission Broker.

## Current implementation evidence

- The current desktop Assistant is Tkinter text chat; no microphone capture, STT, TTS, barge-in, or mobile client is evidenced in the inspected source.
- The current PermissionBroker implements bounded workspace file operations and approval records; it is not a general OS-control layer.
- The current Python runtime exposes a one-shot sandbox worker and is not proof of a fully autonomous desktop/mobile controller.
- Command Center currently provides read-only telemetry and activity visibility; it does not execute arbitrary device actions.
- The persistent Agent service and project-scoped memory work are separate from voice and action integration.

## Implementation sequence

1. Define shared Voice Session and Task/Action contracts, including cancellation and provenance.
2. Implement desktop voice adapter and offline-capable STT/TTS selection after auditing device resources and available packages.
3. Add speech streaming, interruption, and explicit listening controls.
4. Connect voice intents to Agent planning, never directly to shell execution.
5. Expand typed ALPHA ACTION capabilities behind Permission Broker and Runtime.
6. Add mobile client and platform capability adapter; preserve account/project session identity.
7. Integrate task activity and spoken status into Command Center.
8. Run contract, integration, device, privacy, and recovery tests before shipping in an ISO or mobile package.

No new voice engine, mobile app, unrestricted OS controller, ISO build, deployment, or runtime validation is implied by this contract.
