# Documentation — cotutorial/cotutorial

- [Overview](../README.md)

- [Autonomia Subactora w czacie Heyasy przez CoTutorial i Twinerd](ANALYSIS/SUBACTOR_CHAT.md) — porównanie czatu WWW, terminala i MCP, praca w tle, błędne zamknięcia w Planfile oraz [wyniki pomiarów i źródła decyzji](benchmarks/subactor_chat.json).

- [OPERATIONS.md](OPERATIONS.md) — what a green step proves: probes, allowlists, executors, receipts, the observed output of a run, and moving an env file's secrets into Lockerless

- [DEVELOPMENT.md](DEVELOPMENT.md) — source builds, JSON generate/verify pairs, and the pinned built-in template resources in a release wheel

- [ANALYSIS/PUBLIC_SURFACE_AUDIT.md](ANALYSIS/PUBLIC_SURFACE_AUDIT.md) — audit of cotutorial.com, docs., api., get. and user. (2026-12-16): version drift, API index vs OpenAPI, missing llms.txt, shell probe semantics

- [Kolejka refaktoryzacji CoTutorial z ApiFit i Bottlenecks](plan/apifit-rollout.json) — 9 zadań w 5 falach dla 6 repozytoriów. Zacznij od [PLF-013](https://github.com/cotutorial/cotutorial/issues/172). Pole `after` określa zależności, a `rank` kolejność wyboru.

- [Odbiór adapterów ApiFit](ANALYSIS/APIFIT_ROLLOUT.md) — pomiar sześciu repozytoriów przed PLF-013…019 i po nich (2026-12-17): trafność, odmowy, p50/p95, wycofanie. Skrypt: [benchmarks/apifit_rollout.py](benchmarks/apifit_rollout.py)

- [Odbiór drogi od sygnału do naprawy](ANALYSIS/DIAGNOSTIC_FLOW.md) — siedem wariantów przed zmianami D01…D11 i po nich (2026-12-17): duplikaty, utraty, odmowy, czas oraz stan znalezionych luk. Skrypt: [benchmarks/diagnostic_flow.py](benchmarks/diagnostic_flow.py)
- [Plan wdrożenia drogi od sygnału do naprawy](ANALYSIS/DIAGNOSTIC_ROLLOUT.md) — co już działa na stacji roboczej, pięć kroków, sprawdzenie i wycofanie każdego (2026-12-17).

- [Diagnostyka i ponowne użycie operacji w CoTutorial](plan/diagnostic-flow.json) — przyczyny alarmów, próby NL i 12 zadań uzupełniających. [D01](https://github.com/cotutorial/cotutorial/issues/181), [D02](https://github.com/cotutorial/cotutorial/issues/182) i [D03](https://github.com/cotutorial/cotutorial/issues/183) można rozpocząć równolegle. Oba plany obejmują 21 zadań w 6 etapach.
