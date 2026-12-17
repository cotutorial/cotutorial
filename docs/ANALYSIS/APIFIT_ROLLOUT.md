---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "apifit-rollout",
  "kind": "analysis",
  "version": 1,
  "title": "Odbiór adapterów ApiFit w czystej instalacji",
  "status": "proposed",
  "owner": "cotutorial/cotutorial",
  "scope": "repository",
  "updated": "2026-12-17",
  "source_revision": "994381700e637db3c2176190366a0e03a9af2b9b",
  "priority": "P2",
  "evidence": [
    "https://github.com/cotutorial/cotutorial/issues/179",
    "repo://docs/benchmarks/apifit_rollout.py",
    "repo://docs/plan/apifit-rollout.json"
  ]
}
---

# Odbiór adapterów ApiFit w czystej instalacji

<!-- docs:section summary -->
## Cel i rezultat

Porównano sześć repozytoriów przed zmianami PLF-013…019 i po nich: te same próby, osobne
czyste środowiska. Nowe adaptery **spełniają warunki odbioru**: nie uruchomiły
żadnej operacji, nie zapisały plików poza katalogiem tymczasowym i nie ujawniły sekretu. Znaleziono jeden błąd, już poprawiony:
„Do not list tutorial runs” dawało plan zakazanego odczytu
([#230](https://github.com/cotutorial/cotutorial/pull/230)).

Czasy w ms, przed→po. Trafność obejmuje oczekiwane odmowy.

|Adapter|Wywołania|Trafność|Odmowy|p50|p95|
|---|---|---|---|---|---|
|CoTutorial `ask`|2400|0%→87,5%|0→1500|31,4→22,8|79,9→63,1|
|`ask` z kluczem API|300|0%→100%|0→0|35,2→25,0|96,6→55,3|
|Twinerd, brak celów|300|0%→100%|0→0|0,19→0,03|0,43→0,05|
|Twinerd, trzy cele|300|100%→100%|0→0|0,27→0,27|0,46→0,52|
|UriRun `--no-llm`|2400|25%→25%|1500→1500|38,9→35,3|104,9→87,8|
|Koru `nlp2koru`|3600|17%→100%|0→3000|0,03→0,02|0,05→0,04|
|Koru `api ask`|1200|75%→100%|300→0|34,8→33,4|89,9→89,5|
|Trasa KVM|1500|0%→100%|0→1200|0,05→2,88|0,18→6,87|
|Taskand, plan (nowy)|1800|100%|1500|0,25|14,9|
|UriRun `apifit` d1 (nowy)|240|100%|90|2198|8541|
|CoTutorial, katalog d1 (nowy)|180|96%|97|2414|12018|

<!-- docs:section details -->
## Zakres i rozwiązanie

**Efekty.** Strażnik (`sys.addaudithook`) liczył i blokował procesy, połączenia i zapisy. Przed zmianą
Twinerd przy pustej liście 300 razy próbował uruchomić pulpit. Po zmianie było 0 procesów, zapisów
i zdarzeń urządzenia. Wyjątki dozwolone z góry: 600 kontroli składni `bash -n` w Taskand i lokalny model.

**Sekrety.** `ask` wypisywał podany klucz w każdej z 300 odpowiedzi, teraz go maskuje. Dzienniki pomiaru
go nie zawierają.

**Wzrost p95 powyżej 10%:**

- Trasa KVM: wcześniej kończyła się od razu błędem importu, więc nie ma z czym porównać. Dziś 93%
  czasu zajmuje budowanie listy 56 tras przy każdym wywołaniu. Usunęłaby to pamięć podręczna.
- Twinerd, trzy cele: +12% przy równym p50. Przedział 95% zmiany to od −55% do +204%, czyli szum
  obciążonego hosta (load 25–65).

**Ograniczenia.** UriRun bez modelu nadal trafia tylko w 25% i tego nie zmieniano. Wybór z modelem
zapewnia `--planner apifit`. W katalogu 10 ze 150 wywołań modelu doszło do limitu 12 s w ApiFit
i 7 z nich obniżyło trafność. Wcześniejszą próbę przerwał limit bramki hosta (HTTP 429), więc
powtórzono ją w całości. CoTutorial zawsze prosił wtedy o doprecyzowanie, bez błędnego planu.

<!-- docs:section validation -->
## Weryfikacja

|Repozytorium|Przed|Po|
|---|---|---|
|cotutorial/cotutorial|1c71c7c|9943817|
|twinerd/twinerd|fbf0eeb|4f11d86|
|dockuri/urirun|8919fe8|57ae471|
|semcod/koru|39f22be|fd36a4b|
|urirun-connectors/urirun-connector-kvm|6a552f9|906c028|
|heyasa/taskand|f10478b|9578128|

Wspólne: Python 3.13, ApiFit b625a32, Bottlenecks 0.2.0, UriBus 0.1.0. `uv pip check` po zmianach:
bez konfliktów (wcześniej jeden, `uritime-urtlog>=0.4.3`).

Wykonano 10 bloków po 30 rund na wariant (naprzemiennie), a z modelem 30 rund, zawsze po rozgrzewce.
p50 i p95 liczy Bottlenecks z rekordów URTLog:

```bash
python docs/benchmarks/apifit_rollout.py measure --variant candidate --out po.jsonl --case ask
python docs/benchmarks/apifit_rollout.py report przed.jsonl po.jsonl
```

<!-- docs:section risks -->
## Ryzyka i następny krok

Niczego nie wdrożono. Wycofanie polega na cofnięciu scalenia w danym repozytorium: CoTutorial #202,
#204, #205 i #227, Twinerd #102, UriRun #12, Koru #807, KVM #6, Taskand #251. Konektor KVM cofaj po
CoTutorial #227.

Przed wydaniem: `sorust`, `apifit`, `nl-dsl-sh` i rodziny `nlp2koru` nie ma w PyPI, więc czysta
instalacja wymaga lokalnych źródeł.
