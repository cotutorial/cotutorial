---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "diagnostic-flow",
  "kind": "analysis",
  "version": 2,
  "title": "Odbiór drogi od sygnału diagnostycznego do sprawdzonej naprawy",
  "status": "proposed",
  "owner": "cotutorial/cotutorial",
  "scope": "repository",
  "updated": "2026-12-17",
  "source_revision": "b3614986cc012268c6d5962b92a525aaaae2704b",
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
Po zmianach **wszystkie siedem wariantów daje właściwy wynik**. Pierwszy odbiór
([#242](https://github.com/cotutorial/cotutorial/pull/242)) wykrył duplikaty i odrzucane zgłoszenia.
Po poprawkach powtórzono go na scalonym kodzie.

Po 30 przebiegów na wariant i wersję, przed→po. Czasy w ms.

|Sygnał|Błędne|Duplikaty|Utracone|Potwierdzone|p50|p95|
|---|---|---|---|---|---|---|
|Seria HTTP 410|0→0|0→0|30→0|0→30|316→454|510→683|
|Brak źródła Docker|0→0|0→0|30→0|0→30|16→163|23→240|
|Konflikt wersji, dwa monitory|0→0|30→0|0→0|0→30|143→240|195→389|
|Nieaktualny raport|30→0|0→0|0→0|nie dotyczy|69→7|92→10|
|Aktualny raport (kontrola)|0→0|0→0|0→0|0→30|74→185|88→279|
|Brak potwierdzenia z SDK|0→0|0→0|0→0|0→30|94→280|107→585|
|Zgubiona odpowiedź GitHub|0→0|30→0|0→0|0→30|103→228|132→374|

Oczekiwane odmowy po zmianach: 780 z 780. Czas do potwierdzenia: p50 138–338 ms, p95 210–559 ms.

<!-- docs:section details -->
## Zakres i rozwiązanie

Droga obejmuje: wykrycie, rekord incydentu, jedną rezerwację dla wielu monitorów, zgłoszenie Planfile
i GitHub, etapy w Heyasa, przenośny dowód UriTask. Prawdziwy jest kod tych kroków. GitHub, Docker,
model i sama naprawa to atrapy. Strażnik nie wykrył żadnego niedozwolonego procesu, połączenia ani zapisu.
Dozwolony był odczyt commitu w repozytorium testowym.

Dłuższy czas po zmianach wynika głównie z kroków, których wcześniej nie było. Dla HTTP 410 liczba
zapytań do wycofanego modelu spadła z 54 do 18.

**Luki znalezione w pierwszym odbiorze:**

|Luka|Stan|
|---|---|
|Ponowienie po zgubionej odpowiedzi GitHub tworzyło drugie zgłoszenie (30 z 30)|naprawione, [Planfile #609](https://github.com/semcod/planfile/pull/609)|
|Planfile odrzucał zgłoszenie z Heyasa (HTTP 422)|naprawione, [Heyasa #1502](https://github.com/heyasa/heyasa/pull/1502)|
|Heyasa nie zapisywała późniejszego potwierdzenia GitHub|naprawione, Heyasa #1502|
|Modułu przyjęcia nie wywoływał żaden kod poza testami|jest proces, domyślnie wyłączony|
|Rekord incydentu tworzy tylko archiwum diagnostyczne|otwarte, [#241](https://github.com/cotutorial/cotutorial/issues/241)|

Dla pozostałych sygnałów rekord incydentu nadal buduje test.

<!-- docs:section validation -->
## Weryfikacja

|Repozytorium|Przed|Po|
|---|---|---|
|uritime/urtlog|5504f38|03de3b2|
|subactor/observability|2fa9077|345148c|
|semcod/planfile|c559299|6036de4|
|semcod/diagit|c086b1d|a5cf732|
|subactor/reflex|859aca2|43c8b56|
|heyasa/heyasa|588e771|79e8eff|
|uri-pot/uritask|ad2c8a5|c215769|

Python 3.13, Node 20, Bottlenecks 5d4a443, trzy przebiegi rozgrzewki, host z obciążeniem około 23.
Czasy nie obejmują sieci ani sekundowej przerwy Planfile między zapisami do GitHub. Zegar ponowień jest przesuwany.

```bash
python docs/benchmarks/diagnostic_flow.py measure --root po --variant candidate --out po.jsonl
python docs/benchmarks/diagnostic_flow.py report przed.jsonl po.jsonl
```

<!-- docs:section risks -->
## Ryzyka i następny krok

Niczego nie wdrożono. Wycofanie: Planfile #609 i Heyasa #1502 cofa się niezależnie, a proces w Heyasa
wyłącza brak zmiennej `HEYASA_INCIDENT_INTAKE`.

Przed włączeniem trzeba wdrożyć Planfile z #609. Wersja 0.1.123 nie obsługuje klucza deduplikacji
i Heyasa odmawia wtedy utworzenia zgłoszenia. Test wywołuje moduł przyjęcia wprost. Sam proces sprawdzają
testy w Heyasa. Wybór operacji przez model zmierzono osobno w [odbiorze ApiFit](APIFIT_ROLLOUT.md).
