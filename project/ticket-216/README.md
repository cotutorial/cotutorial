# Ticket 216: Pin the GitEv generator to OpenRouter DeepSeek Flash 1214 through OQLLM

- **ID**: ticket-216
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: PUBLICATION
- **Created**: 2026-12-18

## Goal and scope

The owner requested an OpenRouter DeepSeek Flash 1214 assignment through api.oqllm.com for GitEv. A previous check verified Qwen and did not set a project route.

SESSION_EXECUTION_AUTHORIZATION covers the requested CoTutorial implementation, route assignment, checks and independent publication request.

## Acceptance criteria

- [x] AC-01: Assign only the GitEv project and verify the binding by a fresh GET.
- [x] AC-02: Keep routing readiness separate and reject missing, mismatched and unavailable backends.
- [x] AC-03: Run pinned GitEv jobs with no implicit escalation and keep credentials and generated text out of diagnostic output.

## Usage and verification

Run `python -m cotutorial.gitev_route assign` once with the OQLLM account.
For automation, gate on `python -m cotutorial.oqllm_probe --gitev --json`.
The GitEv environment can then run
`python -m cotutorial.gitev_route run --root SRC --bundle PLAN --pin SHA256 --replies NEW_DIR`.
Both packages must be importable there. The run repeats the gate before sending a job.

The account read-back confirmed the assignment. The gateway catalog omitted
1214 and the live gate returned `model_not_listed`. The real GitEv planner and
runner wrote one validated reply with synthetic transport. Provider availability
is tracked in oqllm/api#89 and subactor/subllm#333.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
