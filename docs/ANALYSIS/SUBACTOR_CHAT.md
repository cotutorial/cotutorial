---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "subactor-chat",
  "kind": "analysis",
  "version": 7,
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

**Heyasa sama pobiera gotowe zadania. Żadna z 12 wiadomości w czacie WWW
nie uruchomiła cyklu Subactora.** Dwie otworzyły panel w Chrome na pulpicie
Twinerd. Wyniki powtórzyły się po odwróceniu kolejności.

**Heyasa błędnie zamknęła w Planfile 10 różnych zleceń weryfikacji.**
W pierwszych 10 przebiegach po restarcie (13:07:15–13:45:59 UTC) CoTutorial
zapisał `awaiting_human` dla każdego zlecenia `dry_run`. Heyasa potwierdziła
sukces. Kod bazowy uznawał symulację za udaną i kopiował wartość oczekiwaną
do pola wyniku. Dopasowaliśmy potwierdzenia do wejść, czasów i skrótów
planów. Nie ustaliliśmy, czy zlecenia pochodziły z czatu.

<!-- docs:section details -->
## Rozpoznawanie poleceń

Porównaliśmy czat na serwerze testowym z osobnymi zapytaniami MCP.
Nie klikaliśmy „Wykonaj”.

| Wiadomości | Czat WWW | Lokalny CoTutorial |
| --- | --- | --- |
| Pokaż stan PL i EN | Otworzył panel | Zaplanował odczyt stanu |
| Cykl z jednym numerem PL | Poprosił o zgodę, wysokie ryzyko | Zaplanował cykl |
| Ten sam cykl EN | Zaproponował panel | Zaplanował cykl |
| Dwa zakazy | Zaproponował panel | Zablokował oba |
| Pytanie o stan | Zaproponował panel | Zaplanował odczyt |
| Pięć niejasnych poleceń | Cztery działania wysokiego ryzyka i jedna propozycja panelu | Poprosił o szczegóły |

Wszystkie pięć propozycji wysokiego ryzyka pasowało do reguły Willmux
„wykonaj …” (`act`). Planer PHP proponował panel po dopasowaniu nazwy
Subactora, również przy zakazach.

W dwóch seriach po 35 prób podłączony `cotutorial_ask` nie wskazał
żadnego adresu `subactor://`. Lokalny router z zadania 223 wskazał
9 przekazań do Heyasy. Żadna odpowiedź MCP nie zezwalała na wykonanie.
Po zmianie 227 CoTutorial zachował decyzje routera w instrukcjach.

W terminalu Heyasy polecenie „Wykonaj jeden cykl Subactor dla PLF-900001” wywołało
dwa kliknięcia. Po dodaniu zadania harmonogram uruchomił kolejne dwa bez
wiadomości. Wynik powtórzył się po angielsku. Pięć prób kontrolnych dało
zero żądań i kliknięć. Test uruchomił harmonogram i kontroler testowy
z kolejką w pamięci. Twinerd wykonywał rzeczywiste kliknięcia.

<!-- docs:section validation -->
## Weryfikacja wykonania

Demon Heyasy obsługiwał tylko lokalną kolejkę Subactora. Gdy zadanie
wyszło ze stanu `waiting_input`, otworzył panel raz. W każdej z trzech
serii wykonał **0, 1, 0, 0, 0** zadań. Zmiana opisu cyklu wywołała
podgląd bez kliknięcia. Zakaz pozostał zablokowany.

W dwóch seriach Subactor utworzył po 20 testowych zleceń
`dry_run` dla lokalnego API Planfile. Zakończyło się wyłącznie przygotowanie
planu. Siedem zleceń czekało na człowieka, sześć wymagało doprecyzowania,
sześć pozostało zablokowanych. Drugi odczyt niczego nie powtórzył.

Heyasa z poprawką 1256 odrzuciła trzy zachowane odpowiedzi procesu z hosta.
W dziesięciu parach odpowiedzi testowych różniących się wyłącznie stanem
zaakceptowała tylko podglądy `completed`. Nie zmienialiśmy kolejki hosta.

[Wyniki i rewizje](../benchmarks/subactor_chat.json) obejmują 1043 testy
CoTutorial, 216 Twinerd, 1153 Heyasy i 288 testów połączonych zmian Heyasy.
Zestawy częściowo się pokrywają.

<!-- docs:section risks -->
## Ograniczenia i następny krok

- O 13:46 UTC kontroler zgłaszał `observe_ready=true` i `execute_ready=false`.
  Zmiany pozostają lokalne. Przed ponowieniem sprawdź stan dziesięciu
  zamkniętych zleceń u odbiorcy i uzgodnij go z Planfile.
- W terminalu 8 z 26 poleceń wywołało odczyt
  zmienionego identyfikatora z testowej kolejki mimo decyzji `clarify`
  w CoTutorial. Przykładowo `PŁF-009001` zmienił się w `PLF-009001`.
  Sprawdź numer przed normalizacją.
- UriBus może oznaczyć nieudane wpisywanie jako `degraded`. Sprawdzaj tekst
  u odbiorcy. Poprawnych było 12/20 prób przy układzie US i 20/20 przy PL.
