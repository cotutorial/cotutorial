---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "atlas-r638-n01-cotutorial-acceptance",
  "kind": "analysis",
  "version": 2,
  "title": "Atlas r6.38 N01 — pełny lokalny odbiór CoTutorial (c32bf85) i readback GOV-WORK-START-001",
  "status": "proposed",
  "owner": "cotutorial/cotutorial",
  "scope": "repository",
  "updated": "2026-12-30",
  "source_revision": "c32bf854229e8bc610b6b52b18d7d715d5d26704",
  "priority": "P1",
  "evidence": [
    "repo://docs/ANALYSIS/atlas-r638-n01-cotutorial-acceptance.report.json"
  ]
}
---

# Atlas r6.38 N01 — pełny lokalny odbiór CoTutorial (`c32bf85`) i readback `GOV-WORK-START-001`

<!-- docs:section summary -->
## Podsumowanie

W czystym, zarządzanym worktree `ticket-267` na rewizji **`c32bf854229e8bc610b6b52b18d7d715d5d26704`** (po PR `#341`–`#344`) wykonano pełny lokalny odbiór `cotutorial/cotutorial` bez obchodzenia bramek governance i bez modyfikowania obcych gałęzi lub plików w primary checkoutcie.

<!-- docs:section details -->
## Wyniki lokalnych testów

- **Jądro Rust (`crates/cotutorial-kernel`):** `cargo build --release --locked` dał powtarzalny binarnie SHA-256 **`49240031db71cb1a23ad2e839abbe1128bd83c483ac5f551a87359d06e2be37d`** (identyczny z primary i `semcod/apifit#39`). `cargo test --locked`: **`9 passed; 0 failed`**.
- **CLI i semantyka negacji:** `cotutorial 0.12.0 (source=0.12.0@c32bf85, sorust:source-dev abi=v1 rust=49240031db71)`, **`32` subkomendy**, `detect_negation()`: **`8/8`**.
- **Wymiana Python → Node `v20.19.5`:** `1`/`1.0`/`1e0` → `true`, `true` → `false` (zgodność numeryczna JSON Schema).
- **Stage 3 (ukierunkowany `pytest`):** **`43 passed, 35 subtests passed in 0.31s`** (`GOV-PASS: 0 errors, 0 warnings`).
- **Pełny zestaw `pytest` (108 plików przez `wellman run`):** **`1245 passed, 1 failed, 35 subtests passed in 139.74s`** (`0` pominiętych, `GOV-PASS: 0 errors, 0 warnings`).
  - Jedyna porażka: `tests/test_runner_honesty.py::test_a_timeout_is_reported_with_its_budget_command_and_output` (linia `80`) — obcięcie komunikatu timeoutu w długiej ścieżce `.worktrees/ticket-267--.../.venv/bin/python` powoduje utratę fragmentu `time.sleep` w `result["message"]`. Nie poprawiano poza zakresem `ticket-267`; zalecany osobny krótki bilet bugfix.
- **`wellman check` (`v0.29.1`):** **`0 error(s), 4 warning(s)`** (`GOV-REQUIREMENT-UNVERIFIED`, `GOV-SECRET-PATTERN-003`, `GOV-BENEFIT-001` `uribus`, `GOV-BENEFIT-001` `urtlog`).

<!-- docs:section validation -->
## Readback `GOV-WORK-START-001`, `GOV-PACKAGING-003` i granica Docker

1. **`GOV-WORK-START-001` (`refs/heads/ticket/224-subactor-chat-evidence`):**
   - Lokalny ref `6601d863aa670066e7bbf2cc7ad0d7b1757b356c` jest **co do bajtu identyczny** ze squash-mergem PR `#285` (`22b33a367d14af482572d93505376caa4bb7bfb1`): `git diff 22b33a3 6601d86 -- docs/ANALYSIS/SUBACTOR_CHAT.md docs/benchmarks/subactor_chat.json project/ticket-224/` zwraca **`0` bajtów**.
   - Zdalny ref na `origin` nie istnieje (`REMOTE_224_REF_COUNT=0`).
   - Szerokie wywołanie `work_start_check.py --workstream integration` zwraca `RECONCILE` z powodu kolizji na `docs/README.md`; wskazanie rozłącznych ścieżek `--path` daje `NEW_TICKET_CANDIDATE` (`blockers: []`). Gałąź `ticket/224` pozostała nietknięta.
2. **`GOV-PACKAGING-003` na primary checkoutcie:**
   - Przyczyną był nieśledzony plik `cotutorial.zip` (`3 985 885` B, `2026-12-28 18:55:11 +0100`) wywołujący `GOV-TICKET-001`, a nie awaria zestawu testów. Plik pozostawiono bez zmian.
3. **Granica Docker i produkcja:**
   - `.governance/manifest.json` ustawia `docker.required: false`, a w repozytorium jest **`0` plików `Dockerfile*` / `compose*.yaml`**. Docker runtime, live MCP i produkcja pozostają **`NOT_RUN` / `HOLD`**.

<!-- docs:section risks -->
## Zalecenia (bez automatycznych mutacji)

1. Otworzyć osobny mały bilet `application` na skrócenie lub wypisanie ogona komendy w komunikacie timeoutu (`tests/test_runner_honesty.py:80`), aby pełny `pytest` przechodził w 100% również w długich ścieżkach `wellmanifest/worktrees` v5.
2. Opcjonalna higiena właścicielska (po stronie człowieka): usunięcie zmergowanego lokalnego refa `ticket/224-subactor-chat-evidence` oraz przeniesienie/usunięcie nieśledzonego `cotutorial.zip` z primary checkoutu.
3. Utrzymać produkcję i integracje live na `HOLD` (`execution_authority: false`, `auto_import: false`).
