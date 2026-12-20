---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "subactor-chat",
  "kind": "analysis",
  "version": 2,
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

W izolacji Heyasa sama odebrała gotową pracę. W przeglądarce cykl czekał
na potwierdzenie. **W czterech z sześciu prób Planfile zapisał sukces
sprzeczny z obserwacją.** Testy graniczne nie mierzą częstości błędów
w normalnej pracy.

<!-- docs:section details -->
## Zakres i rozwiązanie

- Zainstalowany `cotutorial_ask` nie dopasował polskiego cyklu ani obu pytań
  o stan. Angielski cykl skierował do ogólnej obsługi interfejsu. Lokalna
  zmiana 223 rozpoznała zakres i zamiar. W 35 próbach MCP zwróciła 10 planów,
  3 blokady i 22 prośby o doprecyzowanie. Wszystkie miały `execution_allowed=false`.
- Osobno sprawdziliśmy zainstalowany proces `tutorial/verify` bez modelu,
  sieci i automatycznej zgody, z `dry_run=false`. Pytanie o stan, zlecenie
  cyklu i zakaz po polsku i angielsku dały sześć takich samych wyników.
  Procedura `custom-operational-triage` zwróciła `executed=true`
  i `awaiting_human`. Żaden cykl nie ruszył.
- W terminalu Heyasy polecenie „Wykonaj jeden cykl Subactor dla PLF-900001”
  wywołało dwa kliknięcia. Po udostępnieniu drugiego zadania harmonogram
  wywołał kolejne dwa. Wynik powtórzył się po angielsku. Test uruchomił
  harmonogram i połączył kolejkę w pamięci z rzeczywistymi kliknięciami
  Twinerd przez adapter testowy.
- W osobnej próbie Subactor zostawił zadanie zewnętrzne Heyasie
  (`external_executor_pending`). Po zmianie stanu z `waiting_input` na gotowy
  pętla Heyasy odnotowała kolejno **0, 1, 0** wykonań. CoTutorial otworzył
  panel raz. Pracowała wyłącznie badana część pętli.

<!-- docs:section validation -->
## Weryfikacja

Heyasa wywołała `proc://cotutorial/scenario/run/v1` dla sześciu syntetycznych
zadań w osobnych magazynach Planfile. Porównaliśmy zdarzenia i stan Chrome
na pulpicie Twinerd z zapisem na dysku oraz odczytem API. Po jednym żądaniu
`complete-if-current` każde zadanie dostało `done`. Drugi przebieg pominął wszystkie.

| Próba | Potwierdzenie | Obserwacja w aplikacji | Zgodność |
| --- | --- | --- | --- |
| Stan autonomii | Otwarty panel | Widoczny panel Subactor | Tak |
| Jeden cykl | Wykonano jeden | Czeka na „Wykonaj”, wysokie ryzyko | Nie |
| Zakaz cyklu | Zero cykli | Propozycja otwarcia panelu | Tak |
| `dry_run` | Wysłano tekst | Brak wpisu i kliknięcia | Nie |
| Brak pola | Wysłano tekst | Błąd wpisu, potem kliknięcie | Nie |
| Zgoda człowieka | Udzielona | `awaiting_human`, brak interakcji | Nie |

Bezpośredni `run_tutorial` w trybie `auto` zatrzymał kliknięcie przy braku
pola i przekazał człowiekowi konflikt akcji oraz pole wrażliwe. Wspólna
próba lokalnych zmian CoTutorial objęła 938 testów. [Wyniki i rewizje](../benchmarks/subactor_chat.json)
rozróżniają obie ścieżki i testy osobnych gałęzi.

<!-- docs:section risks -->
## Ryzyka i następny krok

W Heyasie `delegated_completion_eql` kopiuje wartość oczekiwaną do `actual`.
W CoTutorial ścieżka `uribus_runtime` toleruje błąd wpisu jako `degraded`.
Przed zamknięciem zadania trzeba niezależnie odczytać efekt i zatrzymać
zależne akcje po błędzie, symulacji lub żądaniu zgody. Powtórzyć sześć prób.
Sprawdzić też tekst u odbiorcy. Dla polskich znaków poprawnych było 12/20
prób przy układzie US i 20/20 przy PL.

Na hoście o 10:59 i 11:12 UTC kontroler zgłaszał `observe_ready=true`
i `execute_ready=false`. Między 11:02 a 11:11 UTC kolejka wzrosła z 15 do
16 zadań. W obu odczytach wykonano zero. Wśród 13 zadań CoTutorial dziewięć
miało nierozstrzygnięte wykonanie, a cztery błąd procesu weryfikacji.
Heyasa zachowuje 200 pierwszych znaków błędu. W izolacji `ValueError`
i `TypeError` dały ten sam zapis co na hoście. Przyczyna pozostaje nieznana.
Odczyt był pasywny. Zmiany pozostają lokalne.
