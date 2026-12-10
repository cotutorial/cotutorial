# Owner actions — backlog sweep 2026-12-10

Every item below is blocked on owner authority, not on missing analysis. Each one states what proves
the block, the exact change that clears it, and when it is done. Items are independent; order is by
leverage (1 → 2 unblock the most pull requests).

Optional first step, if you want the human side recorded in cotutorial:

```
cotutorial login          # PersonAuth RFC 8628 device grant
cotutorial whoami
```

---

## 1. `semcod/mcp` — enable sanctioned idle takeover

**Why it is blocked.** The manifest has no `coordination.idleTakeover`, so the takeover path refuses
by policy:

```
$ python3 .governance/idle_takeover.py takeover --ticket ticket-032 --actor agent:cline --session cline-20261210
GOV-IDLE-TAKEOVER-001: ticket-032 is POLICY_DISABLED; idle takeover needs IDLE_TAKEOVER_ELIGIBLE.
```

Five tickets are still `claimed` with leases that expired weeks ago: `ticket-014` (agent:codex),
`ticket-017` (agent:antigravity), `ticket-032`, `ticket-033`, `ticket-034` (agent:claude-opus-5-5).

**The change** (`.governance/manifest.json`, inside `coordination`, sibling of
`maxActiveTicketsPerWorkstream`):

```json
"idleTakeover": { "enabled": true, "idleMinutes": 30, "leaseMinutes": 60 }
```

Schema bounds (`manifest.schema.json`): `idleMinutes` 5–240, `leaseMinutes` 15–480, no other keys.

**Done when**

```
python3 .governance/idle_takeover.py observe | grep -c POLICY_DISABLED   # expect 0 after the sweep
```

## 2. `semcod/mcp` — stop the overlapping-active-ticket cascade

**Why it is blocked.** Every pull request in that repository, bot ones included, fails the gate with
15 × `GOV-WORKSTREAM-004 "Active ticket scopes overlap"`, because the five abandoned tickets above
still count as active. This — not the dependency bump — is what makes `#60`, `#61`, `#64`, `#65`,
`#66` and `mcp-manager#29` red.

**Two owner choices**

- Preferred: with item 1 enabled, the machine takes over and retires the five dead tickets, and the
  overlap disappears without touching policy.
- Alternative: set `coordination.rejectActiveScopeOverlap` to `false` in the same manifest. That
  stops reporting overlaps entirely, including real ones — a deliberate trade you may not want.

**Done when** `gh pr checks 66 --repo semcod/mcp` no longer reports `GOV-WORKSTREAM-004`.
## 3. `oqllm/get-oqllm-com#3` — adopt the standard, or narrow the check

**Why it is blocked.** That repository never adopted governance and has exactly one required check:

```
onedev/local-verify: PR #3: local verification failed:
  ValueError: OQLLM_GET_REGULAR_FILE_REQUIRED: .governance/standard_pack_check.py
wellman check -> GOV-MANIFEST-MISSING (Missing .governance/manifest.json)
```

The checker lives in the OneDev project configuration, not in the repository (no
`.onedev-buildspec.yml`, no OneDev credentials on this host), so it cannot be narrowed from here.

**Measured cost of the two options**

- Adopt: `wellman adopt auto --dry-run` answers "Would register 9 required standards ... Requirements
  only: adoption pins, conformance and protected enforcement remain unverified" - a real project,
  not a one-command fix.
- Narrow: one call on `main` protection (that check is its **only** required context), i.e. zero
  merge protection left.

**Commands**

```
gh api repos/oqllm/get-oqllm-com/branches/main/protection -q '.required_status_checks.contexts'
gh api repos/oqllm/get-oqllm-com/rulesets
wellman adopt auto --dry-run          # run inside the repository for the adoption path
```

**Done when** either a governance-adoption ticket exists for that repository, or the required check
is consciously removed with that decision written down.

## 4. Lease handoffs — four repositories, one shape

A copied holder identity is refused (`GOV-CHANGE-LEASE-001` / `-002`), and these repositories ship
no `idle_takeover.py` / `terminal_lease_release.py`, so the lease must be handed over by its owner or
by a launcher that supplies identity. The hooks read exactly four variables:

```
NEW_PROJECT_WRITER_ACTOR=<actor>   NEW_PROJECT_WRITER_SESSION=<session>
NEW_PROJECT_LEASE_REVISION=<rev>   NEW_PROJECT_FENCING_TOKEN=<fencing>
```

| Repository | Ticket | Holder | Rev | Expired |
|---|---|---|---|---|
| `wellmanifest/wellm#10` | ticket-001-adopt-native-governance | agent:claude-code | 7 | 2026-12-10 17:06Z |
| `urirun-connectors/urirun-connector-plesk#18` | ticket-001-native-governance-plesk-ingress | agent:codex-mobile-20261111 | 1 | 2026-11-11 19:23Z |
| `env2llm#14` | standard refresh (target 0.20.162 vs published 0.20.171) | agent:claude | - | - |
| `semcod/redup#39` | ticket-030 (adopt 0.20.162) | - | - | - |

**Work that is finished and waits only on this**

- `wellm#10`: `conformance` root cause found and patched. `scripts/verify.sh` ran `sh -n` over every
  script, which rejects the bash-only `local missing=()` at line 271 of
  `scripts/install-agent-hosts.sh`. Patch and A/B evidence in
  `.subactor/recovery/wellm-10-conformance-sh-syntax-20261210/`.
- `urirun-plesk#18`: one-line `.gitignore` (`_deps/`) staged; it stops the CI-only `_deps/urirun`
  checkout from reaching the gate as changed paths (A/B: 3 GOV errors, exit 3 -> 159 passed).
  `governance / enforce` there is already green after the missing repository variable
  `NEW_PROJECT_RUNTIME_SHA` was set to the published `0.20.171` tag commit.

**Alternative you may prefer instead of handoff:** authorise a fresh ticket in each repository
(`project/new-ticket.sh`), so the fix ships under a new lease held by the current agent instead of
taking over an abandoned one.

**Done when** for each repository the hook accepts a commit, i.e. the push no longer answers
`GOV-CHANGE-LEASE-001`.

## 5. `subactor/onedev-agent` — refresh the dependency pins

**Why it matters.** `onedev/local-verify` compares `pyproject.toml` / `uv.lock` against sha256
digests hard-coded from 2026-09-19, so any dependency change fails by construction. This is what
blocked `semcod/planfile#499`; that repository's required-check list is now decoupled (7 contexts
left, `onedev/local-verify` advisory), but the pin stays red for every other consumer.

**Done when** the digests are regenerated per release, or the check stops pinning dependency files.

## 6. Nothing else is waiting on you

`semcod/goal#248-#251` are Dependabot pull requests blocked by that repository's own rulesets: they
need a passing run, not an owner decision. `oqllm/get-oqllm-com#2` waits on the `ticket-001` lease
named in item 4.

---

## What the machine does the moment each item clears

1. `mcp`: take over and retire the five dead tickets, then re-run the gate on `#60`, `#61` and the
   Dependabot pull requests.
2. `get-oqllm-com`: open the adoption ticket, or record the narrowing decision as a receipt.
3. `wellm`, `urirun-plesk`, `env2llm`, `redup`: commit the prepared patches, push, watch CI, and
   merge without `--squash` where the repository requires a ticket in the merge subject.
