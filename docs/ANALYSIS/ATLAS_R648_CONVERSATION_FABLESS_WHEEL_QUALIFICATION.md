---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "atlas-r648-conversation-fabless-wheel-qualification",
  "kind": "analysis",
  "version": 1,
  "title": "Atlas r6.48 — kwalifikacja wheel catalog_help, Conversation Readback i Fabless",
  "status": "proposed",
  "owner": "cotutorial/cotutorial",
  "scope": "repository",
  "updated": "2026-12-29",
  "source_revision": "09eccbc029273e0f6c6deccfb08094d5320c999f",
  "priority": "P0",
  "evidence": [
    "repo://docs/ANALYSIS/atlas-r648-conversation-fabless-wheel-qualification.report.json",
    "repo://src/cotutorial/catalog_help.py",
    "repo://src/cotutorial/data/api-registry.json",
    "repo://src/cotutorial/data/uribus-scenarios.json",
    "repo://tests/test_r648_draft_scenarios.py",
    "https://github.com/cotutorial/cotutorial/pull/363"
  ]
}
---

# Atlas r6.48 — `catalog_help` wheel, Conversation i Fabless (`09eccbc`)

<!-- docs:section summary -->
## Podsumowanie

Wdrożono bezduplikacyjny zakres Atlasu r6.48 w `cotutorial/cotutorial` (bez nowej biblioteki i bez powielania zmian w repozytoriach źródłowych):

- **`cotutorial/cotutorial#363` (`ticket-286`, merge `09eccbc`):** dodano kopię `src/cotutorial/data/api-registry.json`, fallback `importlib.metadata` w `src/cotutorial/catalog_help.py` (`GAP-REG-RESOLVE-001`) oraz dwa odczytowe scenariusze DRAFT w `uribus-scenarios.json` (`20 -> 22`): `conversation-readback` (7 kroków, 6 `GAP`) i `fabless-insurance-checkout-draft` (8 kroków, 7 `GAP`, `onDeclined: continue_uninsured_order`). Weryfikacja: **`70 passed, 44 subtests passed in 2.76s`**, **`GOV-PASS`**, **`onedev/local-verify: SUCCESS`**, aprobata `ifuri-validator-agent[bot]` `6543429152`.
- **`pyproject.toml` (`ticket-287`):** przypięto `"data/api-registry.json"` w `[tool.sorust].resources`. Przebudowa i instalacja wheel na hoście pozostaje osobnym krokiem aktywacji runtime (`NOT_RUN` w tym bilecie).

`new_canonical_ids_created: 0`, `execution_authority: false`, `acceptance_granted: false`, `auto_import: false`, `production_gate: HOLD`.

<!-- docs:section details -->
## Macierze `GAP` (brak wymyślonych URI)

- **`conversation-readback`** (`urn:atlas:process:conversation-readback:v1`, jedyne zarejestrowane URI: `proc://cotutorial/catalog/federated`): `GAP` dla `scope_authorization`, `read_events`, `validate_protocol`, `join_tickets`, `project_atlas`, `export_report`.
- **`fabless-insurance-checkout-draft`** (jedyne zarejestrowane URI: `proc://cotutorial/catalog/federated`): `GAP` dla `eligibility`, `quote`, `compare`, `disclose`, `partner_handoff`, `readback`, `aftercare`; wiązanie polisy wyłączone w DRAFT.

Dane maszynowe: [atlas-r648-conversation-fabless-wheel-qualification.report.json](atlas-r648-conversation-fabless-wheel-qualification.report.json).

<!-- docs:section validation -->
## Odczyt krzyżowy Atlas r6.48 (`2026-12-29`)

| Obszar | Repozytorium | `HEAD` | Stan |
| --- | --- | --- | --- |
| `P01` | `cotutorial/cotutorial` | `09eccbc` | `#360–#363` scalone (`70/44 PASS`) |
| `P01` | `semcod/planfile` | `340df93` | `#677–#678` scalone (CLI `proposal-reconcile`, cross-sprint) |
| `P01` | `tellmesh/uri2flow` | `aeb1b17` | `#2–#4` scalone |
| `P01/P02` | `semcod/apifit` | `fa2db3f` | `#44–#45` scalone |
| `P01` | `uritime/uribus` | `5ed3eb1` | `#62` scalony |
| `P02` | `wellmanifest/scope` / `report` | `93a3823` / `722e4f3` | Helpery odbioru i raportu scalone |
| `P03` | `uritime/urireactor` | `3e1612d` | `#58–#62` scalone (R1–R4, audyt R4) |
| `P03` | `wellmanifest/conversation-protocol` | `8fe1d32` | Równoległy rozwój nietknięty |
| `P03` | `wellmanifest/conversation-atlas` | `8b081e2` | Równoległy rozwój nietknięty |
| `P04` | `prototypowanie/fabless` | `44f371c` | `#46–#51` scalone; `ticket-016` HOLD |
| `P05` | `anonflow-com/anonflow-handoff` | `7ee5dbf` | `#13–#14` scalone |

<!-- docs:section risks -->
## Ryzyka i ograniczenia

1. **`docs/ANALYSIS/` i `docs/README.md`:** zachowano `docs/ANALYSIS/` zgodnie z `ATLAS_R638–R647` (`check.py --prepare` preferuje `docs/analysis/`). Pominięto `docs/README.md` przez kolizję z `ticket/224-subactor-chat-evidence` (`GOV-WORK-START-001`), co utrzymuje `DOCS_INDEX`.
2. **Aktywacja wheel:** przebudowa paczki `sorust` i instalacja do venv CLI wymaga osobnego kroku runtime po scaleniu `ticket-287`.
3. **Granice:** `execution_authority: false`, `auto_import: false`, `production_gate: HOLD`, `native_store_readback: NOT_RUN`. Równoległe repozytoria i worktree pozostały nietknięte.
