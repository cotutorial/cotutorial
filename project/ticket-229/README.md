# Ticket 229: Add Plesk panel subdomain, Let's Encrypt and nginx publication support

- **ID**: ticket-229
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-20

## Goal and scope

SESSION_EXECUTION_AUTHORIZATION. Implement reusable hybrid Plesk Obsidian panel
support in CoTutorial (`src/cotutorial/plesk_panel.py`, built-in generic
templates in `src/cotutorial/data/uribus-scenarios.json`, NL routing hint in
`src/cotutorial/nl_plan.py`, and unit tests) covering:

- idempotent subdomain creation/update (`api` REST v2 and `panel-ui` CDP),
- Let's Encrypt certificate issuance (`cli-rest` exact-SAN `sslit` with
  `PLS-TLS-003` DNS pre-check and `panel-ui` SSL It! fallback),
- Plesk Panel `Apache & nginx Settings` additional nginx directives inspection
  and CDP application with readback verification,
- ZIP staging, checksum/verifier execution, and atomic docroot activation with
  rollback metadata.

All credentials stay in Lockerless / process environment (`PLESK_KEY`), never in
CLI arguments, logs, receipts, or templates.

## Acceptance criteria

- [x] AC-01: `cotutorial.plesk_panel` implements domain/docroot validation, secret redaction, REST/CLI/session helpers, Chrome CDP panel UI automation, subdomain ensure, exact-SAN Let's Encrypt issuance with `PLS-TLS-003` guard, nginx directives management, and ZIP staging/activation.
- [x] AC-02: Generic templates `plesk-subdomain-letsencrypt` and `plesk-panel-nginx-publish` are added to `uribus-scenarios.json` with zero personal/host identifiers and complete read probes.
- [x] AC-03: `nl_plan.py` routes Plesk subdomain / Let's Encrypt queries to `plesk-subdomain-letsencrypt` without breaking existing DNS or deploy routing tests.
- [x] AC-04: `tests/test_plesk_panel.py` and `tests/test_integration_routing.py` pass alongside `test_uribus_scenarios.py`, `test_needs_probe.py`, `test_nl_decision.py`, and `./project/governance-check.sh`.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
