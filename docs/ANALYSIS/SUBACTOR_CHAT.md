---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "subactor-chat",
  "kind": "analysis",
  "version": 3,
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
## Cel i rezultat

**Heyasa sama pobrała nowe zadanie. Pełnego wykonania z czatu WWW nie potwierdziliśmy.**
W przeglądarce polecenie sprawdzenia stanu otworzyło panel, a cykl czekał na zgodę. Planfile zapisał sukces sprzeczny
z obserwacją w czterech z sześciu prób granicznych. Po lokalnej poprawce
Heyasa odmówiła wszystkich sześciu zleceń przed wykonaniem, ponieważ nie
umiała potwierdzić żądanych skutków. Sprawdziliśmy też cztery zadania
z obsługiwanym warunkiem weryfikacji.

<!-- docs:section details -->
## Zakres i rozwiązanie

- Zainstalowany `cotutorial_ask` nie dopasował polskiego cyklu ani obu pytań
  o stan. Angielski cykl skierował do ogólnej obsługi interfejsu. Lokalny
  router z zadania 223 w 35 próbach MCP zwrócił 10 planów, 3 blokady i 22 prośby
  o doprecyzowanie. Wszystkie miały `execution_allowed=false`.
- W terminalu Heyasy polecenie „Wykonaj jeden cykl Subactor dla PLF-900001”
  uruchomiło dwa kliknięcia. Po udostępnieniu drugiego zadania harmonogram
  uruchomił kolejne dwa. Wynik powtórzył się po angielsku. Test uruchomił
  harmonogram i połączył kolejkę w pamięci z rzeczywistymi kliknięciami
  Twinerd przez adapter testowy.
- W osobnej próbie Subactor zostawił zadanie Heyasie
  (`external_executor_pending`). Po zmianie z `waiting_input` na gotowe
  pętla Heyasy odnotowała **0, 1, 0** wykonań w kolejnych przebiegach. Panel otworzył się raz.
  Pracowała wyłącznie badana część pętli.

<!-- docs:section validation -->
## Weryfikacja

Każde zadanie miało własny lokalny magazyn Planfile. Porównaliśmy zdarzenia
Chrome na pulpicie Twinerd z zapisem na dysku i odczytem API.
Przed poprawką `proc://cotutorial/scenario/run/v1` dało sześć wpisów
`done`. Drugi przebieg pominął wszystkie zadania.

| Próba | Potwierdzenie | Obserwacja przed poprawką | Zgodność |
| --- | --- | --- | --- |
| Stan autonomii | Otwarty panel | Widoczny panel Subactor | Tak |
| Jeden cykl | Wykonano jeden | Czeka na „Wykonaj” | Nie |
| Zakaz cyklu | Zero cykli | Propozycja otwarcia panelu | Tak |
| `dry_run` | Wysłano tekst | Brak wpisu i kliknięcia | Nie |
| Brak pola | Wysłano tekst | Błąd wpisu, potem kliknięcie | Nie |
| Zgoda człowieka | Udzielona | `awaiting_human` | Nie |

Wcześniej Heyasa kopiowała oczekiwaną wartość do `actual`. Po zmianie w zadaniu
1256 Heyasa sprawdza dowody z każdego kroku. W czterech dodatkowych próbach `tutorial/verify` warunek
`cotutorial-verify-completed` dotyczył weryfikacji kroków. Otwarty panel
dał potwierdzenie `run`, a symulacja `preview` bez zdarzeń w interfejsie.
Przy braku pola lub oczekiwaniu na człowieka nie było kliknięć ani zamknięcia
zadania. Ponowienie kolejki nie powtórzyło akcji.

[Wyniki i rewizje](../benchmarks/subactor_chat.json) obejmują 938 testów
CoTutorial, 216 testów Twinerd, 838 testów Heyasy i osobną próbę 226
testów obu zmian Heyasy. W dodatkowym zestawie Heyasy przeszły 162 testy.
Jeden wykrył wcześniejsze przekroczenie limitu wierszy w `hud_window.py`.

<!-- docs:section risks -->
## Ryzyka i następny krok

- Bez modelu sześć poleceń PL i EN trafiło do tej samej procedury
  `awaiting_human`. Poprawka usunęła błędne zgłoszenie sukcesu.
  Wywołanie `tutorial/verify` nie korzysta automatycznie z planu `cotutorial_ask`.
- UriBus nadal może oznaczyć nieudane wpisywanie jako `degraded`.
  Heyasa zatrzymuje wtedy kolejny krok. Tekst wymaga sprawdzenia u odbiorcy.
  Poprawnych było 12/20 prób przy układzie US i 20/20 przy PL.
- Na hoście o 11:42 UTC Heyasa zakwalifikowała 15 zadań i wykonała zero.
  Dziewięć z 12 zadań CoTutorial miało nierozstrzygnięte wykonanie,
  a trzy zakończyły się błędem procesu. O 11:45 UTC kontroler zgłaszał `execute_ready=false`.
  Nie ponawialiśmy pracy na hoście. Zmiany pozostają lokalne.
