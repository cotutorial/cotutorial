---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "diagnostic-flow",
  "kind": "analysis",
  "version": 4,
  "title": "Odbiór drogi od sygnału diagnostycznego do sprawdzonej naprawy",
  "status": "proposed",
  "owner": "cotutorial/cotutorial",
  "scope": "repository",
  "updated": "2026-12-17",
  "source_revision": "ae7fd10c1b98840a66918d46ea502987367b83a5",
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

Kod ośmiu repozytoriów połączono w jeden test przed zmianami z planu i po nich.
Po zmianach **wszystkie siedem wariantów daje właściwy wynik**. Pierwszy odbiór
([#242](https://github.com/cotutorial/cotutorial/pull/242)) wykrył duplikaty i odrzucane zgłoszenia.
Po poprawkach powtórzono go. **Rekordy incydentów pochodzą teraz z samych monitorów**, a nie z testu.

Po 30 przebiegów na wariant i wersję, przed→po. Czasy w ms.

|Sygnał|Błędne|Duplikaty|Utracone|Potwierdzone|p50|p95|
|---|---|---|---|---|---|---|
|Seria HTTP 410|0→0|0→0|30→0|0→30|316→326|510→503|
|Brak źródła Docker|0→0|0→0|30→0|0→30|16→139|23→216|
|Konflikt wersji, dwa monitory|0→0|30→0|0→0|0→30|143→124|195→158|
|Nieaktualny raport|30→0|0→0|0→0|nie dotyczy|69→6|92→6|
|Aktualny raport (kontrola)|0→0|0→0|0→0|0→30|74→107|88→131|
|Brak potwierdzenia z SDK|0→0|0→0|0→0|0→30|94→106|107→125|
|Zgubiona odpowiedź GitHub|0→0|30→0|0→0|0→30|103→124|132→182|

Oczekiwane odmowy po zmianach: 810 z 810. Czas do potwierdzenia: p50 95–225 ms, p95 113–316 ms.
Pomiary wykonano przy różnym obciążeniu hosta, więc czasów przed i po nie należy porównywać wprost.

<!-- docs:section details -->
## Zakres i rozwiązanie

Droga obejmuje: wykrycie, rekord incydentu, jedną rezerwację dla wielu monitorów, zgłoszenie Planfile
i GitHub, etapy w Heyasa, przenośny dowód UriTask. Prawdziwy jest kod tych kroków. GitHub, Docker,
model i sama naprawa to atrapy. Strażnik nie wykrył żadnego niedozwolonego procesu, połączenia ani zapisu.
Dozwolony był odczyt commitu w repozytorium testowym.

Dla HTTP 410 liczba zapytań do wycofanego modelu spadła z 54 do 18.

**Luki znalezione w pierwszym odbiorze:**

|Luka|Stan|
|---|---|
|Ponowienie po zgubionej odpowiedzi GitHub tworzyło drugie zgłoszenie (30 z 30)|naprawione, [Planfile #609](https://github.com/semcod/planfile/pull/609)|
|Planfile odrzucał zgłoszenie z Heyasa (HTTP 422)|naprawione, [Heyasa #1502](https://github.com/heyasa/heyasa/pull/1502)|
|Heyasa nie zapisywała późniejszego potwierdzenia GitHub|naprawione, Heyasa #1502|
|Modułu przyjęcia nie wywoływał żaden kod poza testami|jest proces, domyślnie wyłączony; rekordy z URTLog nie są mu jeszcze przekazywane, [#248](https://github.com/cotutorial/cotutorial/issues/248)|
|Rekord incydentu tworzyło tylko archiwum diagnostyczne|naprawione: [URTLog #280](https://github.com/uritime/urtlog/pull/280), [Diagit #131](https://github.com/semcod/diagit/pull/131), [Monag #213](https://github.com/semcod/monag/pull/213) i [#214](https://github.com/semcod/monag/pull/214)|

**Co dają prawdziwe rekordy:** 18 błędów HTTP 410 trafia do jednego zgłoszenia, a Reflex podaje ten sam
skrót incydentu. Monag i Diagit zgłaszają konflikt wersji pod jednym skrótem. Naprawę konfliktu
potwierdza ponowny odczyt Monaga. Przy braku potwierdzenia z SDK i zgubionej odpowiedzi GitHub
sygnałem jest ten sam konflikt wersji. Rekord w zgłoszeniach autodiagnozy Monaga (#214) sprawdzono osobno,
z prawdziwym API Planfile.

<!-- docs:section validation -->
## Weryfikacja

|Repozytorium|Przed|Po|
|---|---|---|
|uritime/urtlog|5504f38|b19d32d|
|subactor/observability|2fa9077|345148c|
|semcod/planfile|c559299|6036de4|
|semcod/diagit|c086b1d|023558e|
|semcod/monag|—|c3f538a (#214)|
|subactor/reflex|859aca2|43c8b56|
|heyasa/heyasa|588e771|79e8eff|
|uri-pot/uritask|ad2c8a5|3626f23|

Python 3.13, Node 20, Bottlenecks 5d4a443, trzy przebiegi rozgrzewki, host z obciążeniem około 9.
Czasy nie obejmują sieci ani sekundowej przerwy Planfile między zapisami do GitHub. Zegar ponowień jest przesuwany.

```bash
python docs/benchmarks/diagnostic_flow.py measure --root po --variant candidate --out po.jsonl
python docs/benchmarks/diagnostic_flow.py report przed.jsonl po.jsonl
```

<!-- docs:section risks -->
## Ryzyka i następny krok

Część zmian działa na stacji roboczej od aktualizacji głównych katalogów; stan i dalsze kroki opisuje
[plan wdrożenia](DIAGNOSTIC_ROLLOUT.md). Wycofanie: Planfile #609 i Heyasa #1502 cofa się niezależnie, a proces w Heyasa
wyłącza brak zmiennej `HEYASA_INCIDENT_INTAKE`.

Monitory wydają rekordy tylko po ustawieniu `URTLOG_INCIDENT_OWNER` i `URTLOG_INCIDENT_ENVIRONMENT`.
Przed włączeniem trzeba wdrożyć Planfile z #609. Wersja 0.1.123 nie obsługuje klucza deduplikacji
i Heyasa odmawia wtedy utworzenia zgłoszenia. Test sam przekazuje rekordy i wywołuje moduł przyjęcia wprost.
Sam proces sprawdzają testy w Heyasa. Wybór operacji przez model zmierzono osobno w [odbiorze ApiFit](APIFIT_ROLLOUT.md).
