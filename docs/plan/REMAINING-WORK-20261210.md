# Remaining work after the 2026-12-10 sweep

Machine-readable companion: [`pending-delivery-queue-20261210.json`](./pending-delivery-queue-20261210.json).
Each entry there carries the ticket payload (`title`, `workstream`, `allowed_paths`, `deliverable`),
the `blocker`, the `unblock` and a `done_when` a machine can re-check.

## Where the backlog stands

Closed today: 24 pull requests merged (23 earlier plus `semcod/planfile#499`), 3 closed as dead,
`semcod/planfile` down to **zero** open pull requests, `semcod/planfile`'s required-check list
decoupled from the external pin, and the cotutorial catalog grown to **12 templates**.

What is left splits cleanly into two groups: seven items that only the owner can move, and three that
are machine work waiting on a peer rather than on a decision.

## Phase 1 — owner decisions (in this order)

| # | Item | Unblocks | One action |
|---|---|---|---|
| 1 | `semcod/mcp` enable `coordination.idleTakeover` | `#60`, `#61`, `#64`, `#65`, `#66`, `mcp-manager#29` | add `{"enabled": true, "idleMinutes": 30, "leaseMinutes": 60}` |
| 2 | `oqllm/get-oqllm-com` adopt or narrow | `#3`, `#2` | choose; adoption cost is now measured, not estimated |
| 3 | `wellmanifest/wellm#10` lease | `#10` (conformance fix ready) | four launcher variables or a handoff |
| 4 | `urirun-plesk#18` lease | `#18` (`.gitignore _deps/` staged) | four launcher variables or a handoff |
| 5 | `env2llm#14` lease | `#14` | lease handoff, then the standard refresh |
| 6 | `semcod/redup#39` lease | `#39` | lease handoff (rebase already at `cf5a75f`) |
| 7 | `subactor/onedev-agent` pin refresh | every consumer's `onedev/local-verify` | regenerate the digests per release |

Item 1 is worth doing first even if nothing else happens: it turns six red pull requests green without
touching any of their diffs, and it is four lines in one file. Item 2 is the only one that needs a
choice rather than a permission, and the two options are not symmetric — adopting keeps a gate,
narrowing removes that repository's only one.

After items 1 and 3–6 the machine half runs unattended: takeover and settlement of five tickets,
re-runs of six pull requests, and four prepared patches pushed, watched and merged.

## Phase 2 — machine work, no owner needed

1. `semcod/goal#248`–`#251`: Dependabot pull requests blocked by that repository's own ruleset. Read the
   failing gate, decide whether the bump or the gate is wrong, then deliver through its ticket flow.
2. `subactor/subllm`: the DeepSeek 1017 empty-content patch sits in
   `.subactor/recovery/oqllm-deepseek-1017-empty-content-20261210/`. Deliver it when `agent:claude`
   releases `ticket-290`/`ticket-291`; it also fixes the `heyasa -e willman` CLI.
3. `semcod/planfile`: nothing. Keep it that way — the decoupling rationale and before/after ruleset
   snapshots live in `.subactor/recovery/onedev-required-check-decouple-20261210/`.

## Phase 3 — hygiene carried forward

- `semcod/planfile`: three worktrees remain because `prune_merged_worktrees.py` refuses tickets still
  awaiting a merged receipt (`ticket-348`, `ticket-353`) or holding ignored runtime
  (`ticket-350`, `ticket-352`). They clear themselves once the receipts land.
- `cotutorial`: one stale worktree (`ticket-083`, another agent's in-flight probe scenario) and one
  merged-but-unsettled branch are expected to be picked up by the same automation.
- `urirun-connector-plesk` and `wellm`: `.governance/` and `.subactor/` are untracked in those
  repositories, so the adoption PR is also the moment their ignore rules are fixed.

## Definition of done for the day

Today is finished when this document and the queue are merged, the seven owner items are named in one
place with their unblock commands, and nothing in flight depends on a decision that has not been
written down. Every remaining patch is either staged with its evidence or described by a `done_when`
line someone else can run.
