# SubscriptionAgent

Lokalny asystent, który wykrywa Twoje subskrypcje (historia przeglądarki, faktury PDF, zdjęcia
i zrzuty ekranu, wpisy ręczne), pokazuje ich koszt i proponuje, z czego zrezygnować. Działa w oknie
czatu. Modele językowe (Ollama) działają na Twoim komputerze – dane nie wychodzą na zewnątrz.

Zasada projektu: **Python decyduje, model tylko pomaga.** Każde użycie LLM to wąskie zadanie ze
schematem JSON, walidacją w Pythonie i planem awaryjnym. Wybór subskrypcji, sumy i reguły liczy kod.
Bez modelu aplikacja też działa, tylko na samych regułach.

## Uruchomienie

### Windows

Zbuduj launcher jednorazowo (wystarczy dowolny Python, uv nie jest potrzebny):

```
python -m pip install pyinstaller
python launcher/build.py
```

Potem uruchamiasz dwuklikiem `SubscriptionAgent.exe` (ikona: świnka-skarbonka). Launcher sam pobiera uv,
Pythona i zależności do `runtime/`. Przy kolejnych startach sprawdza tylko, czy zależności się nie zmieniły,
i od razu otwiera aplikację. Do czasu pojawienia się okna widać małe okienko „Uruchamiam aplikację…”.

### Linux (bash)

Te same komendy budują binarkę `SubscriptionAgent`:

```
python3 -m pip install pyinstaller
python3 launcher/build.py
./SubscriptionAgent
```

### Kolejność startu

1. **Okno aplikacji** pojawia się od razu (poniżej 1 s od uruchomienia Pythona).
2. **Ekran „Przygotowanie”** – w tle, z listą kroków i paskami postępu:
   - test każdego toola (selfcheck, osobny proces, około 2 s),
   - silnik Ollama: sprawdzenie, a jeśli go nie ma – pobranie,
   - brakujące modele:
     - jeden model Qwen 3.5 do wszystkiego – rozmowy, logiki i odczytu faktur oraz zdjęć (jest
       multimodalny). Rozmiar dobiera się do sprzętu (`llm/models.py`): 9B przy karcie graficznej
       z co najmniej 8 GB, 4B przy karcie z 4 GB albo przy 12 GB RAM, 2B na słabszych komputerach,
     - `bge-m3` (około 1,2 GB) – wyszukiwanie w regulaminach.

   Silnik i modele pobierają się **wieloma połączeniami naraz** (`core/download.py`, 16 połączeń, sprawdzanie
   sumy sha256, wznawianie po przerwaniu). Jedno połączenie, którego używa Ollama, często nie wykorzystuje
   łącza. Warstwy modelu trafiają prosto do `runtime/models/blobs` (`llm/registry.py`), a Ollama tylko
   je rozpoznaje. Gdy rejestr jest niedostępny, model pobiera zwykłe `ollama pull`. Modele są już
   skwantyzowane (Q4_K_M), więc to najmniejsze sensowne wersje.

   Modele zapisują się w `runtime/models` i **nie są pobierane ponownie**. Przenosisz aplikację do innego
   katalogu albo na inny komputer? Skopiuj `runtime/models` razem z nią.
3. **Ekran startowy**: przycisk „Start” (przycisk „Test” nie jest jeszcze podpięty).

Po przygotowaniu modele są „rozgrzewane” w tle i zostają w pamięci przez 30 minut, więc pierwsza
odpowiedź nie czeka na wczytanie modelu.

**Panel „Modele”** (prawy górny róg): po najechaniu kursorem pokazuje, który model do czego służy
i w jakim jest stanie (gotowy, w pamięci GPU/CPU), a pod spodem zużycie RAM, GPU i CPU w %.

### Bez launchera (podczas pracy nad kodem)

```
uv run main.py                  # natywne okno (Windows) / przeglądarka
uv run main.py --browser        # wymuś przeglądarkę
uv run main.py --no-llm         # bez modelu, same reguły
uv run main.py --selfcheck-only # tylko testy tooli
uv run main.py --diag-history   # diagnostyka odczytu historii przeglądarek (bez okna)
```

Launcher przekazuje te same argumenty dalej, np. `SubscriptionAgent.exe --diag-history`.

## Przebieg rozmowy (`main.py → pipeline`)

1. **Historia przeglądarek**:
   - Najpierw lista przeglądarek, z których historię eksportuje sama przeglądarka (`history_export`):
     Brave, Edge, Vivaldi. Domyślna przeglądarka systemu jest podpisana „(domyślna)” i jako jedyna
     od razu zaznaczona (gdy domyślna jest spoza listy, np. Chrome – zaznaczona jest pierwsza).
     Aplikacja zamyka wybraną przeglądarkę (za zgodą), otwiera ją z tymczasowym rozszerzeniem
     (`--load-extension`) na stronie zgody; po kliknięciu „Zezwól i wyślij” wizyty (host + ścieżka)
     trafiają do lokalnego odbiornika na 127.0.0.1. Nic nie zostaje zainstalowane na stałe.
     Chrome nie jest na liście – Google usunął `--load-extension` z wydań z marką Chrome.
   - Metoda zapasowa – przycisk „Odczytaj z plików” albo brak Brave/Edge/Vivaldi: odczyt baz
     (także przy otwartej przeglądarce): `browser_history` → `usage_stats` → `detect_subscriptions`.
   - Gdy plik jest zablokowany, aplikacja sprawdza (Restart Manager Windows), **który proces** go trzyma,
     i proponuje „Zamknij Google Chrome i spróbuj ponownie” (`close_browsers` zamyka dokładnie te procesy).
   - Gdy nic się nie uda: w czacie jest raport (co znaleziono, jaka metoda, jaki błąd, kto blokuje)
     z przyciskiem „Kopiuj”; ten sam raport zapisuje się w `logs/history_report.txt`.
   - Checklista stron, które działają też za darmo (YouTube, Allegro Smart!, Gemini): „czy za nie płacisz?”.
   - Często odwiedzane strony spoza katalogu ocenia model: płatna usługa, sklep z płatnym programem
     (pytanie dotyczy programu, np. „Allegro Smart!”, „Empik Premium”), zwykła strona (sklep bez programu,
     wyszukiwarka, bank – pomijana) albo „nie wiem” (pytanie tylko przy śladach abonamentu w adresach,
     np. /premium, /abonament). Same strony konta czy koszyka nie wystarczają.
2. **Faktury PDF, zdjęcia, zrzuty ekranu** – wiele plików naraz (`invoice_reader`).
3. **Ręczne dodawanie** w osobnym oknie – kilka pozycji naraz.
4. **Zestawienie** z edycją wszystkich danych. Kolumny: usługa, plan, kwota, okres rozliczeń,
   ostatnie użycie (data z kalendarza), „Zostaw subskrypcję”, a na końcu X (usuwanie z potwierdzeniem).
   Plan, z którego wynika okres (z katalogu albo wpisany, np. „roczny”), ustawia okres rozliczeń –
   można go potem zmienić. Poprawki można też wpisać tekstem (`apply_corrections`). Ta sama usługa z kilku źródeł łączy się
   w jedną pozycję (`merge_subscriptions`).
5. **Cel – „Co chcesz osiągnąć?”** – bez kwot. Pod pytaniem są dwa kafelki (`goal_suggestions`) zbudowane
   z obserwacji: usługi, które się dublują, nieużywane, dające mało za swoją cenę, ostrożne porządki albo
   śmiałe cięcie (np. „Jedna platforma z serialami”). Cel tekstem (`parse_preferences`) ustawia tylko
   początkowe położenie suwaków, unikanie kar i usługi do zachowania („zostaw Spotify”); kwoty są pomijane.
6. **Suwaki – zawsze**. Model wybiera od 1 do 5 wskaźników (`preference_questions` + `choose_indicators`)
   z listy: wartość do ceny, usługi, które się dublują, rzadko używane, śmiałość cięcia, unikanie kar, cena.
   Python dopuszcza tylko te, które mają sens dla danych (bez historii nie ma pytania o używanie itd.).
   Każdy suwak ma 5 stopni: niekoniecznie (-1), raczej nie (-0,5), obojętne (0 – bez zmian), raczej tak
   (+0,5), przeważnie (+1). `fuzzy_preferences` zamienia je logiką rozmytą na łagodne mnożniki wag
   (około ×0,65 … ×1,35) i próg rezygnacji (0,25 ostrożnie … 0,5 śmiało).
7. **Podsumowanie ustawień** (`summarize_preferences`): model streszcza w 2–4 zdaniach, jak zrozumiał
   ustawienia, bez kwot, wag i liczb technicznych. Potem pytanie „Czy tak ma zostać?”.
8. **Analiza**: `terms_rag` → `scoring` → `solver` → `variants` → `explain`. Zawsze **dwa warianty**:
   „Zrównoważony” i „Oszczędniejszy”, każdy jako płaska lista **Usuń / Zostaw** całej listy, przy każdej
   usłudze cena i powód.
   - Ocena usługi (`scoring`): głównie **wartość do ceny** (ocena modelu 1–5 z `service_overlaps`), potem
     **używanie** (dni z wizytami w 90 dniach, łagodnie czas od ostatniego użycia), na końcu cena.
     Brak danych nie spycha usługi do rezygnacji: brakujący składnik nie jest liczony, a bez żadnych danych
     usługa zostaje.
   - Usługi, które się dublują (model ocenia, co robi każda platforma: Netflix + HBO Max + Disney+ to seriale,
     YouTube Premium to YouTube bez reklam i muzyka): zostaje najlepsza z grupy, reszta odpada.
   - „Zostaw subskrypcję”, kara przy „bez kar” i brak kwoty chronią usługę w obu wariantach.
   - Wariant oszczędniejszy ma wyższy próg; gdyby wyszedł taki sam, dochodzi najmniej potrzebna z pozostałych
     usług (z takim opisem).
9. **„Zacznij od nowa”** – nakładka z dwoma przyciskami: „Wróć do etapu preferencji” (lista zostaje)
   albo „Zacznij od zera”.

## Faktury, zdjęcia, zrzuty ekranu

Każdy plik trafia do modelu wizyjnego jako obraz:

- PDF jest renderowany strona po stronie.
- Zdjęcia z telefonu (HEIC, JPG) są obracane według EXIF.
- Długie zrzuty ekranu (np. Messenger, lista subskrypcji w App Store / Google Play) są dzielone
  na fragmenty.

Dłuższy bok obrazu jest zmniejszany do 1600 px. Jeden obraz może dać kilka subskrypcji.
Model dostaje obraz strony PDF razem z jej warstwą tekstową. Każda kwota musi mieć dowód – fragment
przepisany z obrazu (np. „Do zapłaty: 49,99 zł”). Python sprawdza, że kwota jest w dowodzie i w tekście PDF;
inaczej odpowiedź wraca do modelu z błędem. Okres (miesięczny / roczny) też wymaga dowodu z dokumentu –
bez niego aplikacja przyjmuje płatność miesięczną i o tym ostrzega. Gdy model nie potwierdzi kwot,
PDF z tekstem jest czytany z warstwy tekstowej (pierwszeństwo: „do zapłaty”, potem „brutto”, nigdy netto/VAT).

## Jak obudowane są odpowiedzi AI

Każde z 12 zadań modelu (`llm/tasks/`) przechodzi ten sam cykl: schemat JSON → wspólne zabezpieczenia
tekstu (pusta odpowiedź, za długa, kod, linki) → walidacja reguł w Pythonie → poprawka z listą błędów
(zadania odczytu i rozumienia tekstu: do 3 prób) → plan awaryjny (reguły albo szablon). Tryb „myślenia”
modelu jest wyłączony (`llm.think = false`) – przy wyciąganiu danych tylko spowalnia; każde zadanie ma limit
długości odpowiedzi (`max_tokens`).

| Zadanie | Co sprawdza Python | Gdy się nie uda |
|---|---|---|
| `classify_domains` | każda domena dokładnie raz, krótka nazwa bez adresów | domeny jako „nie wiem” |
| `extract_image`, `extract_invoice` | kwota jest w przepisanym dowodzie i w tekście PDF; okres tylko z dowodem | odczyt z tekstu PDF albo ręcznie |
| `extract_terms` | każdy cytat musi występować w regulaminie (pole ze zmyślonym cytatem jest odrzucane) | reguły (rodzaj umowy) |
| `parse_corrections` | tylko usługi z listy, kwoty i okresy z tekstu; model rozumie całą wiadomość, reguły uzupełniają | reguły |
| `parse_preferences` | usługi „zostaw” z listy i wspomniane w tekście; „dublujące się” tylko przy takich słowach; bez kwot | reguły |
| `choose_indicators` | 1–5 wskaźników tylko z dopuszczonych; bez celu suwaki zaczynają od „obojętne” | wybór z reguł |
| `group_services` | każda nazwa dokładnie raz, ocena wartości 1–5 z powodem bez wymyślonych liczb, grupy tylko z nazw z listy, usługa w co najwyżej jednej grupie | decyzja z używania i ceny |
| `suggest_goals` | 2 różne kafelki, bez kwot i liczb, „po jednej” tylko przy dublujących się | kafelki z szablonu |
| `summarize_preferences` | bez kwot, wszystkie usługi „zostaw”, bez wag i mnożników | opis z szablonu |
| `explain_result` + `verify_explanation` | liczby i nazwy z faktów, niezależny weryfikator | uzasadnienie z szablonu |

Gdy model pracuje dłużej niż sekundę, nad polem wiadomości widać, co robi i od ilu sekund
(np. „Piszę uzasadnienie – model myśli… 7 s”).
Bez modelu wizyjnego PDF z tekstem jest czytany awaryjnie z tekstu, a zdjęcie trzeba dodać ręcznie.

## Ocena modeli (`tests/eval`)

Zestaw z oczekiwanymi wynikami: 12 dokumentów (faktury PDF – także z kwotą netto i VAT, w USD i EUR,
dwustronicowa; skan ze zdjęcia; zrzuty z App Store, Google Play, powiadomień banku, długi zrzut; obraz bez
subskrypcji), domeny do rozpoznania, dublujące się usługi, poprawki z wieloma zmianami i cele.
Uruchamia prawdziwe toole z prawdziwym modelem i zapisuje raport w `logs/eval/raport_<czas>.md`:

    python -m tests.eval.run --models qwen3.5:4b,gemma4:e4b --start   # pobierze i uruchomi modele
    python -m tests.eval.run --models none                              # punkt odniesienia bez modelu

Dane generuje `tests/eval/make_data.py` (potrzebny tylko do ich odtworzenia: `fpdf2`).

## Struktura

```
SubscriptionAgent.exe   launcher (budowany z launcher/, nie zawiera kodu aplikacji)
main.py                 etapy: selfcheck → Ollama/modele → okno → pipeline
launcher/               launcher.py (uv → Python → main.py), build.py (PyInstaller), make_icon.py, icon.ico
config/                 settings.toml (ustawienia), services.toml (katalog usług)
core/                   modele danych, ścieżki, ustawienia, rejestr tooli, selfcheck, logika rozmyta
tools/scripts/          toole – jeden plik lub pakiet = jedno narzędzie (21 tooli); _windows.py – funkcje Windows
tools/hooks/            wokół każdego toola: walidacja, cache, anonimizacja, log, postęp
llm/                    runtime (Ollama), klient, LLMTask, zadania (tasks/), prompty (prompts/)
ui/                     app.py, chat.py, theme.py (kolory), components/ (nakładki, zestawienie, formularze)
tests/tools/            test każdego toola – uruchamiane przy KAŻDYM starcie
tests/core/             testy pobierania i blokad historii na Windows (python -m pytest tests/core)
tests/user/             test użytkowy całego przebiegu (na razie pusty)
data/                   dane użytkownika (baza, wgrane pliki, regulaminy) – nie do odtworzenia
cache/                  można usunąć w każdej chwili
runtime/                uv, Python, venv, Ollama, modele
logs/                   launcher.log, app.log, selfcheck.log, ollama.log, traces/*.jsonl
```

## Jak dodać tool

1. Utwórz `tools/scripts/<nazwa>.py` (albo pakiet `<nazwa>/`) z kontraktem:

   ```python
   NAME = "<nazwa>"            # równe nazwie pliku
   LABEL = "Opis dla użytkownika"
   CRITICAL = False            # True = nieudany test zatrzymuje program
   class Input(BaseModel): ...
   class Output(BaseModel): ...
   def run(inp: Input) -> Output: ...
   ```

2. Dodaj `tests/tools/test_<nazwa>.py`. Bez tego pliku selfcheck nie przepuści toola.
3. Wywołaj go w `main.py`: `await tools.acall("<nazwa>", ...)`.

## Selfcheck przy starcie

- Każdy tool musi mieć swój test. Testy działają w katalogu tymczasowym, z `FakeLLM` zamiast Ollamy,
  i nie potrzebują sieci.
- Gdy nie przejdzie test toola krytycznego, program się nie uruchamia (kod 2, szczegóły w `logs/selfcheck.log`).
- Gdy nie przejdzie test innego toola, tool zostaje wyłączony, a czat o tym informuje.

## Ustawienia (`config/settings.toml`)

- `llm.mode`: `local` (własna Ollama w `runtime/`), `external` (istniejący serwer, `llm.base_url`), `off`
- `llm.model` (domyślnie `auto` – Qwen 3.5 2B/4B/9B dobrany do sprzętu; można wpisać dowolny model
  z biblioteki Ollamy, np. `gemma4:e4b`), `llm.vision_model` (`auto` = ten sam model; `""` wyłącza odczyt
  obrazów), `llm.embed_model`, `llm.think` (domyślnie `false`)
- ścieżki profili przeglądarek dla Windows, Linuxa i macOS (Chrome, Edge, Brave, Opera, Opera GX,
  Vivaldi, Chromium, Yandex, Arc, Firefox, LibreWolf, Waterfox, Zen). Inne przeglądarki i profile
  znajduje dodatkowe przeszukanie katalogów użytkownika.

Zmienne środowiskowe nadpisują plik: `SUBAGENT_LLM_MODE`, `SUBAGENT_LLM_BASE_URL`, `SUBAGENT_UI_WINDOW`,
`SUBAGENT_OLLAMA_RELEASES`.

## Gdy historia się nie wczytuje

Eksport przez przeglądarkę: jeśli karta zgody zostaje na „Łączę z exporterem…”, ta wersja przeglądarki
nie wczytała rozszerzenia – wybierz inną przeglądarkę z listy albo „Odczytaj z plików”. Przy eksporcie
przeglądarka musi zostać zamknięta, bo nowe okno trafia do działającego procesu i pomija rozszerzenie.

Odczyt z plików:
Najpierw rozwiń w czacie „Szczegóły” pod komunikatem o historii (albo otwórz `logs/history_report.txt`).
Raport pokazuje każdy znaleziony plik historii: rozmiar, datę zmiany, kolejne próby odczytu z wynikiem
i proces, który blokuje plik.

Jak aplikacja czyta historię:

1. Szuka baz historii w znanych ścieżkach, a potem przeszukuje katalogi użytkownika (`AppData\Local`,
   `AppData\Roaming`; na Linuksie `~/.config` i `~/.mozilla`). Bazą Chromium jest plik `History`
   z plikiem `Preferences` obok, a bazą Firefoksa – `places.sqlite`.
2. Kopiuje bazę odczytem współdzielonym (Windows `CreateFileW` z pełnym współdzieleniem). Działa nawet
   wtedy, gdy przeglądarka ma plik otwarty. Zwykłe `shutil.copy2` w Pythonie 3.12 używa `CopyFile2`,
   które na takim pliku kończy się błędem WinError 32.
3. Plik większy niż 1 GB: bajty blokad SQLite (na 1 GB, bez danych) są pomijane zamiast przerywać kopię.
4. Kopia zrobiona w trakcie zapisu jest ponawiana (do 3 razy). Potem: kopia przez SQLite i odczyt bezpośredni.
5. Za blokadę uznawany jest tylko WinError 32/33 albo „database is locked”. Wtedy Restart Manager mówi,
   który proces trzyma plik, a aplikacja proponuje zamknąć dokładnie ten proces: najpierw łagodnie,
   a po kilku sekundach wymusza zamknięcie tylko tych PID-ów. Każdy inny błąd (np. brak uprawnień,
   uszkodzona kopia) trafia do raportu bez propozycji zamykania przeglądarki.
6. Pomijane są wizyty, których nie widziałeś: ramki na stronach, pośrednie przekierowania, osadzenia
   i pobrania. Wizyty zsynchronizowane z innych urządzeń są liczone (to też używanie usługi).
7. Kopie baz w `cache/history` są usuwane od razu po odczycie, a pozostałości – przy następnym odczycie.
8. Czat rozróżnia: błąd odczytu (raport), bazy odczytane, ale brak wizyt w ostatnich N dniach,
   oraz brak historii jakiejkolwiek przeglądarki. Błąd nierozpoznanej aplikacji znalezionej przy
   przeszukiwaniu dysku nie zatrzymuje przebiegu, gdy inne przeglądarki odczytały się poprawnie.

Jeśli mimo to plik jest zablokowany, przeglądarka działa w tle. Dotyczy to Chrome („Kontynuuj
działanie aplikacji w tle”) i Edge („Przyspieszenie uruchamiania”). Użyj „Zamknij je za mnie”
w aplikacji.

Diagnostyka: `SubscriptionAgent.exe --diag-history` (albo `uv run main.py --diag-history`). Pokaże:

- które bazy historii znalazł,
- które przeglądarki działają,
- ile wizyt odczytał z każdej i którą metodą.

Błędy są też w `logs/traces/*.jsonl` (zdarzenie `history_source_error`).

## Ikona

`python launcher/make_icon.py` rysuje świnkę-skarbonkę i zapisuje `launcher/icon.ico` (exe),
`ui/static/favicon.ico` (okno i pasek zadań) oraz `icon.png` i `favicon.png` (strona). `launcher/build.py`
dołącza ikonę do exe.

Pasek zadań (Windows): okienko startowe i okno aplikacji mają ten sam identyfikator
(`nicegui.SubscriptionAgent`), więc zajmują jeden przycisk z ikoną świnki. Okno natywne działa w osobnym
procesie. Tam `ui/window_icon.py` nadaje mu ikony w dokładnych rozmiarach (wcześniej ikona była wczytywana
z pliku PNG, którego Windows nie przyjmuje, i na pasku zostawało puste miejsce).

## Ograniczenia

- Ceny w `config/services.toml` są orientacyjne; kwoty i plany potwierdzasz na liście.
- Wznawianie przerwanej sesji nie jest jeszcze podłączone (checkpointy są zapisywane).
- Na macOS Ollamę trzeba zainstalować ręcznie (albo `llm.mode = "external"`).
- Agent tylko rekomenduje – niczego nie anuluje.
