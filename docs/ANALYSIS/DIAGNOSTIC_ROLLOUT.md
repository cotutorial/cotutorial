---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "diagnostic-rollout",
  "kind": "analysis",
  "version": 2,
  "title": "Plan wdrożenia drogi od sygnału do naprawy",
  "status": "proposed",
  "owner": "cotutorial/cotutorial",
  "scope": "repository",
  "updated": "2026-12-17",
  "source_revision": "e23c3476795239591a680a1776ff124b53ee341b",
  "priority": "P2",
  "evidence": [
    "repo://docs/ANALYSIS/DIAGNOSTIC_FLOW.md",
    "https://github.com/cotutorial/cotutorial/issues/248",
    "https://github.com/semcod/planfile/issues/610",
    "https://github.com/heyasa/heyasa/pull/1504",
    "https://github.com/wellmanifest/scope/blob/02464909e6992714428cc0f2c40374d78a81bf8a/docs/SPEC.md"
  ]
}
---

# Plan wdrożenia drogi od sygnału do naprawy

<!-- docs:section summary -->
## Cel i rezultat

Plan dotyczy stacji roboczej, stan odczytany 2026-12-17 około 22:00. **Procesu w Heyasa nie należy jeszcze
włączać**: centralny Planfile nie podaje stanu publikacji zgłoszeń. Krok 1 jest wdrożony i od tego czasu nie
było nowych błędów HTTP 410 od wycofanego modelu. Wspólny właściciel i środowisko są ustawione, a łącznik czeka
na przyjęcie w [Heyasa #1504](https://github.com/heyasa/heyasa/pull/1504).

<!-- docs:section details -->
## Stan dzisiaj

|Składnik|Co działa|Wniosek|
|---|---|---|
|Planfile, polecenia i synchronizacja floty|główny katalog, 6036de4|#609 już działa|
|Planfile centralny, port 18769|obraz `qualified-595-ab1c76f`|bez stanu publikacji|
|Monag, polecenia|główny katalog|rekordy czekają na deklaracje `incident`|
|Diagit|główny katalog, 023558e|zmienne zadziałają po ponownym uruchomieniu Heyasa|
|Heyasa|główny katalog, 79e8eff|#1502 działa, proces wyłączony|
|URTLog, API i ponowienia|wydanie b19d32d|nowy błąd 410 da wspólny rekord|
|Ops Observer|obraz `obs-2fa90776`|nie zna wspólnego rekordu|

Aktualizacja głównego katalogu od razu wdraża polecenia Planfile, Monag, Diagit i Heyasa.
Heyasa sama uruchamia się wtedy ponownie.

## Kroki

|Krok|Zmiana|Sprawdzenie|Wycofanie|
|---|---|---|---|
|1. URTLog (wdrożony)|wydanie b19d32d dla API i dwóch usług ponowień|`/health`, brak nowych ponowień 410, rekord w nowym błędzie|`urtlog.release_activation rollback`; dla pozostałych usług usunięcie nowego pliku i `daemon-reload`|
|2. Planfile centralny|obraz 6036de4, prowadzony w [Planfile #610](https://github.com/semcod/planfile/issues/610)|adres `/tickets/{id}/sync/github` odpowiada|poprzedni obraz; zgodność danych sprawdzono w #610|
|3. Diagit i Monag|zmienne w `environment.d` (ustawione); deklaracje `incident` w `drift.json`|rekord w URTLog dla znanego błędu|usunięcie zmiennych|
|4. Łącznik|Heyasa #1504, bez włączania|test na prawdziwym URTLog i Planfile|cofnięcie PR|
|5. Heyasa|`HEYASA_INCIDENT_INTAKE=1`, jedno źródło, repozytorium i zakres; harmonogram|jedno zgłoszenie na incydent przez dobę|usunięcie pliku ze zmienną i ponowne uruchomienie|

Krok 5 wymaga kroków 1, 2 i 4. Każde wdrożenie potrzebuje osobnej zgody, a przed nim kopii zmienianych
plików konfiguracji.

**Ustawienia.** `~/.config/environment.d/60-incident-scope.conf` podaje `URTLOG_INCIDENT_OWNER=subactor`
i `URTLOG_INCIDENT_ENVIRONMENT=workstation` wszystkim usługom użytkownika.

**Adres incydentu.** Według `wellmanifest/scope` rekord ma adres `scope://subactor/<org>/<projekt>/workstation`.
Łącznik przyjmuje tylko adresy wymienione w `HEYASA_INCIDENT_SCOPES`. Repozytorium z kropką lub podkreśleniem
w nazwie nie ma takiego adresu i zostanie pominięte. Wynik podaje też pola `url`, `urn` i `uri` według projektu
`wellmanifest/urlni`, który nie jest jeszcze przyjęty.

**Pilotaż:** źródło `oqllm-fact-attempt`, zakres `scope://subactor/semcod/planfile/workstation`.

<!-- docs:section validation -->
## Weryfikacja

Stan odczytano z systemd, Dockera, OpenAPI Planfile i bazy URTLog w trybie odczytu. Proces Heyasa uruchomiono
lokalnie z prawdziwym API Planfile i zablokowaną siecią: zgłoszenie powstało, a publikacja czekała na ponowienie.
Łącznik sprawdzono z prawdziwym URTLog i Planfile: powtórka, utrata stanu Heyasa i naprawa nie dały drugiego zgłoszenia.

<!-- docs:section risks -->
## Ryzyka i następny krok

- **Potwierdzenie z GitHub.** W kontenerze centralnego Planfile nie widać dostępu do GitHub. Przed krokiem 5
  trzeba ustalić, kto publikuje jego zgłoszenia. Bez tego etap pozostanie niepotwierdzony.
- **Równoległe prace.** Centralny Planfile wdraża inna sesja, więc ten plan nie zmienia jego kontenera.
- **Zmiana ustawień.** Zmiana właściciela lub środowiska tworzy nowe skróty i może dać drugie zgłoszenie.

- **Powrót incydentu.** Heyasa pamięta dostarczony skrót. Jeśli ten sam incydent wróci po zamknięciu zgłoszenia,
  łącznik nie zgłosi go ponownie.

Następny krok: przyjęcie Heyasa #1504 i zakończenie Planfile #610.
