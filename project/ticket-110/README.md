# Ticket 110: Document the pinned built-in template resources and wheel rebuild requirement

- **ID**: ticket-110
- **Owner**: agent:opencode
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-13
- **Issue**: wellmanifest/new-project#749 (second finding)

## Goal and scope

Document why a new or changed built-in cotutorial template cannot be exercised
from an already installed wheel: `sorust-artifacts.json` pins the packaged
`data/*.json` resources by SHA-256. Record the supported source-checkout and
rebuilt-wheel paths, and pair `generate --format json` with `verify`.

## Acceptance criteria

- [x] AC-01: `docs/DEVELOPMENT.md` states that template data is a pinned wheel
      resource, not a mutable cache.
- [x] AC-02: The source path builds the in-tree Rust kernel and runs the source
      CLI/tests explicitly.
- [x] AC-03: The release path rebuilds the wheel from the primary checkout and
      exercises the installed artifact.
- [x] AC-04: The generate/verify JSON pairing is documented.
- [x] AC-05: The docs index links the new page; managed governance passes.

## Validation

```bash
./project/governance-check.sh
```

## Tracking boundary

Documentation only. No template, native artifact, wheel, registry or publication
effect is included.
