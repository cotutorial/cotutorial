---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "atlas-r639-o01-b3-compose-lab-acceptance",
  "kind": "analysis",
  "version": 1,
  "title": "Atlas r6.39 O01 Gate B3 — odbiór izolowanego laboratorium Compose offline (96a4391)",
  "status": "proposed",
  "owner": "cotutorial/cotutorial",
  "scope": "repository",
  "updated": "2026-12-28",
  "source_revision": "96a43917bb7643d8adde461dc96cdb37c1bb2215",
  "priority": "P1",
  "evidence": [
    "repo://docs/ANALYSIS/atlas-r639-o01-b3-compose-lab-acceptance.report.json",
    "repo://docs/ANALYSIS/ATLAS_R639_O01_COTUTORIAL_B0_B5_CLOSURE_ACCEPTANCE.md",
    "https://github.com/cotutorial/cotutorial/pull/354"
  ]
}
---

# Atlas r6.39 O01 Gate `B3` — odbiór laboratorium Compose offline (`96a4391`)

<!-- docs:section summary -->
## Podsumowanie

W czystym worktree `ticket-278` na **`96a43917bb7643d8adde461dc96cdb37c1bb2215`** (po `PR #354`, `ticket-277`) wykonano niezależny odbiór utwardzonego, izolowanego laboratorium Compose offline (`compose.b3-lab.yml`, `py-b3` + `node-b3`), domykając wcześniej `NOT_RUN` część Compose w bramce **`B3`** (`O01`, `COTUTORIAL-CLOSURE.md`):

- **Laboratorium Compose (`verify_compose_lab.py`):** **`verdict: "MATCH"`**, wszystkie **`12/12`** sprawdzeń parytetu `true`, oba ramiona `networkIsolated: true`, `executionAuthority: false`, `acceptanceGranted: false`, `productionGate: HOLD`.
- **Hardening obu usług (`py-b3`, `node-b3`):** `network_mode: none`, `read_only: true`, `pull_policy: never`, `cap_drop: ["ALL"]`, `no-new-privileges:true`, `user: 1000:1000`, `pids_limit: 32`, `mem_limit: 192m`, `cpus: 1`, wyłącznie montowania `:ro`, brak powłoki w `entrypoint`.
- **Regresja po `PR #354`:** jądro Rust `49240031db71cb1a23ad2e839abbe1128bd83c483ac5f551a87359d06e2be37d`, ukierunkowany `pytest -v -rs` (6 plików): **`69 passed, 102 subtests passed in 1.37s`** (`0 failed`, `0 skipped`, `GOV-PASS`).

Utworzono **0 nowych kanonicznych ID Atlasu**; `execution_authority: false`, `acceptance_granted: false`, `auto_import: false`, `production_gate: HOLD`.

<!-- docs:section details -->
## Szczegóły odbioru `B3` Compose (`Docker 29.1.3` · `Compose 2.36.0`)

| Element | `py-b3` (`python 3.12.16`) | `node-b3` (`node v20.20.2`) | Zgodność |
| --- | --- | --- | --- |
| Obraz | `fabless/intake:r612-c13d5943ff6274bd6300` (`sha256:7a165b7ea911...`) | `node:20-alpine` (`node@sha256:fb4cd12c...`) | `pull_policy: never` |
| `primary` (`10000` `grosze`, `["SKU-A", "SKU-C"]`) | `sha256:680cfe59...8cd5` | `sha256:680cfe59...8cd5` | ✅ `MATCH` |
| `unsafeBigInt` (`9007199254740993`) | `sha256:a5cfa2cc...a7d1` | `sha256:a5cfa2cc...a7d1` | ✅ `MATCH` |
| `caseOrder` (`["B", "a"]`) | `sha256:57756e1d...3085` | `sha256:57756e1d...3085` | ✅ `MATCH` |
| 4 wspólne przypadki negatywne | `boolean_vs_number`, `integer_required`, `null_not_allowed`, `unknown_field` | identyczne kody | ✅ `MATCH` |
| `b5Suite` (`12/12`) & Markdown | `sha256:b8f23799...9fc86`, `DOCUMENT_ONLY` | n/d | ✅ `MATCH` |

### Rozdzielenie merge'ów

- **`autonomous-validator-proof` (`app/ifuri-validator-agent`):** PR `#349`, `#350`, `#351`, `#352`, `#353`, `#354`.
- **`manual-owner-override` (`tom-sapletta-com`):** PR **`#348`** (odnotowany oddzielnie).

<!-- docs:section validation -->
## Walidacja i artefakty

- Załącznik maszynowy: [atlas-r639-o01-b3-compose-lab-acceptance.report.json](atlas-r639-o01-b3-compose-lab-acceptance.report.json).
- Poprzedni odbiór `B0–B5`: [ATLAS_R639_O01_COTUTORIAL_B0_B5_CLOSURE_ACCEPTANCE.md](ATLAS_R639_O01_COTUTORIAL_B0_B5_CLOSURE_ACCEPTANCE.md).
- `PYTHONDONTWRITEBYTECODE=1 python3 -B infra/b3-lab/verify_compose_lab.py --compose-file compose.b3-lab.yml` -> **`verdict: "MATCH"`** (`12/12` `true`).
- `wellman run --allow-primary-venv -- <primary>/.venv/bin/pytest -v -rs` (6 plików): **`69 passed, 102 subtests passed in 1.37s`** (`GOV-PASS`).

<!-- docs:section risks -->
## Pozostałe granice `NOT_RUN` / `HOLD`

- **Żywe sesje wielu modeli (Gemini/Claude/Codex)** dla `B5`, **żywe metadane usług zewnętrznych** (PersonAuth/Tellmesh/Lockerless/Onitok) oraz **wdrożenie produkcyjne** pozostają **`NOT_RUN`** / **`HOLD`**.
- Cały zakres deterministyczny/offline **`B0–B4` + `B3` Compose + `B5` (`12/12`)** jest teraz w pełni zweryfikowany bez dostępu do sieci i bez zmian w plikach obcych (`cotutorial.zip`, `ticket/224`, `ticket-273`).
