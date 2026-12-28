# Etap 3 | Odczyt zapisanych danych

Uruchom z katalogu głównego kopii źródeł w Pythonie 3.11 lub nowszym. Przykłady czytają wyłącznie wskazane pliki fikcyjne. Używają osobnego modułu, aby do porównania nie był potrzebny runner, kernel ani dostęp do usług.

## Testy i przykład zgodnego wyniku

```sh
PYTHONPATH=src python3 -B -m unittest discover -s tests -p test_registry_evidence.py -v
d=tests/fixtures/evidence
PYTHONPATH=src python3 -B -m cotutorial.evidence compare "$d/expected.json" "$d/events.jsonl" --receipt "$d/receipt.json"
```

Oczekiwany raport ma `verdict=MATCH`, trzy zdarzenia, `resultComparison=MATCH` i `signature=NOT_CHECKED`. Gdy dostępna jest zgodna lokalna biblioteka URI Bus, można dodać `--reader uribus`, aby użyć `uribus.records.read_jsonl(strict=True)`. Domyślny odczyt JSONL korzysta z biblioteki standardowej i sprawdza jedynie pola wykorzystywane do porównania.

## Przykład starej obserwacji

```sh
PYTHONPATH=src python3 -B -m cotutorial.evidence freshness tests/fixtures/evidence/republished.json --at 2026-01-01T11:00:30Z
```

Oczekiwany kod wyjścia to **1**. Skan o 10:00 UTC miał TTL 60 s. Ponowna publikacja o 11:00 na 300 s jest nadal ważna (`VALID`), a obserwacja ma 3630 s (`STALE`). Po pominięciu `--at` obowiązuje czas bieżący. Wszystkie czasy wymagają strefy.

- `build_repo_registry` zapisuje w każdym wpisie czas rozpoczęcia skanu lokalnego `observedAt` i jego pierwotny `observationTtlSeconds`. Sam skan nie potwierdza stanu usługi ani wieku treści pliku.
- `refresh_repo_registry` zachowuje te pola i `generatedAt`. Domyślne `load_repo_registry` wciąż odnawia publikację w pamięci. Do kontroli zapisanej publikacji używaj `load_repo_registry(path, refresh=False)` i `registry_freshness(snapshot, now=...)`.
- `publishedAt` wynika z `expiresAt - ttlSeconds`. Ocena publikacji dotyczy tylko przedziału czasu. Nie uwierzytelnia katalogu. Obie ważności kończą się dokładnie na granicy TTL. Brak danych, błędna data lub przyszła obserwacja daje `UNKNOWN`. Stare migawki potrzebują nowego skanu do potwierdzenia świeżości.
- Wystarczy jeden stary wpis, aby całość oznaczyć `STALE`. Wszystkie wpisy muszą być świeże, aby uzyskać `FRESH`. Pusta lista lub pozostałe przypadki dają `UNKNOWN`.

## Co obejmuje porównanie

Wzorzec w `expected.json` jest oddzielny od danych zaobserwowanych. Zawiera `runId`, `tutorialId`, 64 znaki szesnastkowe `planSha256`, `overallStatus` i niepustą listę kroków o unikalnych `id`. Każdy krok ma `outcome` i opcjonalnie oczekiwany `result`.

1. Porównanie wybiera `run_id` z rekordów `uritime.uribus.record/v1` i `uritime.urtlog.record/v2`. Łączy kroki przez `metadata.step_id`. Kolejność w raporcie odpowiada wzorcowi. Indeks zaczyna się od zera.
2. Dla każdego kroku wymagany jest jeden wynik `log.metadata.step_status`. Przy oczekiwaniu końcowego wyniku pomijane są przejściowe `pending` i `planned`. Sam zamiar nie potwierdza wyniku. Jeśli wzorzec podaje `result`, wymagany jest jeden wynik `sensor.metadata.result` o wartości różnej od `null`. Porównanie obejmuje całą wartość JSON. Kolejność kluczy obiektu jest dowolna, a kolejność elementów tablicy ma znaczenie.
3. Potwierdzenie `cotutorial.run-receipt/v1` dostarcza wyniku całego przebiegu. Sprawdzane są skrót treści, identyfikatory, plan, wyniki i komplet kroków. Pominięcie `--receipt` przy zgodnych zdarzeniach daje `UNKNOWN`. Pole `receiptDigest` opisuje tylko spójność skrótu. Podpis, pochodzenie i uprawnienia pozostają poza zakresem. Porównanie nie odczytuje sesji.
4. Priorytet wyniku to `ERROR`, `DUPLICATE`, `MISMATCH`, `UNKNOWN`, `WARNING`, następnie `MATCH`. Pole `flags` zachowuje wszystkie klasy problemów. Powtórzone identyfikatory zdarzeń albo wiele wyników jednego kroku wymagają oceny. Nie wybieramy ostatniego wpisu. Diagnostyka używa pól status, level, severity, log_type oraz metadata.level i metadata.severity. Raport pomija surowe wartości wyników, opisy, ścieżki i identyfikatory. Źródłowe pliki pozostają bez zmian.

Kod 0 oznacza zgodność ze wzorcem (można też oczekiwać niepowodzenia) albo jednocześnie świeżą obserwację i ważną publikację. Kod 1 wymaga sprawdzenia raportu. Kod 2 oznacza błąd argumentu, pliku, formatu lub niedostępny czytnik. Porównanie nie wykonuje operacji i nie wydaje zgody na ich wykonanie.

## Zgodność danych a status przebiegu

Pole `verdict` odpowiada na pytanie o zgodność danych. Pole `observedOverall` zachowuje status zapisany w potwierdzeniu. Przy oczekiwanym i zaobserwowanym `pending` wynik pozostaje nieukończony. Dla `failed` pozostaje błędem. W obu przypadkach porównanie może dać `MATCH` i kod 0. Komparator wyłącznie raportuje, dlatego `acceptanceGranted` jest zawsze `false`. Pole opisuje wyłącznie brak akceptacji udzielonej przez ten moduł. Nie rozstrzyga decyzji innych systemów. Kod 0 nie potwierdza ukończenia.

## Równość wartości wyniku

Stosujemy [JSON Schema Core 2020-12, §4.2.2](https://json-schema.org/draft/2020-12/json-schema-core#section-4.2.2). Liczby porównujemy według wartości matematycznej, bez tolerancji i bez konwersji tekstu. Zapis `1`, `1.0` i `1e0` oznacza tę samą liczbę. Każdy z tych zapisów spełnia `{"type":"integer","const":1}`. Wartość logiczna `true` ma odrębny typ i nie spełnia tego warunku. Reguła obowiązuje też dla liczb wewnątrz obiektów i tablic. Zmiana dotyczy wyłącznie porównania danych `result`. Obliczanie skrótu potwierdzenia pozostaje bez zmian.

Porównanie operuje na wartościach po dekodowaniu przez interpreter. Nie odzyska precyzji utraconej wcześniej w liczbach zmiennoprzecinkowych lub podczas wymiany dużych liczb całkowitych z JavaScript. Próba obejmuje cztery wskazane zapisy, bez gwarancji obsługi dowolnej precyzji.
