---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "atlas-r647-planfile-reconcile-qualification",
  "kind": "analysis",
  "version": 1,
  "title": "Atlas r6.47 — kwalifikacja Planfile Reconcile i mapy Registry",
  "status": "proposed",
  "owner": "cotutorial/cotutorial",
  "scope": "repository",
  "updated": "2026-12-29",
  "source_revision": "64c30be06a534262c85eaa48d608adcc2115db44",
  "priority": "P0",
  "evidence": [
    "repo://docs/ANALYSIS/atlas-r647-planfile-reconcile-qualification.report.json",
    "repo://src/cotutorial/data/uribus-scenarios.json",
    "repo://tests/test_planfile_reconcile_scenario.py",
    "https://github.com/cotutorial/cotutorial/pull/360",
    "https://github.com/semcod/planfile/pull/677"
  ]
}
---

# Atlas r6.47 — `Planfile Reconcile` i mapa Registry (`64c30be`)

<!-- docs:section summary -->
## Podsumowanie

Atlas r6.47 zaadoptowano jako odczytowy scenariusz CoTutorial bez nowej biblioteki i bez powielania `semcod/planfile#677`:

- **`cotutorial/cotutorial#360` (`ticket-283`, `64c30be`):** szablon `planfile-reconcile` (8 kroków, `uribus-scenarios.json`: `19 -> 20`), `tests/test_planfile_reconcile_scenario.py` (`65 passed, 44 subtests passed in 2.20s`, `GOV-PASS`, `onedev/local-verify: SUCCESS`, aprobata `ifuri-validator-agent[bot]` `6542851409` dla `749675d`).
- **`semcod/planfile#677` (`151e1e1`):** `planfile/proposal_reconcile.py` zweryfikowany read-only (`9 passed in 0.44s`; pre-existing `GOV-WORKSTREAM-005`).
- **Prototyp Atlas r6.47 offline:** `24 tests in 0.022s OK` (syntetyczne fixture).
- **Mapa 8 wiązań Registry (`27` operacji `federated`, `16` procedur `dockuri.json`):** tylko `resolve_registry` ma zarejestrowane URI; 7 wiązań to jawne `GAP` (`native_uri: null`).

`new_canonical_ids_created: 0`, `execution_authority: false`, `acceptance_granted: false`, `auto_import: false`, `production_gate: HOLD`, `native_store_readback: NOT_RUN`.

<!-- docs:section details -->
## Mapa 8 wiązań Registry

| Wiązanie | Status | URI / Dom kontraktu |
| --- | --- | --- |
| `resolve_registry` | `MATCHED_READ_ONLY` | `proc://cotutorial/catalog/federated`, `proc://cotutorial/agent/context`, `proc://cotutorial/templates/list` |
| `read_project_scope_revision` | `GAP` | `null` → `wellmanifest/scope` (`91e81bf`) + readback Git |
| `read_ticket_proposals` | `GAP` | `null` → `semcod/planfile` (`151e1e1`, `TicketProposalV1.proposal_hash`) |
| `compare_three_snapshots` | `GAP` | `null` → `semcod/planfile` (`proposal_reconcile.py`) |
| `read_evidence_gaps` | `GAP` | `null` → `semcod/planfile`, `uritime/uribus` (`5ed3eb1`), URG |
| `source_diff` | `GAP` | `null` → `planfile/proposal_reconcile.py` (`SOURCE_CONTENT_NOT_SUPPLIED`) |
| `manifest_bundle` | `GAP` | `null` → `wellmanifest/scope` (`91e81bf`), `wellmanifest/report` (`adc7a05`) |
| `validate_return` | `GAP` | `null` → `scope`, `report`, `semcod/apifit` (`fa2db3f`) |

Dane maszynowe: [atlas-r647-planfile-reconcile-qualification.report.json](atlas-r647-planfile-reconcile-qualification.report.json).

<!-- docs:section validation -->
## Odczyt `P01–P05` (`2026-12-29`)

| Obszar | Repozytorium | `HEAD` | Stan |
| --- | --- | --- | --- |
| `P01` | `cotutorial/cotutorial` | `64c30be` | `#357–#360` scalone (`65/44 PASS`) |
| `P01` | `semcod/planfile` | `151e1e1` | `#677` scalony (`9 PASS`) |
| `P01` | `uritime/uribus` | `5ed3eb1` | `#62` scalony |
| `P01` | `tellmesh/uri2flow` | `7fa68fd` | `#2/#3` scalone |
| `P01/P02` | `semcod/apifit` | `fa2db3f` | `#44/#45` scalone |
| `P02` | `wellmanifest/scope` / `report` | `91e81bf` / `adc7a05` | Read-only domy kontraktów |
| `P03` | `uritime/urireactor` | `fb266e9` | `#58–#60` (R1–R4) scalone |
| `P04` | `prototypowanie/fabless` | `3d96da7` | `#46–#48` scalone; `ticket/052` aktywny, `ticket-016` HOLD |
| `P05` | `anonflow-com/anonflow-handoff` | `7ee5dbf` | `#13/#14` scalone |

<!-- docs:section risks -->
## Ryzyka i ograniczenia

1. **`docs/ANALYSIS/` i `docs/README.md`:** zachowano `docs/ANALYSIS/` jak w `ATLAS_R638/R639/R644` (`check.py --prepare` preferuje `docs/analysis/`). Pominięto `docs/README.md`, bo koliduje ze starą gałęzią `ticket/224-subactor-chat-evidence` (`GOV-WORK-START-001`), co utrzymuje `DOCS_INDEX`.
2. **7 brakujących URI:** ewentualna rejestracja `proc://` wymaga osobnych biletów źródłowych i `3-URN` + `runtimeRef` (`metadata-only`).
3. **Granice:** `execution_authority: false`, `auto_import: false`, `production_gate: HOLD`, `native_store_readback: NOT_RUN`. Równoległe worktree pozostały nietknięte.
