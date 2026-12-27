# ALPHA — multimodal creation and cross-chat project continuity v1

Status: behavior contract added to Agent prompt; runtime capabilities and end-to-end validation pending.

## Objectives
ALPHA should support image, video/animation, and code creation as first-class project outputs, adapt each deliverable to confirmed project requirements, and preserve continuity across iterations and chats.

## Multimodal work
- Image creation uses an available image-generation capability.
- Video and animation use an available video-generation capability.
- Code work creates and revises source code, tests, and implementation artifacts in the project's actual stack.
- Do not replace an explicitly requested image or video with prose.
- Reuse approved references, style guides, character sheets, architecture decisions, and constraints.
- Preserve established designs and interfaces unless the user explicitly changes them.
- A prompt/storyboard/source file is not the same as a rendered image/video or executed program.

## Project continuity
Represent each project with a stable identity, purpose, goals, confirmed requirements, decisions and superseded decisions, references, approved assets, repositories, branches, architecture, versions, implementation/validation status, unresolved issues, and next actions.

Keep statuses separate: proposed, implemented, tested, integrated, operational. Never promote a proposal to a decision or a code change to a tested feature without evidence.

## Cross-chat memory
- Search authorized durable memory across earlier chats for the same user when available.
- Retrieve by project identity and semantic relevance, not only exact keyword matching.
- Preserve provenance for user decisions, assistant inferences, proposals, and verified implementation.
- Resolve conflicts using recency and explicit confirmation while retaining superseded history.
- Keep project boundaries and consent/access rules.
- Never fabricate access to chats or records unavailable to the memory subsystem.

## Architecture implications
1. Agent identifies active project, requested output, and continuity requirements.
2. Project Context Resolver resolves project identity and retrieves relevant decisions/references.
3. Memory Gateway performs owner-authorized cross-chat search with provenance and project scoping.
4. Model Router selects local models by modality, quality, context, and resource budget.
5. Image/Video/Code capabilities expose explicit interfaces and report actual artifact status.
6. Runtime and Permission Broker independently authorize file writes, code execution, and external actions.

The current SQLite conversation history and project journal do not prove complete retrieval of every prior chat. This contract does not implement a universal chat-history index or add image/video generation engines. Those require separate components and integration tests.

## Acceptance tests
- Generate an image that follows an approved project visual reference.
- Generate a video that preserves approved characters, setting, and style.
- Produce code in the project's actual stack with tests where appropriate.
- Continue a project in a new chat using authorized memory without repeating confirmed decisions.
- Distinguish a confirmed decision from an old proposal and preserve superseded history.
- Keep different projects' memories and assets isolated.
- Report honestly when a generator, file, prior chat, or execution capability is unavailable.
- Require separate authorization for consequential external actions.

## Current status
- Agent conversation policy expanded for multimodal creation, project continuity, and cross-chat memory.
- Contract tests added but not executed.
- No image/video generation engine or cross-chat index implemented by this change.
- No ISO rebuild, deployment, CI, PR, merge, or main-branch modification.
