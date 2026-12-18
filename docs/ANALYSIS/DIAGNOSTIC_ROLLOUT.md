---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "diagnostic-rollout",
  "kind": "analysis",
  "version": 3,
  "title": "Plan wdrożenia drogi od sygnału do naprawy",
  "status": "proposed",
  "owner": "cotutorial/cotutorial",
  "scope": "repository",
  "updated": "2026-12-18",
  "source_revision": "041f9dcee353ffb19739c3582303dabdda9c8288",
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
    "https://github.com/wellmanifest/scope/blob/02464909e6992714428cc0f2c40374d78a81bf8a/docs/SPEC.md"
  ]
}
---

# Plan wdrożenia drogi od sygnału do naprawy

<!-- docs:section summary -->
## Cel i rezultat

Plan dotyczy stacji roboczej, stan odczytany 2026-12-18 około 01:40 UTC. **Procesu w Heyasa nie należy jeszcze
włączać**: centralny Planfile nadal nie podaje stanu publikacji zgłoszeń. Kroki 1, 3 i 4 są gotowe. Diagit
zapisał już pierwsze prawdziwe rekordy incydentów i łącznik Heyasa przyjąłby wszystkie. Monag potrafi zapisywać
swoje rekordy, ale na stacji działa jeszcze wydanie bez tej funkcji, a jego timer nie jest włączony.

<!-- docs:section details -->
## Stan dzisiaj

|Składnik|Co działa|Wniosek|
|---|---|---|
|Planfile, polecenia i synchronizacja floty|główny katalog, 6036de4|#609 już działa|
|Planfile centralny, port 18769|obraz `qualified-595-ab1c76f`|bez stanu publikacji, [#610](https://github.com/semcod/planfile/issues/610) otwarte|
|Diagit|zmienne ustawione, przegląd raz na dobę około 00:17|12 rekordów 2026-12-17, wszystkie poprawne|
|Monag, deklaracje|6 faktów z deklaracją `incident`|wszystkie zgodne, brak incydentu|
|Monag, zapis do URTLog|[#215](https://github.com/semcod/monag/pull/215) i timer [#216](https://github.com/semcod/monag/pull/216) scalone|polecenie `monag` to wydanie 0044025 bez `--record`; timer niewłączony|
|Heyasa|główny katalog, e9df3df|łącznik #1504 i powrót incydentu #1505 działają, proces wyłączony|
|URTLog, API i ponowienia|wydanie b19d32d|od wdrożenia brak nowych błędów 410|
|Ops Observer|obraz `obs-2fa90776`|nie zna wspólnego rekordu|

## Kroki

|Krok|Zmiana|Sprawdzenie|Wycofanie|
|---|---|---|---|
|1. URTLog (wdrożony)|wydanie b19d32d dla API i dwóch usług ponowień|`/health`, brak nowych ponowień 410|`urtlog.release_activation rollback`|
|2. Planfile centralny|obraz 6036de4, prowadzony w #610|adres `/tickets/{id}/sync/github` odpowiada|poprzedni obraz|
|3. Diagit i Monag (wdrożony)|zmienne w `environment.d`; deklaracje `incident` w `~/.config/monag/drift.json`|rekordy Diagit w URTLog; sztuczna niezgodność Monag dała rekord przyjęty przez łącznik|usunięcie zmiennych; kopia `drift.json` w katalogu odzyskiwania Monag|
|3a. Monag cyklicznie|wydanie Monag z `--record`, plik `~/.config/monag/drift-urtlog.env`, timer `monag-drift-urtlog`|jedno ręczne uruchomienie usługi i odczyt raportu|wyłączenie timera; zdarzenia zostają jako historia|
|4. Łącznik (gotowy)|Heyasa #1504 i #1505, bez włączania|testy na prawdziwym URTLog i Planfile|cofnięcie PR|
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

Stan odczytano z systemd, Dockera, OpenAPI Planfile i bazy URTLog w trybie odczytu. Łącznik sprawdzono
z prawdziwym URTLog i Planfile: powtórka, utrata stanu Heyasa i naprawa nie dały drugiego zgłoszenia, a ten sam
incydent po zamknięciu zgłoszenia dał dokładnie jedno nowe. Parser łącznika przyjął wszystkie 12 rekordów,
które Diagit zapisał 2026-12-17 o 23:17 UTC, z poprawnym pochodzeniem i adresem. Zapis z Monag sprawdzono
z prawdziwym URTLog, a warunki startu jego usługi w prawdziwym systemd.

<!-- docs:section risks -->
## Ryzyka i następny krok

- **Potwierdzenie z GitHub.** W kontenerze centralnego Planfile nie widać dostępu do GitHub. Przed krokiem 5
  trzeba ustalić, kto publikuje jego zgłoszenia. Bez tego etap pozostanie niepotwierdzony.
- **Krótka ważność rekordów Diagit.** Diagit działa raz na dobę, a jego rekord jest ważny godzinę. Heyasa
  zobaczy go tylko wtedy, gdy uruchomi się w tej godzinie. Przed włączeniem Diagit jako źródła trzeba uruchamiać
  Heyasa co najmniej co godzinę albo wydłużyć ważność rekordu do okresu przeglądu.
- **Liczba zgłoszeń z Diagit.** Jeden przegląd dał 12 rekordów o 11 incydentach, w tym 6 o pozostawionych zmianach w schowku.
  Włączenie Diagit bez zawężenia zakresu dałoby od razu kilka zgłoszeń, dlatego pilotaż zaczyna od jednego źródła.
- **Równoległe prace.** Centralny Planfile wdraża inna sesja, więc ten plan nie zmienia jego kontenera.
- **Zmiana ustawień.** Zmiana właściciela lub środowiska tworzy nowe skróty i może dać drugie zgłoszenie.

Następny krok: zakończenie Planfile #610 i decyzja właściciela o kroku 3a.
