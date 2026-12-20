---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "subactor-chat",
  "kind": "analysis",
  "version": 6,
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

**Heyasa pobiera gotowe zadania. W czacie WWW żaden z 12 testów nie
uruchomił cyklu Subactora.** Na pulpicie Twinerd dwie wiadomości otworzyły
panel w Chrome. Wyniki powtórzyły się w odwrotnej kolejności.

**Heyasa błędnie zamknęła w Planfile sześć różnych zleceń na hoście.**
W pierwszych sześciu przebiegach po restarcie, od 13:07 do 13:31 UTC,
każde zbadane zlecenie weryfikacji miało `dry_run=true`. CoTutorial zapisał
`awaiting_human`, a Heyasa potwierdziła sukces. Powiązaliśmy potwierdzenia
z rejestrem Heyasy i zapisanymi przebiegami CoTutorial po treści wejścia,
czasie i skrócie planu. Nie ustaliliśmy, czy zlecenia pochodziły z czatu.

<!-- docs:section details -->
## Rozpoznawanie poleceń

Porównaliśmy czat na testowym serwerze PHP z osobnymi zapytaniami MCP.
Nie klikaliśmy „Wykonaj”.

| Wiadomości | Czat WWW | Lokalny CoTutorial |
| --- | --- | --- |
| Pokaż stan PL i EN | Otworzył panel | Zaplanował odczyt stanu |
| Cykl z jednym numerem PL | Poprosił o zgodę, wysokie ryzyko | Zaplanował cykl |
| Ten sam cykl EN | Zaproponował panel | Zaplanował cykl |
| Dwa zakazy | Zaproponował panel | Zablokował oba |
| Pytanie o stan | Zaproponował panel | Zaplanował odczyt |
| Pięć niejasnych poleceń | Cztery działania wysokiego ryzyka i jedna propozycja panelu | Poprosił o szczegóły |

W dwóch seriach po 35 prób podłączony `cotutorial_ask` nie wskazał
żadnego adresu `subactor://`. Lokalny router z zadania 223 wskazał
9 przekazań do Heyasy. Żadna odpowiedź MCP nie zezwalała na wykonanie.
Generowanie instrukcji zachowało decyzje routera po dodaniu zmiany 227.

W terminalu Heyasy polecenie „Wykonaj jeden cykl Subactor dla PLF-900001” wywołało
dwa kliknięcia. Po dodaniu drugiego zadania harmonogram uruchomił kolejne
dwa bez nowej wiadomości. Wynik powtórzył się po angielsku. Pięć poleceń
kontrolnych nie wywołało żądań ani kliknięć. Test uruchomił harmonogram
i kontroler testowy z kolejką w pamięci. Twinerd wykonywał rzeczywiste
kliknięcia.

<!-- docs:section validation -->
## Weryfikacja wykonania

Demon Heyasy w odizolowanym teście obsługiwał tylko kolejkę Subactora.
Gdy zadanie wyszło ze stanu `waiting_input`, otworzył panel raz.
W każdej z trzech serii wykonał kolejno **0, 1, 0, 0, 0** zadań. Zmiana opisu oczekującego cyklu wywołała jeden dodatkowy podgląd
bez kolejnego kliknięcia. Zakaz pozostał zablokowany.

W dwóch seriach Subactor utworzył po 20 testowych zleceń
`dry_run` dla lokalnego API Planfile. Zakończyło się wyłącznie przygotowanie
planu. Siedem zleceń czekało na człowieka, sześć wymagało doprecyzowania,
sześć pozostało zablokowanych. Drugi odczyt niczego nie powtórzył.

Heyasa z poprawką 1256 odrzuciła trzy zachowane odpowiedzi procesu z hosta.
W sześciu parach odpowiedzi testowych różniących się wyłącznie stanem
zaakceptowała tylko podglądy `completed`. Kolejkę hosta wyłącznie odczytaliśmy.

[Wyniki i rewizje](../benchmarks/subactor_chat.json) obejmują 1043 testy
CoTutorial, 216 Twinerd, 1153 Heyasy i 288 testów połączonych zmian Heyasy.
Zestawy częściowo się pokrywają.

<!-- docs:section risks -->
## Ograniczenia i następny krok

- O 13:20 UTC kontroler zgłaszał `observe_ready=true` i `execute_ready=false`.
  Zmiany pozostają lokalne. Przed ponowieniem sprawdź stan sześciu
  zamkniętych zleceń u odbiorcy i uzgodnij go z Planfile.
- W terminalu 8 z 26 poleceń wywołało odczyt
  zmienionego identyfikatora z testowej kolejki mimo decyzji `clarify`
  w CoTutorial. Przykładowo `PŁF-009001` zmienił się w `PLF-009001`.
  Sprawdź numer przed normalizacją.
- UriBus może oznaczyć nieudane wpisywanie jako `degraded`. Sprawdzaj tekst
  u odbiorcy. Poprawnych było 12/20 prób przy układzie US i 20/20 przy PL.
