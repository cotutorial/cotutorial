---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "subactor-chat",
  "kind": "analysis",
  "version": 9,
  "title": "Autonomia Subactora w czacie Heyasy przez CoTutorial i Twinerd",
  "status": "proposed",
  "owner": "cotutorial/cotutorial",
  "scope": "repository",
  "updated": "2026-12-20",
  "source_revision": "c65e124313a63e8e0b0f997eff5b3333b36c8cfd",
  "priority": "P1",
  "evidence": [
    "repo://docs/benchmarks/subactor_chat.json",
    "repo://src/cotutorial/uribus_runtime.py"
  ]
}
---

# Autonomia Subactora w czacie Heyasy przez CoTutorial i Twinerd

<!-- docs:section summary -->
## Co działa samodzielnie

**Heyasa pobiera zadania i ponawia odwracalny odczyt w izolacji; czat WWW tylko planuje.**
Po lokalnych poprawkach (`ticket-223`, `ticket-155`, `ticket-1261`, `ticket-1262`,
oraz niezatwierdzonej łatce `ticket-484` w `subactor/core`) czat WWW w Chrome
rozpoznaje również formę „Subactora” (48/48 prób), a demon Heyasy wznawia
przejściowo przerwany odczyt i podejmuje zadanie dodane po okresie bezczynności.

**Na hoście produkcyjnym autonomia pozostaje zablokowana.** Odczyt z 19:16 UTC
potwierdza `execute_ready=false` i `autonomy_ready=false`. W kolejce hosta
(`tick=50`) dwa zlecenia `verify/v1` ze stanem `awaiting_human` nadal miały
w Planfile status `done` mimo odrzucenia przez lokalny weryfikator.

<!-- docs:section details -->
## Czat WWW, terminal i ponowienie w izolacji

W dwóch sesjach Chrome na Twinerd (odwrotna kolejność 24 poleceń, 48 wysłań)
czat WWW z lokalnym planerem `ticket-223` i routerem `ticket-155` zwrócił w każdej
serii: 4 podglądy stanu, 4 podglądy cyklu, 6 blokad i 10 próśb o doprecyzowanie
(zero wywołań modelu i zero zapisanych planów). Podłączony MCP w 48 próbach
nie wskazał żadnego celu `subactor://`.

W terminalu Heyasy na izolowanym pulpicie Twinerd (`ticket-1261`, `ticket-1262`):
- 38 poleceń (2 serie × 19): po 2 cykle automatyczne i 1 potwierdzonym na serię;
  6 błędnych zapisów numeru (`PŁF-003`, `PLF-00 3`) odrzucono bez I/O.
- 12 świeżych sesji z kolizją tytułów Planfile wykonało 0 błędnych odczytów.
- W próbach demona `pro-typed4` ponowił przejściowy błąd kroku `verify` i ukończył
  `PLF-006` w 2. podejściu; `pro-denied1` (`retryable=false`) pominął ponowienie
  w 3 kolejnych cyklach; `pro-late2` wykrył i ukończył nowe zadanie `PLF-008`
  po 12 s ciszy bez kolejnego polecenia.

<!-- docs:section validation -->
## Wyniki testów i stan zmian

| Zakres | Wynik | Stan zapisu |
| --- | --- | --- |
| Portal WWW (`ticket-155`) | 389 testów, 63 podtesty | Lokalny commit `f0cabd3` |
| Planer (`ticket-223`) | 763 testy | Lokalny commit `0952529` |
| Parser i selektor (`1261`, `1262`) | 577+81 oraz 531 testów | Lokalne commity `4e4a793c`, `ec62d1d4` |
| Founder retry (`subactor/core` `484`) | 62 jednostkowe, 2720/2728 pakiet | Zmiana w `stage` (bez commitu) |

Odczyty hosta (17:00 UTC i 19:16 UTC) były wyłącznie w trybie GET (`executed=2`,
`execution_proven=0`, `external_effect_verified=0`). Szczegóły i skróty w
[wynikach pomiarów](../benchmarks/subactor_chat.json).

<!-- docs:section risks -->
## Ograniczenia i otwarte blokady

- **Dzierżawa `subactor/core` `ticket-484`**: wygasła dla sesji `agent:codex`,
  a repozytorium ma wyłączone automatyczne przejęcie (`POLICY_DISABLED`). Zmiana
  pozostaje nietknięta w `stage` do wznowienia przez właściciela.
- **Pamięć podręczna `NLPipeline`**: bezpośrednie wywołanie po odczycie `PLF-003`
  zwraca wynik z cache dla 3 zniekształconych numerów; bramka czatu je odrzuca,
  a plik należy do `heyasa/ticket-1251`.
- **Warstwa produkcyjna**: żadna z opisanych poprawek nie została opublikowana
  ani wdrożona (`execute_ready=false`, `autonomy_ready=false`).
