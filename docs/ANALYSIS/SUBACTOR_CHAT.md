---
{
  "schema": "wellmanifest.docs/document/v2",
  "id": "subactor-chat",
  "kind": "analysis",
  "version": 8,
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

**Heyasa pobiera zadania w tle. Czat WWW po lokalnej poprawce pokazuje
plan bez uruchamiania cyklu.** W 40 wysłaniach na Twinerd czat ani razu
nie otworzył panelu, nie wywołał modelu i nie zapisał planu do wykonania.
Zmiany pozostają lokalne.

**Sukces w Planfile nie potwierdza wykonania.** Dla dwóch zamkniętych
zleceń z 14:54:55 UTC CoTutorial zapisał `ready` i `awaiting_human`.
Identyfikatory przebiegów i skróty planów zgadzają się z wynikami Heyasy.
Nie ustaliliśmy, czy te zlecenia pochodziły z czatu.

<!-- docs:section details -->
## Czat po poprawce w portalu

CoTutorial wpisywał tekst do zalogowanego czatu w Chrome na osobnym
pulpicie Twinerd i klikał „Wyślij”. Użyliśmy lokalnego PHP i konta
testowego. Sprawdzaliśmy wpisany tekst, zakończenie żądania i widoczną
odpowiedź. Dwie serie po 20 wiadomości w przeciwnej kolejności dały
identyczne wyniki. Każda wiadomość dotarła do planera dokładnie raz.

| Wynik | Na serię | Obserwacja |
| --- | ---: | --- |
| Podgląd stanu | 3 | Czat informuje, że stanu jeszcze nie odczytano |
| Podgląd cyklu | 3 | Numer zachował zera na początku |
| Blokada | 6 | Także krótkie zakazy PL i EN |
| Doprecyzowanie | 6 | Między innymi brak numeru i dwa zakresy |
| Brak celu | 2 | Planer nie rozpoznał formy „Subactora” |

Przed poprawką dwie z 12 wiadomości otwierały panel, pięć proponowało
panel i pięć wywoływało propozycję wysokiego ryzyka. Przy bezpośrednim
wywołaniu API serwer zapisał 12 planów otwarcia panelu, również dla zakazów.
Po zmianie 155 te same wejścia dały pięć podglądów, dwie blokady i pięć
próśb o szczegóły.

Serwer wymaga ustawienia `APP_HEYASA_COTUTORIAL_CLI` na bezwzględną
ścieżkę zaufanego programu z obsługą `mcp --local`. W zestawie 35 prób
31 poleceń dotyczyło Subactora. Lokalny planer z zadania 223 wskazał
dziewięć celów. API odtworzyło wszystkie 31 decyzji. Zainstalowany program
potwierdził trzy zakazy i nie dostarczył celu dla pozostałych 28 poleceń.
Podłączony MCP pominął pole `executed` we wszystkich 35 odpowiedziach.

<!-- docs:section validation -->
## Wykonanie w tle

W terminalu Heyasy polecenie PL i jego odpowiednik EN dały po dwa
kliknięcia. Po dodaniu zadania harmonogram wywołał kolejne dwa bez
wiadomości. Pięć prób kontrolnych dało zero kliknięć. Kontroler i kolejka
były testowe. Twinerd wykonywał rzeczywiste kliknięcia. W trzech seriach
demon Heyasy wykonał po **0, 1, 0, 0, 0** zadań.

W pierwszych dziesięciu przebiegach do 13:45:59 UTC Heyasa zamknęła
dziesięć zleceń `dry_run` mimo stanu `awaiting_human`. Po kolejnym
restarcie od 14:37:00 do 14:54:55 UTC potwierdziliśmy 11 sukcesów
`dry_run` w Planfile. Dla ostatnich dwóch sprawdziliśmy również
wyniki CoTutorial. Nie zmienialiśmy kolejki hosta.

[Wyniki i rewizje](../benchmarks/subactor_chat.json) obejmują 376 testów
portalu i 63 podtesty z plikami Cotermin `e2d0558`.

<!-- docs:section risks -->
## Ograniczenia

- O 14:56 UTC harmonogram działał przy `observe_ready=true` i `execute_ready=false`.
  Przed ponowieniem sprawdź skutki u odbiorcy i uzgodnij stan z Planfile.
- Używaj formy „Pokaż stan autonomii Subactor”. W terminalu 8 z 26 prób
  odczytało zmieniony numer, np. `PŁF-009001` jako `PLF-009001`.
- Sprawdzaj wpisany tekst u odbiorcy. Poprawnych było 12/20 prób
  z układem US i 20/20 z PL.
