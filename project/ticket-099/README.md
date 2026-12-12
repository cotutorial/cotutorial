# Ticket 099: Extract the duplicated masked WebSocket sender

- **ID**: ticket-099
- **Owner**: agent:opencode
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2026-12-12

## Goal and scope

Use the reDUP finding to extract the duplicated client-to-server masked
WebSocket text frame writer into one module and consume it from both CDP
helpers.

## reDUP evidence

`redup scan` reported group `d38e179cd62d1c95`: a 100% structural 16-line
duplicate between `_ws_send_masked` in `portal_sync.py` and
`_ws_send_masked_text` in `secret_relay.py`.

SESSION_EXECUTION_AUTHORIZATION: The user asked on 2026-12-12 to continue,
investigate duplicates through reDUP, and extract further components.

## Acceptance criteria

- [x] AC-01: `src/cotutorial/ws.py` owns the masked text frame writer.
- [x] AC-02: `portal_sync.py` and `secret_relay.py` import the shared sender and no longer define a copy.
- [x] AC-03: A headless test decodes short, medium, large and non-ASCII frames.
- [x] AC-04: The existing CDP/secret-relay suites and the full test suite pass.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.
