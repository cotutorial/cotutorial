---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "diagnostic-rollout",
  "kind": "analysis",
  "version": 4,
  "title": "Plan wdrożenia drogi od sygnału do naprawy",
  "status": "proposed",
  "owner": "cotutorial/cotutorial",
  "scope": "repository",
  "updated": "2026-12-18",
  "source_revision": "3a6304f2d95db101a139150768ce606c664cb798",
  "priority": "P2",
  "evidence": [
    "repo://docs/ANALYSIS/DIAGNOSTIC_FLOW.md",
    "https://github.com/cotutorial/cotutorial/issues/248",
    "https://github.com/semcod/planfile/issues/610",
    "https://github.com/heyasa/heyasa/pull/1504",
    "https://github.com/heyasa/heyasa/pull/1505",
    "https://github.com/semcod/monag/pull/215",
    "https://github.com/semcod/monag/pull/216",
    "https://github.com/cotutorial/cotutorial/issues/253",
    "https://github.com/semcod/monag/issues/217",
    "https://github.com/semcod/diagit/issues/133",
    "https://github.com/wellmanifest/scope/blob/02464909e6992714428cc0f2c40374d78a81bf8a/docs/SPEC.md"
  ]
}
---

# Plan wdrożenia drogi od sygnału do naprawy

<!-- docs:section summary -->
## Cel i rezultat

Stan stacji roboczej z 2026-12-18, 09:30 UTC. **Procesu w Heyasa nie należy jeszcze włączać**: centralny
Planfile nie podaje stanu publikacji zgłoszeń. Kroki 1, 3, 3a i 4 są gotowe. Łącznik Heyasa przyjąłby wszystkie
pierwsze rekordy z Diagit. Monag zapisuje co 10 minut.

<!-- docs:section details -->
## Stan dzisiaj

|Składnik|Co działa|Wniosek|
|---|---|---|
|Planfile, polecenia i synchronizacja floty|główny katalog, 6036de4|#609 już działa|
|Planfile centralny, port 18769|obraz `qualified-595-ab1c76f`|bez stanu publikacji, [#610](https://github.com/semcod/planfile/issues/610) otwarte|
|Diagit|zmienne ustawione, przegląd raz na dobę około 00:17|12 rekordów 2026-12-17, wszystkie poprawne|
|Monag, deklaracje|6 faktów z deklaracją `incident`|wszystkie zgodne, brak incydentu|
|Monag, zapis do URTLog|[#215](https://github.com/semcod/monag/pull/215) i timer [#216](https://github.com/semcod/monag/pull/216) scalone|timer włączony, co 10 minut; działa z katalogu roboczego, [#217](https://github.com/semcod/monag/issues/217)|
|Heyasa|główny katalog, e9df3df|łącznik #1504 i powrót incydentu #1505 działają, proces wyłączony|
|URTLog, API i ponowienia|wydanie b19d32d|od wdrożenia brak nowych błędów 410|
|Ops Observer|obraz `obs-2fa90776`|nie zna wspólnego rekordu|

## Kroki

|Krok|Zmiana|Sprawdzenie|Wycofanie|
|---|---|---|---|
|1. URTLog (wdrożony)|wydanie b19d32d dla API i dwóch usług ponowień|`/health`, brak nowych ponowień 410|`urtlog.release_activation rollback`|
|2. Planfile centralny|obraz 6036de4, prowadzony w #610|adres `/tickets/{id}/sync/github` odpowiada|poprzedni obraz|
|3. Diagit i Monag (wdrożony)|zmienne w `environment.d`; deklaracje `incident` w `~/.config/monag/drift.json`|rekordy Diagit w URTLog; sztuczna niezgodność Monag dała rekord przyjęty przez łącznik|usunięcie zmiennych; kopia `drift.json` w katalogu odzyskiwania Monag|
|3a. Monag cyklicznie (wdrożony)|plik `~/.config/monag/drift-urtlog.env` z venv głównego katalogu i `PYTHONPATH` wydania URTLog b19d32d; timer `monag-drift-urtlog`|jedno ręczne uruchomienie usługi i odczyt raportu|wyłączenie timera; zdarzenia zostają jako historia|
|4. Łącznik (gotowy)|Heyasa #1504 i #1505, bez włączania|testy na prawdziwym URTLog i Planfile|cofnięcie PR|
|5. Heyasa|`HEYASA_INCIDENT_INTAKE=1`, jedno źródło, repozytorium i zakres; harmonogram|jedno zgłoszenie na incydent przez dobę|usunięcie pliku ze zmienną i ponowne uruchomienie|

Krok 5 wymaga kroków 1, 2 i 4. Każde wdrożenie wymaga osobnej zgody i kopii zmienianej konfiguracji.

**Ustawienia.** `~/.config/environment.d/60-incident-scope.conf` podaje `URTLOG_INCIDENT_OWNER=subactor`
i `URTLOG_INCIDENT_ENVIRONMENT=workstation` wszystkim usługom użytkownika.

**Adres incydentu.** Według `wellmanifest/scope` rekord ma adres `scope://subactor/<org>/<projekt>/workstation`.
Łącznik przyjmuje tylko adresy wymienione w `HEYASA_INCIDENT_SCOPES`. Repozytorium z kropką lub podkreśleniem
w nazwie jest pomijane. Wynik podaje też pola `url`, `urn` i `uri` z projektu
`wellmanifest/urlni`.

**Pilotaż:** źródło `oqllm-fact-attempt`, zakres `scope://subactor/semcod/planfile/workstation`.

<!-- docs:section validation -->
## Weryfikacja

Stan odczytano z systemd, Dockera, Planfile i URTLog w trybie odczytu. Łącznik sprawdzono
z prawdziwym URTLog i Planfile: powtórka, utrata stanu Heyasa i naprawa nie dały drugiego zgłoszenia, a ten sam
incydent po zamknięciu zgłoszenia dał dokładnie jedno nowe. Parser łącznika przyjął wszystkie 12 rekordów,
które Diagit zapisał 2026-12-17 o 23:17 UTC, z poprawnym pochodzeniem i adresem. Zapis z Monag sprawdzono
z prawdziwym URTLog, a start jego usługi w systemd.

<!-- docs:section risks -->
## Ryzyka i następny krok

- **Potwierdzenie z GitHub.** W kontenerze centralnego Planfile nie widać dostępu do GitHub. Przed krokiem 5
  trzeba ustalić, kto publikuje jego zgłoszenia. Bez tego etap pozostanie niepotwierdzony.
- **Krótka ważność rekordów Diagit.** Diagit działa raz na dobę, a jego rekord jest ważny godzinę. Heyasa
  zobaczy go tylko wtedy, gdy uruchomi się w tej godzinie. Przed dodaniem Diagit jako źródła trzeba
  rozwiązać [#133](https://github.com/semcod/diagit/issues/133).
- **Liczba zgłoszeń z Diagit.** Jeden przegląd dał 12 rekordów o 11 incydentach, w tym 6 o pozostawionych zmianach w schowku.
  Bez zawężenia zakresu dałby od razu kilka zgłoszeń.
- **Równoległe prace.** Centralny Planfile wdraża inna sesja.
- **Zmiana ustawień.** Nowy właściciel lub środowisko zmienia skróty i może dać drugie zgłoszenie.

Następny krok: Planfile #610, potem osobna decyzja właściciela o kroku 5.
