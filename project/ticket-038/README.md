# Ticket 038: Add form-only human input link

- **ID**: ticket-038
- **Owner**: unresolved:human
- **Status**: DONE
- **Workflow state**: PUBLICATION
- **Merged**: PR #38
- **Created**: 2026-12-09

## Goal and scope

Add `cotutorial twinerd workspace --form-only` so an operator can supply an OTP,
email code, password or API key through a loopback form instead of entering the
Twinerd VM. The submitted value is piped directly to Lockerless over stdin as a
named entry; automation leases it by name, origin and field.

## Acceptance criteria

- [x] AC-01: `--form-only` serves a form without VNC or chat and keeps the existing loopback CSRF guard.
- [x] AC-02: `POST /local/human-input` stores the value via `lockerless put --value-stdin` and never echoes it.
- [x] AC-03: `--vault-name`, `--form-origin`, `--field`, `--kind` and `--form-title` configure the request.
- [x] AC-04: Unit tests cover the form HTML, CSRF/validation and secret-free response.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
