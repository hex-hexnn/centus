# Centus — Aplikacja do Zarządzania Budżetem Domowym

**Centus** to nowoczesna, responsywna aplikacja webowa stworzona w frameworku **Django 5**, służąca do kompleksowego zarządzania finansami osobistymi. Łączy ewidencję transakcji, kontrolę limitów miesięcznych, kalendarz stałych subskrypcji oraz interaktywną analitykę (**Chart.js**) z dwoma modułami opartymi na **Google Gemini AI**: cache'owanym doradcą oszczędnościowym oraz multimodalnym skanerem paragonów (OCR).

---

## Kluczowe funkcjonalności

- **Pulpit i historia operacji** — podsumowanie wpływów, wydatków i bilansu, filtrowanie po miesiącu, kategorii, rodzaju i opisie, paginacja oraz interaktywny wykres bilansu.
- **Skanowanie paragonów (Multimodalny OCR AI)** — wgrywanie zdjęć paragonów (walidowanych i skalowanych przez Pillow), automatyczny odczyt tekstu, kwoty, daty, opisu oraz dopasowanie lub utworzenie kategorii wydatków w obrębie konta użytkownika, z formularzem weryfikacji przed zaksięgowaniem.
- **Rekomendacje oszczędnościowe AI z pamięcią podręczną** — spersonalizowane porady finansowe generowane przez Google Gemini API na podstawie bieżącego i poprzedniego miesiąca, limitów oraz subskrypcji:
  - **Cache bazodanowy (`CachedRecommendation`)** oparty na skrócie **SHA-256** stanu finansów (natychmiastowe ładowanie bez powielania zapytań do API; automatyczne odświeżenie po zmianie danych lub ręcznie przyciskiem *„Odśwież AI”*).
  - **Ochrona prywatności (PII)** — automatyczne maskowanie numerów kont (IBAN), adresów e-mail i długich ciągów cyfr przed wysyłką do zewnętrznego API.
  - **Fallback regułowy** — bezawaryjne przełączenie na lokalny silnik regułowy w przypadku braku klucza API, braku sieci lub limitu zapytań.
- **Limity budżetowe** — miesięczne limity dla kategorii wydatków z paskami postępu, kwotą wydaną oraz pozostałym budżetem (bez zapytań `N+1`).
- **Kalendarz finansowy i pełny CRUD subskrypcji** — obsługa cykli miesięcznych i rocznych, wstrzymywania/wznawiania subskrypcji oraz automatyczne dopasowanie dni płatności `29–31` w krótszych miesiącach.
- **Kategorie per użytkownik** — pełna izolacja kategorii pomiędzy kontami oraz automatyczne tworzenie zestawu 8 kategorii startowych przy rejestracji.
- **Interfejs Mobile-First i Dark Mode** — dolna nawigacja mobilna (`bottom-nav`), obsługa jasnego i ciemnego motywu synchronizowanego na żywo z wykresami Chart.js oraz udogodnienia dostępności (ARIA, tabele danych pod wykresami).

---

## Stos technologiczny

| Warstwa | Technologie |
| :--- | :--- |
| **Backend** | Python 3, Django 5.0.6, `django-crispy-forms`, `crispy-bootstrap5`, `python-dotenv` |
| **Baza danych** | **PostgreSQL** (`psycopg[binary] 3.3.10`) jako docelowy silnik + automatyczny fallback **SQLite** |
| **Frontend i UI** | Bootstrap 5.3, Bootstrap Icons, Chart.js 4.4, CSS Custom Properties (Dark/Light Mode) |
| **AI i OCR** | Google Gemini REST API (`systemInstruction`, `responseSchema`, `thinkingConfig`), Pillow (przetwarzanie obrazów) |
| **Testy** | `django.test.TestCase`, `unittest.mock` |

---

## Struktura projektu

```text
centus/
├── core/
│   ├── settings.py          # Konfiguracja Django, PostgreSQL/SQLite, .env, Gemini AI
│   ├── urls.py              # Główny routing (admin, accounts, finance, media)
│   ├── asgi.py / wsgi.py    # Punkty wejścia serwerów aplikacyjnych
├── finance/
│   ├── models.py            # Category, Transaction, BudgetLimit, Subscription, Receipt, CachedRecommendation
│   ├── views.py             # Widoki aplikacji, analityka, kalendarz, OCR i rekomendacje
│   ├── forms.py             # Formularze Django z walidacją domenową i formatami dat HTML5
│   ├── ai_service.py        # Zunifikowany klient Gemini REST API (OCR + rekomendacje + maskowanie PII)
│   ├── recommendations.py   # Silnik rekomendacji AI z cache SHA-256 i fallbackiem regułowym
│   ├── admin.py             # Rejestracja wszystkich modeli w Django Admin
│   ├── apps.py              # Konfiguracja aplikacji i warstwa kompatybilności Python 3.14
│   ├── urls.py              # Routing modułu finance
│   ├── tests.py             # Pakiet testów jednostkowych i integracyjnych
│   └── migrations/          # Migracje schematu i integralności bazy (0001–0010)
├── templates/
│   ├── base.html            # Szablon bazowy (nawigacja desktop/mobile, Dark Mode, alerty)
│   ├── finance/             # Widoki modułu finansowego, paragonów i subskrypcji
│   └── registration/        # Logowanie i rejestracja
├── .env.example             # Szablon zmiennych środowiskowych
├── manage.py                # Narzędzie CLI Django
└── requirements.txt         # Zależności Pythona
```

---

## Instrukcja uruchomienia

### 1. Klonowanie i środowisko wirtualne

**Windows (PowerShell):**
```powershell
cd centus
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

**Linux / macOS:**
```bash
cd centus
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Konfiguracja pliku `.env`

Skopiuj plik `.env.example` do `.env` w katalogu `centus/` i uzupełnij wybrane zmienne:

```powershell
Copy-Item .env.example .env
```

| Zmienna | Domyślna wartość | Opis |
| :--- | :--- | :--- |
| `SECRET_KEY` | klucz deweloperski | Tajny klucz kryptograficzny Django (wymagany unikalny w produkcji). |
| `DEBUG` | `1` | Tryb debugowania (`1`/`0`). |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1` | Lista dozwolonych hostów rozdzielona przecinkami. |
| `USE_POSTGRESQL` | `0` | Ustaw `1`, aby połączyć z PostgreSQL; `0` wymusza fallback do lokalnego SQLite (`db.sqlite3`). |
| `DB_NAME` | `centus` | Nazwa bazy danych PostgreSQL. |
| `DB_USER` | `centus_app` | Użytkownik PostgreSQL. |
| `DB_PASSWORD` | *(puste)* | Hasło użytkownika PostgreSQL. |
| `DB_HOST` / `DB_PORT` | `localhost` / `5432` | Adres i port serwera PostgreSQL. |
| `GEMINI_API_KEY` | *(puste)* | Klucz API z Google AI Studio (`AIza...`). Bez niego aplikacja działa w trybie regułowym. |
| `GEMINI_MODEL` | `gemini-2.5-flash-lite` | Model używany do generowania rekomendacji oszczędnościowych. |
| `GEMINI_OCR_MODEL` | `gemini-2.5-flash` | Model multimodalny używany do odczytu zdjęć paragonów. |
| `GEMINI_USE_VERTEX` | `0` | Opcjonalnie ustaw `1`, jeśli używasz klucza Vertex AI Express Mode (`aiplatform.googleapis.com`). |

### 3. Migracje bazy danych i uruchomienie serwera

```powershell
python manage.py migrate
python manage.py runserver
```

Aplikacja będzie dostępna pod adresem: **http://127.0.0.1:8000/**

*(Opcjonalnie) Aby utworzyć konto administratora do panelu `/admin/`:*
```powershell
python manage.py createsuperuser
```

---

## Testy automatyczne

Pakiet testów w `finance/tests.py` weryfikuje m.in. izolację danych między użytkownikami (brak IDOR), integralność ograniczeń bazodanowych, działanie cache'owania rekomendacji AI (z zamockowanym klientem Gemini), maskowanie PII, multimodalny OCR paragonów oraz poprawne renderowanie wszystkich widoków UI:

```powershell
python manage.py check
python manage.py test --verbosity=2
```
