---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "diagnostic-rollout",
  "kind": "analysis",
  "version": 1,
  "title": "Plan wdrożenia drogi od sygnału do naprawy",
  "status": "proposed",
  "owner": "cotutorial/cotutorial",
  "scope": "repository",
  "updated": "2026-12-17",
  "source_revision": "ae7fd10c1b98840a66918d46ea502987367b83a5",
  "priority": "P2",
  "evidence": [
    "repo://docs/ANALYSIS/DIAGNOSTIC_FLOW.md",
    "https://github.com/cotutorial/cotutorial/issues/248",
    "https://github.com/semcod/planfile/issues/610"
  ]
}
---

# Plan wdrożenia drogi od sygnału do naprawy

<!-- docs:section summary -->
## Cel i rezultat

Plan dotyczy stacji roboczej, stan odczytany 2026-12-17 około 20:20. **Procesu w Heyasa nie należy jeszcze
włączać**: żaden działający kod nie przekazuje mu rekordów z URTLog
([#248](https://github.com/cotutorial/cotutorial/issues/248)). Teraz warto wdrożyć tylko krok 1.
Niezależnie od reszty kończy on zapytania do wycofanego modelu: w ostatniej dobie było 29 błędów HTTP 410.

<!-- docs:section details -->
## Stan dzisiaj

|Składnik|Co działa|Wniosek|
|---|---|---|
|Planfile, polecenia i synchronizacja floty|główny katalog, 6036de4|#609 już działa|
|Planfile centralny, port 18769|obraz `qualified-595-ab1c76f`|bez #609 i stanu publikacji|
|Monag, polecenia|główny katalog|rekordy czekają na konfigurację|
|Diagit|główny katalog, 023558e|rekordy czekają na konfigurację|
|Heyasa|główny katalog, 79e8eff|#1502 działa, proces wyłączony|
|URTLog API|wydanie 9b9cb41|bez rekordów|
|URTLog, ponowienia|wydanie 8e8dfcd|nadal pyta wycofany model|
|Ops Observer|obraz `obs-2fa90776`|nie zna wspólnego rekordu|

Aktualizacja głównego katalogu od razu wdraża cztery pierwsze pozycje poza centralnym Planfile.
Heyasa sama uruchamia się wtedy ponownie.

## Kroki

|Krok|Zmiana|Sprawdzenie|Wycofanie|
|---|---|---|---|
|1. URTLog|wydanie b19d32d dla API, dwóch usług ponowień i zapisu kolejki; wspólny właściciel i środowisko incydentów|`/health`, brak nowych ponowień 410, rekord w nowym błędzie|`urtlog.release_activation rollback`; dla pozostałych usług usunięcie nowego pliku i `daemon-reload`|
|2. Planfile centralny|obraz 6036de4, prowadzony w [Planfile #610](https://github.com/semcod/planfile/issues/610)|adres `/tickets/{id}/sync/github` odpowiada|poprzedni obraz; zgodność danych sprawdzono w #610|
|3. Diagit i Monag|te same dwie zmienne; deklaracje `incident` w `drift.json`|rekord w URTLog dla znanego błędu|usunięcie zmiennych|
|4. Łącznik|wykonanie #248, bez włączania|test na prawdziwym URTLog i Planfile|cofnięcie PR|
|5. Heyasa|`HEYASA_INCIDENT_INTAKE=1`, jedno źródło i jedno repozytorium|jedno zgłoszenie na incydent przez dobę|usunięcie pliku ze zmienną i ponowne uruchomienie|

Krok 1 jest niezależny. Krok 5 wymaga kroków 1, 2 i 4. Każde wdrożenie potrzebuje osobnej zgody,
a przed nim kopii zmienianych plików konfiguracji.

**Propozycja ustawień:** `URTLOG_INCIDENT_OWNER=subactor`, `URTLOG_INCIDENT_ENVIRONMENT=workstation`.
Wartości muszą być takie same we wszystkich monitorach, bo wchodzą do skrótu incydentu. Na pilotaż:
źródło `oqllm-fact-attempt` i repozytorium `semcod/planfile`, bo stamtąd pochodzą obecne błędy 410.

<!-- docs:section validation -->
## Weryfikacja

Stan odczytano z systemd, Dockera, OpenAPI Planfile i bazy URTLog w trybie odczytu. Proces Heyasa uruchomiono
lokalnie z prawdziwym API Planfile i zablokowaną siecią: zgłoszenie powstało, a publikacja czekała na ponowienie.

<!-- docs:section risks -->
## Ryzyka i następny krok

- **Potwierdzenie z GitHub.** W kontenerze centralnego Planfile nie widać dostępu do GitHub. Przed krokiem 5
  trzeba ustalić, kto publikuje jego zgłoszenia. Bez tego etap pozostanie niepotwierdzony.
- **Równoległe prace.** Centralny Planfile wdraża inna sesja, więc ten plan nie zmienia jego kontenera.
- **Zmiana ustawień.** Zmiana właściciela lub środowiska tworzy nowe skróty i może dać drugie zgłoszenie.

Następny krok: zgoda na krok 1, równolegle wykonanie #248.
