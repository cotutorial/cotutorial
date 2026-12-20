---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "subactor-chat",
  "kind": "analysis",
  "version": 5,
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

**Heyasa pobiera gotowe zadania. Pełny cykl Subactora z czatu WWW wciąż
wymaga zgody.** W Chrome na pulpicie Twinerd pytanie o stan otworzyło
panel Subactora. Polecenie cyklu zatrzymało się na przycisku „Wykonaj”.
Samo otwarcie panelu nie potwierdza wykonania cyklu.

**Na hoście Heyasa błędnie zamknęła w Planfile cztery różne zlecenia.**
W pierwszych czterech przebiegach po restarcie, od 13:07 do 13:22 UTC, każde
zbadane zlecenie weryfikacji miało `dry_run=true`. CoTutorial zapisał
`awaiting_human`, a Heyasa potwierdziła sukces. Różnica między zapisanymi
czasami wynosiła 1,23–2,59 s. Powiązaliśmy każde potwierdzenie z rejestrem
Heyasy i jednym przebiegiem CoTutorial po treści wejścia, czasie i skrócie
planu. Nie ustaliliśmy, czy te zlecenia pochodziły z czatu.

<!-- docs:section details -->
## Rozpoznawanie poleceń

- W 35 próbach zainstalowany `cotutorial_ask` nie wskazał ani jednego
  adresu `subactor://`. Lokalny router z zadania 223 zwrócił 10 planów,
  w tym 9 przekazań do Heyasy, 3 blokady i 22 prośby o doprecyzowanie.
  Żadna odpowiedź MCP nie zezwalała na wykonanie.
- Samo dodanie routera pozostawiało wszystkie siedem badanych poleceń
  na ogólnej ścieżce obsługi zleceń. W połączeniu z zadaniem 227
  CoTutorial rozpoznał trzy blokady, poprosił raz o doprecyzowanie,
  dwa razy o udział człowieka i przygotował jeden plan sprawdzenia stanu.
  W osobnej próbie 18 poleceń z włączonym modelem nie wywołało modelu.
- W terminalu Heyasy polecenie „Wykonaj jeden cykl Subactor dla PLF-900001”
  uruchomiło dwa kliknięcia. Po dodaniu drugiego zadania harmonogram
  uruchomił kolejne dwa bez nowej wiadomości. Wynik powtórzył się po
  angielsku. W obu próbach pięć zakazów lub niejasnych poleceń dało zero
  żądań i kliknięć. Test uruchomił harmonogram Subactora i użył kontrolera
  testowego z kolejką w pamięci. Twinerd wykonywał rzeczywiste kliknięcia.

<!-- docs:section validation -->
## Weryfikacja wykonania

Demon Heyasy w odizolowanym teście obsługiwał tylko kolejkę Subactora.
Gdy zadanie wyszło ze stanu `waiting_input`, otworzył panel raz.
W trzech seriach liczba zakończeń w pięciu przebiegach wyniosła **0, 1, 0,
0, 0**. Zmiana opisu oczekującego cyklu wywołała jeden dodatkowy podgląd
bez kolejnego kliknięcia. Zakaz pozostał zablokowany.

W dwóch osobnych seriach Subactor utworzył po 20 fikcyjnych zleceń
`dry_run` dla lokalnego API Planfile. Zakończyło się wyłącznie przygotowanie
planu. Siedem zleceń czekało na człowieka, sześć wymagało doprecyzowania,
sześć pozostało zablokowanych. Drugi odczyt niczego nie powtórzył.

Lokalna Heyasa z zadania 1256 odrzuciła trzy zachowane odpowiedzi procesu
z hosta. Dla wszystkich czterech zleceń sprawdziliśmy też pary sztucznych
odpowiedzi różniących się wyłącznie stanem. Tylko `completed` potwierdzał
podgląd. Nie zmienialiśmy kolejki hosta.

[Wyniki i rewizje](../benchmarks/subactor_chat.json) obejmują 1043 testy
CoTutorial, 216 Twinerd, 1153 Heyasy i 288 testów połączonych zmian Heyasy.
Zestawy częściowo się pokrywają.

<!-- docs:section risks -->
## Ograniczenia i następny krok

- O 13:20 UTC kontroler zgłaszał `observe_ready=true` i `execute_ready=false`.
  Zmiany pozostają lokalne. Przed ponowieniem sprawdź stan czterech
  zamkniętych zleceń u odbiorcy i uzgodnij go z Planfile.
- W osobnej próbie terminala Heyasy 8 z 26 poleceń wywołało odczyt
  zmienionego identyfikatora z testowej kolejki mimo decyzji `clarify`
  w CoTutorial. Przykładowo `PŁF-009001` zmienił się w `PLF-009001`.
  Sprawdzaj identyfikator przed normalizacją tekstu.
- UriBus może oznaczyć nieudane wpisywanie jako `degraded`. Sprawdzaj tekst
  u odbiorcy. Poprawnych było 12/20 prób przy układzie US i 20/20 przy PL.
