---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "atlas-r644-p01-cotutorial-full-governed-qualification",
  "kind": "analysis",
  "version": 1,
  "title": "Atlas r6.44 P01 — odbiór CoTutorial na 4eb6fdb (pełny pytest, Compose B3 13/13, audyt 3 URN + runtimeRef)",
  "status": "proposed",
  "owner": "cotutorial/cotutorial",
  "scope": "repository",
  "updated": "2026-12-29",
  "source_revision": "4eb6fdb6bf364b70eedf5cc3fe669abf1cd1b06c",
  "priority": "P0",
  "evidence": [
    "repo://docs/ANALYSIS/atlas-r644-p01-cotutorial-full-governed-qualification.report.json",
    "repo://docs/ANALYSIS/ATLAS_R639_O01_B3_COMPOSE_LAB_ACCEPTANCE.md",
    "https://github.com/cotutorial/cotutorial/pull/356"
  ]
}
---

# Atlas r6.44 `P01` — odbiór CoTutorial (`4eb6fdb`)

<!-- docs:section summary -->
## Podsumowanie

W czystym worktree `ticket-280` na exact `origin/main` **`4eb6fdb6bf364b70eedf5cc3fe669abf1cd1b06c`** (po PR `#356`, bez modyfikacji kodu źródłowego ani testów) wykonano pełną kwalifikację offline Atlasu r6.44 **`P01`**:

- **Pełny `pytest` pod `wellman run`:** **`1273 passed, 102 subtests passed in 230.32s`** (`0 failed`, `0 skipped`, **`GOV-PASS: passed (0 errors, 0 warnings)`**).
- **Jądro Rust `cotutorial-kernel`:** `cargo test --locked` **`9 passed; 0 failed`**, `libcotutorial_kernel.so` SHA-256 **`49240031db71cb1a23ad2e839abbe1128bd83c483ac5f551a87359d06e2be37d`**.
- **Izolowane laboratorium Compose `B3` (po PR `#356`):** **`verdict: "MATCH"`**, **`13/13` sprawdzeń parytetu `true`** (w tym `unsafeInputBigIntMatch: true` dla `22527005336107228493`, Python `3.12.16` ↔ Node `v20.20.2`, `networkIsolated: true`).
- **`closure_cli run-b5` (deterministyczne fixture):** **`12/12 matched`** (`suiteDigest: sha256:b8f23799...9fc86`).
- **Audyt kontraktu 3 URN + `runtimeRef` (`Tutorial.from_dict`):** wykryto realną lukę schematu — wszystkie 5 pól na najwyższym poziomie kroku (`process_uri`, `input_urn`, `logic_urn`, `output_urn`, `runtimeRef`) są **pomijane przez `TutorialStep`**, natomiast zagnieżdżone w `human_input` / `actions` są zachowywane i uwzględniane w `plan_hash`. Cykle `depends_on` są odrzucane (`ValueError`).

**0 nowych kanonicznych ID Atlasu.** `execution_authority: false`, `acceptance_granted: false`, `auto_import: false`, `production_gate: HOLD`, `live_models_b5: NOT_RUN`.

<!-- docs:section details -->
## Szczegóły

| Kontrola | Narzędzie / zakres | Wynik |
| --- | --- | --- |
| Jądro Rust | `cargo test --locked` + `--release` | `9 passed; 0 failed`; SHA-256 `49240031...be37d` |
| Pełny zestaw testów | `wellman run --allow-primary-venv -- pytest -q` | **`1273 passed, 102 subtests passed`** (`230.32s`, `GOV-PASS`) |
| Compose `B3` offline | `infra/b3-lab/verify_compose_lab.py` (`Docker Compose 2.36.0`) | **`MATCH`**, **`13/13`**, `unsafeInputBigInt`: `22527005336107228493` |
| `closure_cli run-b5` | `python -B -m cotutorial.closure_cli run-b5` | **`12/12 matched`** (`8` valid, `4` negative) |
| `uriprocess.json` | odczyt rootowego kontraktu | `uriprocess.rust-package/v1`, `v0.12.0`, `16` `public_uris` |
| Sonda `Tutorial.from_dict` | top-level vs `human_input`/`actions` + cykl | top-level **5/5 dropped**; nested **5/5 preserved**; `plan_hash` czuły na zmianę `logic_urn`; cykl odrzucony |

Załącznik maszynowy: [atlas-r644-p01-cotutorial-full-governed-qualification.report.json](atlas-r644-p01-cotutorial-full-governed-qualification.report.json).

<!-- docs:section validation -->
## Ustalenia i walidacja

1. **Rozszerzony `B3` po PR `#356` jest potwierdzony end-to-end w Compose:** oba ramiona (`py-b3` `3.12.16` i `node-b3` `v20.20.2`) zwróciły identyczny `outputDigest` (`sha256:f3561a30...717ce`) i dokładnie `22527005336107228493` dla `unsafeInputBigInt` (`> 2^53`).
2. **Pełna regresja na `4eb6fdb` jest czysta:** `1273 passed, 102 subtests passed, 0 failed, 0 skipped` pod pełną bramką `governance-check.sh` (`GOV-PASS`).
3. **Luka kontraktu `TutorialStep` (`CONTRACT_GAP`):** `src/cotutorial/models.py` nie ma pól najwyższego poziomu `process_uri`, `input_urn`, `logic_urn`, `output_urn`, `runtimeRef`; `Tutorial.from_dict()` cicho je odrzuca. Przeniesienie ich do `human_input` (lub `actions`) zachowuje je i włącza do `plan_hash`.
4. **Równoległe repozytoria pozostają rozłączne i nietknięte:** `uritime/uribus` `fd789c1` (`214/0`), `uritime/urireactor` `3b1a8ba` (`85/85`), `tellmesh/uri2flow` (PR `#2/#3`), `semcod/apifit` (PR `#44`), `dockuri/willapx` (`ticket-230`/`ticket-231`), `prototypowanie/fabless` (`ticket-044`, `ticket-016 HOLD`).

<!-- docs:section risks -->
## Ryzyka i dalsze działania

1. Nie powtarzać kwalifikacji offline `4eb6fdb` (`1273/102`, Compose `B3` `13/13`, `closure_cli` `12/12`) ani strict profilu URI Bus `fd789c1` (`214/0`).
2. Jeśli docelowe integracje (`URI2Flow`, `URI Process`, `Reactor R1`) wymagają jawnych pól `process_uri`, `input_urn`, `logic_urn`, `output_urn` i `runtimeRef` na poziomie `TutorialStep`, dodać je w osobnym tickecie `application` (wraz z włączeniem do `compute_plan_hash()`), albo udokumentować `human_input` jako jedyne miejsce przenoszenia metadanych.
3. Utrzymać `live_models_b5: NOT_RUN`, `production_gate: HOLD`, `execution_authority: false` oraz `acceptance_granted: false` do czasu oddzielnej kwalifikacji żywych sesji modeli i decyzji właściciela.
