# SubscriptionAgent

Lokalny asystent w oknie czatu, który znajduje Twoje subskrypcje i podpowiada, z czego zrezygnować.
Zbiera je z historii przeglądarki, faktur PDF, zdjęć i zrzutów ekranu oraz z wpisów ręcznych. Potem liczy
koszt i pokazuje dwa warianty oszczędności: zrównoważony i oszczędniejszy.

Model językowy działa na Twoim komputerze, a Twoje dane nie są nigdzie wysyłane. Zasada projektu brzmi:
**Python decyduje, model tylko pomaga**. Sumy, reguły i wybór usług liczy kod, więc aplikacja działa
także bez modelu. Agent tylko rekomenduje i niczego nie anuluje.

## Uruchomienie

**Windows / Linux** – launcher buduje się raz (wystarczy dowolny Python):

```
python -m pip install pyinstaller
python launcher/build.py
```

Powstaje `SubscriptionAgent.exe` (Windows) albo `SubscriptionAgent` (Linux). Przy pierwszym starcie launcher
pobiera do `runtime/` uv, Pythona, zależności, silnik Ollama i modele. Przy kolejnych startach od razu
otwiera aplikację.

**Podczas pracy nad kodem:**

```
uv run main.py
```

Na ekranie startowym wybierasz „Start” (pełna wersja) albo „Demo” (przykładowe dane).

## Struktura i stack technologiczny

**Stack**

- **Python 3.11–3.13**, zależności i środowisko: **uv**, launcher: **PyInstaller**
- **Interfejs:** **NiceGUI** (okno czatu), **pywebview** (natywne okno na Windows, na innych systemach przeglądarka)
- **Modele:** **Ollama** uruchamiana lokalnie, **Qwen 3.5** (2B / 4B / 9B dobrany do sprzętu, czyta też obrazy),
  **bge-m3** (wyszukiwanie w regulaminach)
- **Dane i walidacja:** **Pydantic**, **SQLite**, **NumPy**
- **Pliki:** **pypdf**, **pypdfium2**, **Pillow** + **pillow-heif**
- **Pozostałe:** **requests**, **psutil**, **pytest**

**Struktura**

```
main.py          start aplikacji i przebieg rozmowy
launcher/        launcher (uv → Python → main.py), build.py, make_icon.py
config/          settings.toml (ustawienia), services.toml (katalog usług)
core/            modele danych, ustawienia, ścieżki, rejestr tooli, selfcheck, logika rozmyta
tools/scripts/   21 tooli – jeden plik lub pakiet = jedno narzędzie
tools/hooks/     wokół każdego toola: walidacja, cache, anonimizacja, logi, postęp
llm/             obsługa Ollamy, klient, zadania modelu (tasks/), prompty
demo/            wersja demo: dane przykładowe i wyciąg PDF
ui/              okno czatu i komponenty
tests/           tools/ (przy każdym starcie), core/, eval/ (ocena modeli), user/
data/            Twoje dane – baza, wgrane pliki, regulaminy
cache/           można usunąć w każdej chwili
runtime/         uv, Python, Ollama, modele
logs/            logi aplikacji, selfchecku i Ollamy
```

## Dodatkowe informacje

### Proces działania

1. **Przygotowanie** – test każdego toola, sprawdzenie Ollamy, pobranie brakujących modeli.
2. **Historia przeglądarki** – Brave, Edge i Vivaldi eksportują ją przez tymczasowe rozszerzenie. Inne przeglądarki
   (Chrome, Firefox, Opera…) są odczytywane z plików. Usługi płatne trafiają od razu na listę, a te, które
   działają też za darmo (np. YouTube, Spotify), do pytania „czy za nie płacisz?”.
3. **Faktury, zdjęcia, zrzuty ekranu** – model czyta kwoty, a Python sprawdza, czy każda kwota jest w dokumencie.
4. **Ręczne dodawanie** – kilka pozycji naraz.
5. **Zestawienie** – edycja listy i tabela kosztów miesięcznych i rocznych.
6. **Cel i suwaki** – co jest dla Ciebie ważne: wartość do ceny, używanie, usługi, które się dublują, unikanie kar, cena.
7. **Analiza** – dwa warianty, każdy jako lista Usuń / Zostaw z powodem przy każdej usłudze.
8. **Zacznij od nowa** – powrót do preferencji albo start od zera.

### Wersja demo

Cały przebieg na zmyślonych danych, bez odczytu historii i plików z komputera. Historia, wyciąg z banku
(`demo/wyciagi_subskrypcje_skan.pdf`) i wpisy ręczne są przygotowane z góry; analiza działa jak w pełnej wersji.
Po wyniku możesz zacząć demo od zera, wrócić do preferencji albo przejść do pełnej wersji.

### Flagi

```
--browser          przeglądarka zamiast natywnego okna
--headless         przeglądarka bez automatycznego otwierania
--port N           port serwera
--no-llm           bez modelu, same reguły
--selfcheck-only   tylko testy tooli
--skip-selfcheck   start bez testów tooli
--diag-history     diagnostyka odczytu historii przeglądarek
```

Launcher przekazuje je dalej, np. `SubscriptionAgent.exe --no-llm`.

### Ustawienia

Ustawienia są w `config/settings.toml`. Najważniejsze:

- `llm.mode` – `local`, `external` albo `off`
- `llm.model` – `auto` albo dowolny model z Ollamy
- `ui.window` – `auto`, `native` albo `browser`
- `history.since_days` – z ilu dni brać historię
- `terms.fetch_online` – pobieranie regulaminów usług z internetu

Zmienne `SUBAGENT_LLM_MODE`, `SUBAGENT_LLM_BASE_URL` i `SUBAGENT_UI_WINDOW` nadpisują plik.

### Testy

```
python -m pytest tests/core                      # pobieranie, historia, demo
python -m tests.eval.run --models qwen3.5:4b     # ocena modelu na przykładowych dokumentach
```

Testy z `tests/tools/` uruchamiają się przy każdym starcie aplikacji. Tool, który nie przejdzie testu, zostaje
wyłączony. Jeśli to tool krytyczny, aplikacja się nie uruchamia.

### Ograniczenia

- Ceny w katalogu usług są orientacyjne – kwoty potwierdzasz na liście.
- Z PDF czytane są pierwsze 3 strony.
- Wznawianie przerwanej sesji nie jest jeszcze gotowe.
- Na macOS Ollamę trzeba zainstalować ręcznie.
