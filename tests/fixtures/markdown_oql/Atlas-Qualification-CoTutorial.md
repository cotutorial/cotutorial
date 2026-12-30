# Scope Ecosystem Atlas — CoTutorial: kwalifikacja pięciu priorytetów
**Status:** plan przeglądu, tryb odczytu. Baza ostatnio wydana: r6.77-082257Z. Nie jest to dowód wdrożenia ani zgoda na wykonanie, publikację, scalenie, zmianę kolejki czy akceptację. Produkcja pozostaje HOLD.

## Cel
Wykorzystać CoTutorial do powtarzalnej kwalifikacji złożonego procesu. Scenariusz sprawdza dostępność i jakość dowodów, a brak rzeczywistej sondy pozostaje jawnie niezweryfikowany. Nie generuje sam zmian kodu ani zleceń.

## Pięć etapów i warunki

| Etap | Repozytorium | Dowód potrzebny do przeglądu | Stan początkowy |
|---|---|---|---|
| Q1 | semcod/planfile, wellmanifest/wellman, cotutorial/cotutorial, wellmanifest/autonomy | Dokładne rewizje, skróty zbudowanych artefaktów, zgodność kontraktu, wynik niezależnych testów wspólnego zestawu; źródło i instalacja osobno. | HOLD |
| Q2 | subactor/twin-bench, wellmanifest/uribench | Natywny raport zgodności, wspólna migawka i niezależnie ocenione przypadki historyczne, top-1/top-3, nierozpoznane, opóźnienie i koszt. | Native binding FAIL; real benchmark NOT_RUN |
| Q3 | subactor/twin-graph | Zgodność modelu danych z istniejącymi standardami i niezależnie ocenione przykłady grafów dowodowych; niepewność, konflikty i brakujące dane jawne. | Prototyp 12/12; native NOT_RUN |
| Q4 | subactor/twin-owner | Sześć mierników skuteczności: trafność priorytetów, przeoczone blokery, niepotrzebne rekomendacje, czas właściciela, odebrane wyniki, pokrycie dowodów. | UNKNOWN |
| Q5 | uritime/urireactor | Istniejące, niezależnie zebrane dowody pełnego kwalifikowanego przebiegu, zgodność źródła z runtime, powiązanie z kryterium oraz ocena niezależnego recenzenta. | HOLD |

Q1–Q4 można oceniać niezależnie na zatwierdzonych danych. Wnioski Q5 nie mogą zastąpić niezależnej akceptacji ani brakujących dowodów. Jeżeli któryś element nie jest sprawdzony, odnotuj UNKNOWN/NOT_RUN; nie zmieniaj HOLD na PASS.

## Źródło OQL v6

```oql
VERSION: 6
SCENARIO: Atlas qualification evidence review
DESCRIPTION: Read-only review of reported evidence; no task execution, publication or acceptance.
TASK atlas backlog index presence:
  NAME 'Atlas backlog index presence only'
  PROBE file_contains development/walidacja/r677/ALL-OPEN-BACKLOG.json canonical_tasks
TASK common version qualification:
  NAME 'Review independent common version evidence'
  PROBE needs_probe
TASK twin bench comparison:
  NAME 'Review independently labeled comparison'
  PROBE needs_probe
TASK twin graph qualification:
  NAME 'Review graph evidence and dependencies'
  PROBE needs_probe
TASK twin owner outcome:
  NAME 'Review owner outcome measurements'
  PROBE needs_probe
TASK reactor outcome:
  NAME 'Review independent end to end result'
  PROBE needs_probe
```

## Weryfikacja dokumentu przez CoTutorial
Z katalogu odtworzonego Atlasu, po umieszczeniu pliku OQL w tym katalogu:
```text
cotutorial from-oql Atlas-Qualification-CoTutorial.oql --no-vm-probe --output Atlas-Qualification-CoTutorial.json
cotutorial plan Atlas-Qualification-CoTutorial.json
cotutorial verify Atlas-Qualification-CoTutorial.json
```
Są to udokumentowane wejścia źródłowe CoTutorial. Pierwsza sonda sprawdza jedynie obecność znacznika indeksu, nie integralność i nie gotowość. Pięć sond needs_probe pozostaje celowo niewiązanych, dopóki właściciel odpowiedniej kwalifikacji nie dostarczy rzeczywistych, sprawdzonych sond i źródeł. Nie używać ogólnego potwierdzenia wszystkich kroków, nie omijać niezaliczonych bramek. Markdown jest dokumentem czytelnym dla człowieka, a nie bezpośrednim wejściem wykonawczym. Nie wywoływać run z uprawnieniami mutacji.

## Raport
Zachować per etap: status, dokładną rewizję i wersję, identyfikator/skrót dowodu, zakres, rzeczywiste wyniki i ograniczenia, niezależnego recenzenta. Odróżnić wynik sondy od odbioru. Nie przypisywać akceptacji na podstawie samego raportu lub zielonego CI. Dalsza praca z istniejącymi właścicielami, bez dublowania ticketów.

## Źródła standardu
- https://github.com/cotutorial/cotutorial/blob/main/docs/OPERATIONS.md
- https://github.com/cotutorial/cotutorial/blob/main/docs/DEVELOPMENT.md
- https://github.com/cotutorial/cotutorial/blob/main/src/cotutorial/oql_bridge.py
- https://github.com/cotutorial/cotutorial/blob/main/src/cotutorial/cli.py

Składnię porównano ze źródłami; natywna kompilacja i uruchomienie NOT_RUN (CoTutorial nie jest zainstalowany w środowisku przygotowania pliku).
