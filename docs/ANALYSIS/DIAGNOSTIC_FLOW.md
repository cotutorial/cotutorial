---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "diagnostic-flow",
  "kind": "analysis",
  "version": 1,
  "title": "Odbiór drogi od sygnału diagnostycznego do sprawdzonej naprawy",
  "status": "proposed",
  "owner": "cotutorial/cotutorial",
  "scope": "repository",
  "updated": "2026-12-17",
  "source_revision": "ba75d6dabdb84e750f60396c864ec670ccff36f1",
  "priority": "P2",
  "evidence": [
    "https://github.com/cotutorial/cotutorial/issues/192",
    "repo://docs/benchmarks/diagnostic_flow.py",
    "repo://docs/plan/diagnostic-flow.json"
  ]
}
---

# Odbiór drogi od sygnału diagnostycznego do sprawdzonej naprawy

<!-- docs:section summary -->
## Cel i rezultat

Kod siedmiu repozytoriów połączono w jeden test przed zmianami z planu i po nich.
Po zmianach sześć z siedmiu wariantów daje właściwy wynik. Całość **nie jest jeszcze gotowa
do wdrożenia**: po zgubionej odpowiedzi GitHub powstaje duplikat, a Planfile odrzuca zgłoszenie
przygotowane przez Heyasa.

Po 30 przebiegów na wariant i wersję, przed→po. Czasy w ms.

|Sygnał|Błędne|Duplikaty|Utracone|Potwierdzone|p50|p95|
|---|---|---|---|---|---|---|
|Seria HTTP 410|0→0|0→0|30→0|0→30|316→407|510→668|
|Brak źródła Docker|0→0|0→0|30→0|0→30|16→159|23→200|
|Konflikt wersji, dwa monitory|0→0|30→0|0→0|0→30|143→141|195→252|
|Nieaktualny raport|30→0|0→0|0→0|nie dotyczy|69→15|92→39|
|Aktualny raport (kontrola)|0→0|0→0|0→0|0→30|74→172|88→231|
|Brak potwierdzenia z SDK|0→0|0→0|0→0|0→30|94→180|107→272|
|Zgubiona odpowiedź GitHub|0→0|30→**30**|0→0|0→**0**|103→122|132→148|

Oczekiwane odmowy po zmianach: 780 z 780. Czas do potwierdzenia: p50 126–299 ms, p95 169–524 ms.

<!-- docs:section details -->
## Zakres i rozwiązanie

Droga obejmuje: wykrycie, rekord incydentu, jedną rezerwację dla wielu monitorów, zgłoszenie Planfile
i GitHub, etapy w Heyasa, przenośny dowód UriTask. Prawdziwy jest kod tych kroków. GitHub, Docker,
model i sama naprawa to atrapy. Strażnik nie wykrył żadnego niedozwolonego procesu, połączenia ani zapisu.
Dozwolony był odczyt commitu w repozytorium testowym.

Dłuższy czas po zmianach wynika głównie z kroków, których wcześniej nie było. Dla HTTP 410 liczba
zapytań do wycofanego modelu spadła z 54 do 18.

**Znalezione luki:**

- Planfile przez 60 s pamięta, że zgłoszenia nie ma, a ponawia już po 30 s. Tworzy więc drugie.
  Po usunięciu tego wpisu albo po 61 s duplikatu nie było. [#239](https://github.com/cotutorial/cotutorial/issues/239)
- Opis procesu z Heyasa dostaje HTTP 422, bo brakuje wymaganych pól. Test odnotował to i uzupełnił pola,
  żeby sprawdzić dalsze kroki. [#240](https://github.com/cotutorial/cotutorial/issues/240)
- Heyasa nie zapisuje potwierdzenia GitHub, które przyszło po przyjęciu, a modułu przyjęcia
  nie wywołuje jeszcze żaden kod poza testami (też #240).
- Rekord incydentu tworzy dziś tylko archiwum diagnostyczne. Dla pozostałych sygnałów zbudował go test.
  [#241](https://github.com/cotutorial/cotutorial/issues/241)

<!-- docs:section validation -->
## Weryfikacja

|Repozytorium|Przed|Po|
|---|---|---|
|uritime/urtlog|5504f38|03de3b2|
|subactor/observability|2fa9077|345148c|
|semcod/planfile|c559299|1699fea|
|semcod/diagit|c086b1d|a5cf732|
|subactor/reflex|859aca2|43c8b56|
|heyasa/heyasa|588e771|28a3569|
|uri-pot/uritask|ad2c8a5|c215769|

Python 3.13, Node 20, Bottlenecks 5d4a443, trzy przebiegi rozgrzewki, host z obciążeniem około 23.
Czasy nie obejmują sieci ani sekundowej przerwy Planfile między zapisami do GitHub. Zegar ponowień jest przesuwany.

```bash
python docs/benchmarks/diagnostic_flow.py measure --root po --variant candidate --out po.jsonl
python docs/benchmarks/diagnostic_flow.py report przed.jsonl po.jsonl
```

<!-- docs:section risks -->
## Ryzyka i następny krok

Niczego nie wdrożono. Wycofanie tego odbioru to cofnięcie jednego commitu. Przed włączeniem przepływu
trzeba zamknąć #239 i #240, a potem powtórzyć test. Wybór operacji przez model zmierzono osobno
w [odbiorze ApiFit](APIFIT_ROLLOUT.md).
