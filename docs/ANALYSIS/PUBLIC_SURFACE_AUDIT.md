---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "public-surface-audit",
  "kind": "analysis",
  "version": 1,
  "title": "Audyt publicznych powierzchni cotutorial: www, docs, api, get, user",
  "status": "proposed",
  "owner": "cotutorial/cotutorial",
  "scope": "repository",
  "updated": "2026-12-16",
  "source_revision": "c7248e92c2e5576f09891d868cb6782de1bfeb91",
  "priority": "P2",
  "evidence": [
    "https://api.cotutorial.com/openapi.json",
    "https://get.cotutorial.com/releases/manifest.json",
    "https://docs.cotutorial.com/docs/api/reference.md",
    "https://github.com/cotutorial/cotutorial/pull/164"
  ]
}
---

# Audyt publicznych powierzchni cotutorial: www, docs, api, get, user

<!-- docs:section summary -->
## Cel i rezultat

Sprawdzono 2026-12-16, czy zewnętrzny operator może sam zainstalować cotutorial, znaleźć
dokumentację i API oraz uruchomić tutorial wdrożeniowy z jednego polecenia shell.
Wszystkie hosty działają, ale **opublikowane CLI (0.9.2) jest starsze niż to, czego wymagają
aktualne tutoriale (0.11.0: `--var`, `--command-timeout`)**, brakuje `llms.txt`, a indeks API
rozjeżdża się z OpenAPI. Błąd oceny sond shell naprawia PR #164 (ticket-155).

<!-- docs:section details -->
## Ustalenia

| Host | Stan | Uwagi |
| --- | --- | --- |
| cotutorial.com, www | 200 | Strona deklaruje v0.9.0; link do OpenAPI i A2A działa |
| docs.cotutorial.com | 200 | 11 stron Markdown (`text/markdown`), brak `llms.txt` |
| api.cotutorial.com | 200 | Indeks 37 tras, OpenAPI 0.9.0 z 37 ścieżkami |
| get.cotutorial.com | 200 | `install.sh`, `releases/manifest.json` 0.9.2, SHA256SUMS |
| user.cotutorial.com | 200 | Portal PersonAuth |

1. **Wersje.** Strona i API: 0.9.0; instalator: 0.9.2; repozytorium i lokalne CLI: 0.11.0.
   Wheel 0.9.2 nie ma `run --var` ani `--command-timeout`, więc tutorial ze zmiennymi szablonu
   z `get.cotutorial.com` nie podstawi zmiennych.
2. **Indeks API ≠ OpenAPI.** Tylko w indeksie: `GET /health/native-worker`, `GET /openapi.json`.
   Tylko w OpenAPI: `GET /v1/twinerd/connect`, `GET /v1/user/tutorials/{id}`.
3. **Brak `llms.txt`** na cotutorial.com, docs. i api. (404). Personauth, Lockerless
   i TellMesh już go publikują; agent LLM nie ma jednego punktu wejścia.
4. **Sondy shell.** Polecenie jest dzielone `shlex`, bez interpretera: `a | b` nie działa
   jak potok. Do PR #164 sonda bez `expect.exit` przechodziła przy dowolnym kodzie wyjścia,
   więc nieudana weryfikacja pokazywała `[passed]`. Od #164 domyślnie wymagane jest `exit 0`.
5. **Szablony.** API publikuje 9 szablonów; żaden nie opisuje panelu na subdomenie
   chronionego PersonAuth + udostępnieniem TellMesh. Taki wzorzec (vhost Plesk, klient
   PersonAuth, `personauth_bearer_client_ids` w TellMesh, share `access_level=admin`)
   jest dobrym kandydatem na szablon rejestru.

## Propozycje

- Wydać 0.11.x na `get.cotutorial.com` i zsynchronizować numer wersji na stronie i w API.
- Generować indeks `GET /` z tego samego źródła co OpenAPI.
- Dodać `llms.txt` (www, docs, api) wskazujący OpenAPI, A2A, instalator i runbooki.
- W `docs/OPERATIONS.md` opisać: brak powłoki w sondach, domyślne `exit 0`, `--cmd STEP=CMD`.

<!-- docs:section validation -->
## Walidacja

```bash
for h in cotutorial.com docs.cotutorial.com api.cotutorial.com get.cotutorial.com user.cotutorial.com; do curl -s -o /dev/null -w "$h %{http_code}\n" https://$h/; done
curl -s https://get.cotutorial.com/releases/manifest.json | python3 -c 'import json,sys; print(json.load(sys.stdin)["version"])'
curl -s -o /dev/null -w '%{http_code}\n' https://cotutorial.com/llms.txt
```

<!-- docs:section risks -->
## Ryzyka

Operator, który zainstaluje CLI z `get.cotutorial.com`, dostanie wersję bez `--var`;
tutoriale wymagające zmiennych zawiodą przed pierwszym krokiem. Do wydania 0.11.x
polecenia z `--var` wymagają instalacji ze źródeł.
