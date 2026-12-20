---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "subactor-chat",
  "kind": "analysis",
  "version": 4,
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

**Heyasa sama pobrała gotowe zadanie. Cykl z czatu WWW wymagał zgody.**
W Chrome na pulpicie Twinerd pytanie o stan otworzyło panel Subactora.
Polecenie cyklu zatrzymało się na przycisku „Wykonaj”. W osobnym teście
Subactor przekazał obsługę Heyasie. Po zmianie stanu zadania z `waiting_input`
na gotowe demon wykonał **0, 1, 0** zadań w kolejnych przebiegach.
Otworzył panel raz. Włączyliśmy tylko badaną część pętli na lokalnej kolejce.

<!-- docs:section details -->
## Rozpoznawanie poleceń

- Zainstalowany `cotutorial_ask` nie dopasował polskiego cyklu ani obu pytań
  o stan. Angielski cykl skierował do ogólnej obsługi interfejsu. Lokalny
  router z zadania 223 w 35 próbach MCP zwrócił 10 planów, 3 blokady i 22 prośby
  o doprecyzowanie. Wszystkie miały `execution_allowed=false`.
- W terminalu Heyasy polecenie „Wykonaj jeden cykl Subactor dla PLF-900001”
  uruchomiło dwa kliknięcia. Po udostępnieniu drugiego zadania harmonogram
  uruchomił kolejne dwa. Wynik powtórzył się po angielsku. Test uruchomił
  harmonogram i połączył kolejkę w pamięci z rzeczywistymi kliknięciami
  Twinerd przez adapter testowy.
- W trzech próbach z ustawieniem hosta `qwen3.5:4b` CoTutorial odrzucił wynik
  modelu i wybrał ten sam krok ręczny dla stanu, cyklu i zakazu. Po połączeniu
  lokalnych zmian 223, 227 i 1256 osiem poleceń zachowało identyczny skrót
  planu przed przekazaniem i po nim. Żadne nie wymagało połączenia z modelem.

<!-- docs:section validation -->
## Weryfikacja

Planfile dodawał `status=pending` do kroku w kopii wykonawczej. Sprawdziliśmy
te same 12 zleceń z hosta bez ich uruchamiania. Wcześniejsza wersja 1256
odrzuciła wszystkie, a poprawiona rozpoznała 12/12.

Subactor przygotował dziewięć fikcyjnych zleceń `dry_run` dla lokalnego API
Planfile. Po dwóch odczytach liczba uruchomień procesu spadła z 16 do 9.
Zakończyło się wyłącznie przygotowanie planu sprawdzenia stanu. Dwa pytania
o stan, dwa cykle i zadanie ogólne czekały na człowieka. Trzy zakazy
pozostały zablokowane. Powtórzenie testu dało ten sam wynik.

Wcześniej Heyasa kopiowała oczekiwaną wartość do `actual`. W czterech
z sześciu prób zapis sukcesu był sprzeczny z obserwacją w Chrome.
Po poprawce Heyasa odrzuciła sześć nieweryfikowalnych zleceń przed wykonaniem.
Cztery odrębne testy `tutorial/verify` sprawdziły przebieg kroków.

| Próba | Zdarzenia w Chrome | Wynik w Planfile |
| --- | --- | --- |
| Wysłanie tekstu | Wpis i kliknięcie, widoczny panel | Potwierdzono wykonanie kroków |
| Podgląd | Brak | Potwierdzono symulację |
| Brak pola | Brak | Otwarte |
| Zgoda człowieka | Brak | Otwarte |

[Wyniki i rewizje](../benchmarks/subactor_chat.json) obejmują 972 testy
CoTutorial, 216 Twinerd, 1140 Heyasy i osobną próbę 275 testów obu zmian
Heyasy. Zestawy częściowo się pokrywają. Dodatkowy test wykrył wcześniejsze
przekroczenie limitu wierszy w `hud_window.py`.

<!-- docs:section risks -->
## Ograniczenia i następny krok

- Na hoście o 12:35 UTC Heyasa zakwalifikowała 15 zadań i wykonała zero.
  Dziewięć z 12 zadań CoTutorial miało nierozstrzygnięte wykonanie,
  a trzy zakończyły się błędem procesu. O 12:37 UTC kontroler zgłaszał
  `execute_ready=false`. Zmiany pozostają lokalne.
- UriBus może oznaczyć nieudane wpisywanie jako `degraded`. Heyasa zatrzymuje
  wtedy kolejny krok. Sprawdzaj tekst u odbiorcy. Poprawnych było 12/20
  prób przy układzie US i 20/20 przy PL.
