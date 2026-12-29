# CoTutorial 0.13.0 • katalog kontraktów

Źródło `contracts/api-registry.json` • `wellmanifest.api-registry/v1` • manifest 1.0.0.
Kontrakt Python 0.9.0 • 27 operacji. Manifest obejmuje 11 wpisów, w tym 8 ze wspólnym URI.

- To dokumentacja statycznego manifestu. Wspólny URI wskazuje powiązanie z kodem, bez automatycznego aliasowania.
- UNKNOWN oznacza brak deklaracji. Pusta lista parametrów oznacza jawny brak argumentów.
- Importer zachowuje deklaracje lokalne. Nie pobiera odwołań do innych schematów.
- Flaga readOnly nie nadaje uprawnień. Przykład to dane do walidacji offline.
- observedAt i observationTtlSeconds dotyczą lokalnego skanu repozytorium. Bez nich świeżość pozostaje UNKNOWN.
- generatedAt opisuje utworzenie migawki. Ponowna publikacja zmienia expiresAt bez nowej obserwacji źródła.
- Porównanie zapisanych wyników URI Bus i URTLog oraz ocenę świeżości opisuje docs/registry-evidence.md.

## Przykład danych

```json
{"id": "tutorials.ask", "input": {"query": "Opis fikcyjnego dokumentu"}}
```

## Wpisy manifestu

| ID | ID Python wg URI | Profil | readOnly | Wejście | Wyjście |
|---|---|---|---|---|---|
| `tutorials.ask` | tutorials.ask | mcp | True | `query` string / body (wymagany) | UNKNOWN |
| `heyasa.preflight` | heyasa.preflight | mcp | True | `scope` string / body ∈ package, deployment (domyślnie "deployment") | UNKNOWN |
| `heyasa.status` | heyasa.status | uri | True | bez argumentów | UNKNOWN |
| `dns.plan` | — | cli | True | `query` string / arg (wymagany) | UNKNOWN |
| `dns.inspect` | — | uri | True | `domain` string / body (wymagany)<br>`panel` string / body (wymagany) | UNKNOWN |
| `dns.cutover` | — | uri | False | `domain` string / body (wymagany)<br>`panel` string / body (wymagany)<br>`scope` string / body (wymagany) ∈ dns, dns-www-tls<br>`address` string / body (wymagany) | UNKNOWN |
| `health.query` | health | uri | True | bez argumentów | UNKNOWN |
| `templates.list` | templates.list | mcp | True | bez argumentów | UNKNOWN |
| `plans.get` | plans.get | mcp | True | `id` string / path (wymagany)<br>`format` string / query ∈ json, markdown, shell, uribus_jsonl (domyślnie "json") | UNKNOWN |
| `twinerd.status` | twinerd.status | mcp | True | bez argumentów | UNKNOWN |
| `surfaces.discover` | surfaces.discover | mcp | True | `env` string / query ∈ all, local, twinerd, kasm, willmux, docker, ssh (domyślnie "all")<br>`target` string / query (domyślnie "default") | UNKNOWN |

Pełne schematy, wartości domyślne i zbiory dopuszczalnych wartości zawiera HELP.json.
