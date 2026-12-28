---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "atlas-r639-o01-cotutorial-b0-b5-closure-acceptance",
  "kind": "analysis",
  "version": 1,
  "title": "Atlas r6.39 O01 — odbiór zamknięcia CoTutorial B0–B5 na 8009db8",
  "status": "proposed",
  "owner": "cotutorial/cotutorial",
  "scope": "repository",
  "updated": "2026-12-28",
  "source_revision": "8009db8439e10c04de62938021bd34755df3c58d",
  "priority": "P1",
  "evidence": [
    "repo://docs/ANALYSIS/atlas-r639-o01-cotutorial-b0-b5-closure-acceptance.report.json",
    "repo://docs/ANALYSIS/ATLAS_R638_N01_COTUTORIAL_ACCEPTANCE.md"
  ]
}
---

# Atlas r6.39 O01 — odbiór zamknięcia CoTutorial `B0–B5` (`8009db8`)

<!-- docs:section summary -->
## Podsumowanie

W czystym worktree `ticket-274` na pojedynczej, bieżącej rewizji **`8009db8439e10c04de62938021bd34755df3c58d`** (po PR `#344`–`#350`) przeprowadzono niezależny odbiór lokalny bramek **`B0–B5`** z `COTUTORIAL-CLOSURE.md` (`O01`):

- **`B0` (`PASS_LOCAL`):** `cotutorial 0.12.0` (`source=0.12.0@8009db8`), jądro Rust `crates/cotutorial-kernel v0.2.0` — powtarzalny SHA-256 **`49240031db71cb1a23ad2e839abbe1128bd83c483ac5f551a87359d06e2be37d`** (`cargo test --locked`: **`9 passed; 0 failed`**), `32` subkomendy CLI, `13` szablonów w `src/cotutorial/data/builtin-templates.json`, `node v20.19.5`, `docker.required: false` (`0` plików `Dockerfile*`/`compose*`).
- **`B1` (`PASS_LOCAL_GOVERNED`):** pełny zestaw `pytest -q -rs` przez `wellman run --allow-primary-venv` na wszystkich **`110` plikach testowych**: **`1267 passed, 74 subtests passed in 125.62s`** (`0 failed`, `0 skipped`, `GOV-PASS: passed (0 errors, 0 warnings)`).
- **`B2–B4` (`PASS_OFFLINE_CONTRACTS`):** ukierunkowany `pytest -v -rs` (5 plików): **`63 passed, 74 subtests passed in 0.70s`** (`0 failed`, `0 skipped`), w tym **`test_rust_kernel_negation_spot_check PASSED`** (PR `#350` usunął `skipTest`) oraz parytet Python ↔ Node `v20.19.5`.
- **`B5` (`PASS_DETERMINISTIC_ONLY`):** `run_deterministic_b5_suite()`: **`12/12 matched`** (`8` `ALLOW`, `4` `REFUSE`, `deterministicMatchRate: 1.0`, `suiteDigest: sha256:b8f23799...9fc86`, `executionAuthority: false`, `acceptanceGranted: false`, `productionGate: HOLD`). Żywe sesje modeli (Gemini/Claude/Codex) pozostają **`NOT_RUN`** (`tokens/cost/latency = null`).

Utworzono **0 nowych kanonicznych ID Atlasu**; `execution_authority: false`, `acceptance_granted: false`, `auto_import: false`, `production_gate: HOLD`.

<!-- docs:section details -->
## Macierz bramek `B0–B5` i historia PR `#344`–`#350`

| Bramka | Stan | Zweryfikowany dowód na `8009db8` | Pozostaje `NOT_RUN` / `HOLD` |
| --- | --- | --- | --- |
| `B0` | `PASS_LOCAL` | `HEAD 8009db8`, Rust `.so` `49240031db71...`, `9/9` `cargo test`, `32` subkomendy, `13` szablonów JSON, `node v20.19.5` | `cotutorial.zip` (`3 985 885` B), `ticket/224` (`6601d86`) i równoległy `ticket-273` nietknięte |
| `B1` | `PASS_LOCAL_GOVERNED` | `110` plików: **`1267 passed, 74 subtests passed in 125.62s`**, `0 failed`, `0 skipped`, `GOV-PASS` | Brak |
| `B2` | `PASS_OFFLINE_CONTRACTS` | `MISSING` vs `NULL`, `UNKNOWN`, `boolean_vs_number`, `version_conflict`, `unit_mismatch`, `lossy_roundtrip`, `registry_metadata` | Brak |
| `B3` | `PASS_OFFLINE_CONTRACTS` | JSON/YAML/OQL/Policy DSL identyczny digest, Python ↔ Node `v20.19.5`, Rust `detect_negation` bez `skipTest` | Laboratorium Compose (`NOT_RUN`, `docker.required: false`) |
| `B4` | `PASS_OFFLINE_CONTRACTS` | `MATCH`, `UNKNOWN`, `DUPLICATE`, `WARNING`, `ERROR`, nieaktualny Procache (`acceptanceGranted: false`) | Żywe metadane PersonAuth/Tellmesh/Lockerless/Onitok (`NOT_RUN`) |
| `B5` | `PASS_DETERMINISTIC_ONLY` | `12/12` scenariuszy deterministycznych (Fabless, PrintOS, URIReflect, Markdown, 4 odmowy), `1.0` | Porównawcze sesje Gemini/Claude/Codex (`NOT_RUN`, `null`) |

### Rozdzielenie merge'ów (`b9618fd..8009db8`)

- **`autonomous-validator-proof` (`app/ifuri-validator-agent`):** PR `#344` (`c32bf85`), `#345` (`00a64d9`), `#346` (`ae73b0e`), `#347` (`066c107`), `#349` (`b3e55de`), `#350` (`8009db8`).
- **`manual-owner-override` (`tom-sapletta-com`):** PR **`#348`** (`9a623a0c84`, `ticket-270`) — odnotowany oddzielnie.

<!-- docs:section validation -->
## Walidacja i artefakty

- Załącznik maszynowy: [atlas-r639-o01-cotutorial-b0-b5-closure-acceptance.report.json](atlas-r639-o01-cotutorial-b0-b5-closure-acceptance.report.json).
- Poprzedni odbiór r6.38: [ATLAS_R638_N01_COTUTORIAL_ACCEPTANCE.md](ATLAS_R638_N01_COTUTORIAL_ACCEPTANCE.md).
- `test_cotutorial_closure_b2_b4.py`, `test_cotutorial_closure_b5.py`, `test_evidence_acceptance.py`, `test_registry_evidence.py`, `test_registry_metadata.py`: **`63 passed, 74 subtests passed in 0.70s`**.
- Pełny zestaw `pytest -q -rs` (110 plików): **`1267 passed, 74 subtests passed in 125.62s`** (`GOV-PASS: passed (0 errors, 0 warnings)`).

<!-- docs:section risks -->
## Granice i ryzyka

- `B0–B4` oraz deterministyczny podzbiór `B5` (`12/12`) są w pełni zweryfikowane offline na `8009db8`; **nie oznacza to** odbioru żywych sesji wielu modeli (Gemini/Claude/Codex), laboratorium Compose ani usług zewnętrznych (PersonAuth/Tellmesh/Lockerless/Onitok) — pozostają **`NOT_RUN`**.
- `execution_authority: false`, `acceptance_granted: false`, `auto_import: false`, `production_gate: HOLD`.
- Równoległy worktree `ticket-273--b4-mirror-evidence` oraz historyczne `ticket/224` i `cotutorial.zip` na primary checkoutcie pozostawiono bez zmian.
