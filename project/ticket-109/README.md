# Ticket 109: Make cotutorial verify explain non-JSON file targets

- **ID**: ticket-109
- **Owner**: agent:opencode
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-13
- **Issue**: wellmanifest/new-project#749 (first finding)

## Goal and scope

`cotutorial generate` defaults to markdown, while `cotutorial verify` accepts a
JSON tutorial. Passing the markdown output to `verify` reached `json.loads` and
surfaced a raw `JSONDecodeError`. Convert that failure into an actionable
`TutorialNotFoundError` that names the required JSON form and the exact command.

The second issue finding — the sorust wheel resource pin and the rebuild
requirement for a new built-in template — is documentation-owned and remains a
separate follow-up.

## Acceptance criteria

- [x] AC-01: A local markdown/non-JSON tutorial target fails with a concise
      message naming `cotutorial generate --format json`.
- [x] AC-02: The message does not expose a raw traceback or `JSONDecodeError`.
- [x] AC-03: The CLI exits `2` through the existing
      `TutorialNotFoundError` boundary.
- [x] AC-04: Focused regression passes; managed governance reports `GOV-PASS`.

## Validation

```bash
PYTHONPATH=src:... python3 -m pytest -q tests/test_runner_file_targets.py
./project/governance-check.sh
```

## Tracking boundary

This ticket changes only the read-only target resolution message. It does not
change generation defaults, native artifacts, the wheel catalog or registry
publication.
