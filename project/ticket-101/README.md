# Ticket 101: Fail closed and resume TellMesh OQLLM generation

- **ID**: ticket-101
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-12

## Goal and scope

Fix the Cotutorial/OQLLM integration so a failed TellMesh generation cannot
silently become a deterministic fallback:

- strip and record the TellMesh `proc_call … receipt=… | <json>` envelope;
- resume `504 tellmesh_timeout` with the returned `command_id` and
  `retry_after_s` instead of dispatching a new command;
- raise a structured `OqllmGenerationError` for `401/404/502/504`, invalid
  response shape and non-JSON content;
- add `generate --require-oqllm` for fail-closed use;
- warn on stderr when the deterministic fallback is used without
  `--require-oqllm`;
- extract JSON from fenced/embedded model content;
- increase the client timeout to 300 s.

## Acceptance criteria

- [x] AC-01: envelope receipt is extracted and recorded.
- [x] AC-02: `504` resumes with `command_id`; `502 device_error` fails
  immediately with `device_id` and `command_id`.
- [x] AC-03: non-JSON content is rejected and bound by a SHA-256 digest only.
- [x] AC-04: `--require-oqllm` fails closed; default fallback prints a warning.
- [x] AC-05: 8 new tests pass; governance check passes.
- [x] AC-06: a real OQLLM tutorial is generated end-to-end via the local Ollama OpenAI shim and `qwen2.5-coder:3b` (`generator: oqllm`, 5 steps, plan_hash `6d35c6cf...`); public `api.oqllm.com` relay/proxy limits are documented in `uri-pot/uritask docs/41`.
- [x] AC-07: the client sends `forward_messages: true` and `max_tokens=2048`; a second local generation produced 7 steps, `plan_hash 04b74fc5...`. Public relay deployment is tracked in OQLLM ticket-056.

## Evidence and limits

Live attempts after the code fix:

- TellMesh grant/binding is now accepted (no more `401`).
- `nvidia-coding:9b` returned an OQLLM wrapper with an empty `content`.
- `qwen2.5-coder:3b` returned non-JSON content; Cotutorial failed closed with
  `OQLLM returned non-JSON content` and a content digest (no raw content or
  secret stored).
- The local TellMesh node `llm/chat/v1` timeout was raised from 120 s to 300 s
  and `tellmesh-node-agent.service` restarted; a backup of the node config is
  at `~/.config/tellmesh-node/config.json.bak-uritask-*`.

The remaining blocker is the device/model response (empty or non-JSON), not
Cotutorial's transport or authorization path.

No commit, push, merge or publication is claimed.

- [x] AC-08: public OQLLM generation via `api.oqllm.com` succeeded after TellMesh ticket-172: 8 steps, `generator: oqllm`, `plan_hash a5dc2c8f...`, TellMesh receipt `rcpt_tm_97ccadf2...`; model `qwen2.5-coder:3b`, `OQLLM_JSON_SCHEMA=0`, `max_tokens=2048`.
