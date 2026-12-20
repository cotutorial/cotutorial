# Ticket 230: Normalize Plesk nginx directives readback and raise stage exec timeout

- **ID**: ticket-230
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-20

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION. Fix two live operational edge cases observed during
`https://pagevm.com/` publication on Plesk Obsidian 18.0.83:

1. Plesk Panel normalizes leading spaces to tabs and trims trailing blank lines
   when storing `additionalNginxSettings`; add canonical line normalization so
   readback verification compares normalized SHA-256s accurately while still
   failing closed (`PLS-NGINX-VERIFY`) on actual directive mismatches.
2. Allow per-request timeout overrides on `PleskClient.request_json` and pass at
   least `180.0s` on `stage_and_activate_zip` `/exec` downloads/verifications.

## Acceptance criteria

- [x] AC-01: `_normalize_nginx_directives` and `additionalNginxSettingsNormalizedSha256` match Plesk 18.0.83 4-space-to-tab & trailing-newline normalization in both `manage_nginx_directives` and `apply_nginx_directives`.
- [x] AC-02: `apply_nginx_directives` still raises `PLS-NGINX-VERIFY` when an actual directive differs.
- [x] AC-03: `PleskClient.request_json` supports `timeout=` and `stage_and_activate_zip` passes `>= 180.0` seconds to `/exec`.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
