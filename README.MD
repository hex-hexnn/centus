# Centus — Personal Budget Management Application

## About the Project

Centus is a responsive web application for personal finance and household budget management, developed as a collaborative university project at WSB Merito University.

The application combines transaction management, monthly budget limits, recurring subscriptions, financial analytics, AI-powered savings recommendations and receipt scanning.

## My Contribution — Data Expert

As a member of the Centus project team, my primary responsibilities focused on relational databases and data management.

My contributions include:

- Preparing SQL audit queries for the original SQLite database.
- Working on the transition from SQLite to PostgreSQL.
- Configuring Django's database connection using Psycopg and environment variables.
- Applying database schema migrations.
- Verifying application compatibility with both SQLite and PostgreSQL.
- Running automated tests on both database engines (10/10 tests passed on each).
- Contributing to the implementation of monthly budget limits.

The project was developed collaboratively, with AI-assisted development used during implementation.

## Key Features

- **Transaction management** — tracking income, expenses and balances, with filtering and pagination.
- **Financial analytics** — interactive charts and financial summaries using Chart.js.
- **Monthly budget limits** — category-based spending limits and budget progress tracking.
- **Subscription management** — recurring monthly and annual payments, financial calendar and subscription management.
- **User-specific categories** — individual categories and automatic creation of default categories upon registration.
- **AI-powered receipt scanning** — extraction of receipt information using Google Gemini and Pillow.
- **AI-powered financial recommendations** — personalised savings recommendations with database caching and a rule-based alternative.
- **Responsive interface** — mobile-friendly design with light and dark modes.

## Technology Stack

| Layer | Technologies |
|---|---|
| Backend | Python, Django 5.0.6 |
| Database | PostgreSQL, SQLite |
| Database integration | Psycopg, Django ORM |
| Frontend | Bootstrap 5.3, Bootstrap Icons, Chart.js 4.4 |
| AI and OCR | Google Gemini REST API, Pillow |
| Configuration | python-dotenv |
| Testing | Django TestCase, unittest.mock |
| Version control | Git, GitHub |

## Database Architecture

The application supports two relational database engines:

- **PostgreSQL** — the target database engine.
- **SQLite** — a lightweight alternative for local development and demonstration.

The database engine is selected through environment variables.

### Main Application Models

| Model | Purpose |
|---|---|
| Category | User-specific income and expense categories |
| Transaction | Financial transactions |
| BudgetLimit | Monthly spending limits |
| Subscription | Recurring payments |
| Receipt | Uploaded receipts and extracted information |
| CachedRecommendation | Cached AI-generated financial recommendations |

### Database Features

- Primary and foreign keys.
- Relational data modelling.
- CHECK and UNIQUE constraints.
- Database indexes.
- Django schema migrations.
- Environment-based database configuration.

### SQL Audit

The original SQLite database audit queries are available in:

[SQLite database audit queries](docs/database/audit_queries_sqlite.sql)

## Project Structure

```text
centus/
├── core/
│   ├── settings.py
│   ├── urls.py
│   ├── asgi.py
│   └── wsgi.py
├── finance/
│   ├── models.py
│   ├── views.py
│   ├── forms.py
│   ├── ai_service.py
│   ├── recommendations.py
│   ├── admin.py
│   ├── apps.py
│   ├── urls.py
│   ├── tests.py
│   └── migrations/
├── templates/
│   ├── base.html
│   ├── finance/
│   └── registration/
├── docs/
│   └── database/
│       └── audit_queries_sqlite.sql
├── .env.example
├── .gitignore
├── manage.py
└── requirements.txt
```

## Installation and Setup

### Requirements

- Python 3.13 (tested version)
- Git
- PostgreSQL (optional)
- Google Gemini API key (optional)

### 1. Clone the Repository

```bash
git clone https://github.com/hex-hexnn/centus.git
cd centus
git switch docs/portfolio
```

### 2. Create a Virtual Environment

**Windows (PowerShell):**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

**Linux / macOS:**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Configure Environment Variables

Copy the example configuration file.

**Windows (PowerShell):**

```powershell
Copy-Item .env.example .env
```

**Linux / macOS:**

```bash
cp .env.example .env
```

Generate a local Django secret key:

```bash
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

Place the generated value in the `SECRET_KEY` variable in your local `.env` file.

### 4. Select a Database Engine

#### SQLite — Recommended for a Quick Demo

Set the following variable in `.env`:

```dotenv
USE_POSTGRESQL=0
```

No additional database installation is required.

#### PostgreSQL

Install PostgreSQL and create a database and a dedicated database user with the necessary permissions.

Configure the connection in `.env`:

```dotenv
USE_POSTGRESQL=1
DB_NAME=centus
DB_USER=centus_app
DB_PASSWORD=your_local_password
DB_HOST=localhost
DB_PORT=5432
DB_CONN_MAX_AGE=60
```

Replace the example values with your local PostgreSQL configuration.

### 5. Apply Database Migrations

```bash
python manage.py migrate
```

### 6. Start the Application

```bash
python manage.py runserver
```

Open the application in your browser:

`http://127.0.0.1:8000/`

Register a new account to start using the application.

Optionally, create an administrator account:

```bash
python manage.py createsuperuser
```

## Environment Variables

| Variable | Description |
|---|---|
| `SECRET_KEY` | Django secret key |
| `DEBUG` | Development debug mode |
| `ALLOWED_HOSTS` | Allowed application hosts |
| `USE_POSTGRESQL` | Database engine selection |
| `DB_NAME` | PostgreSQL database name |
| `DB_USER` | PostgreSQL username |
| `DB_PASSWORD` | PostgreSQL password |
| `DB_HOST` | PostgreSQL server address |
| `DB_PORT` | PostgreSQL server port |
| `DB_CONN_MAX_AGE` | Database connection lifetime |
| `GEMINI_API_KEY` | Optional Google Gemini API key |
| `GEMINI_MODEL` | AI recommendation model |
| `GEMINI_OCR_MODEL` | Receipt scanning model |
| `GEMINI_USE_VERTEX` | Optional Vertex AI endpoint selection |

The core financial management features can be used without a Gemini API key. AI-powered receipt scanning requires API access, while financial recommendations support a rule-based alternative.

## Automated Tests

The existing test suite covers:

- Model validation.
- User-specific category validation.
- Budget limit validation.
- Subscription management.
- AI recommendation caching.
- Sensitive information masking.
- Receipt processing with mocked API responses.
- Application view rendering.

Run the tests using:

```bash
python manage.py check
python manage.py test --verbosity=2
```

When using PostgreSQL, the configured database user must have the necessary permissions to create a test database.

### Test Results

| Database Engine | Tests Passed | Result |
|---|---|---|
| SQLite | 10/10 | PASS |
| PostgreSQL 17 | 10/10 | PASS |

## Known Limitations

- Centus is an academic team project intended for local development and demonstration.
- Production deployment would require additional security configuration.
- Some business rules, including category ownership consistency, are enforced at the application level rather than fully at the database level.
- AI-powered features depend on external API availability.

## Project Information

**Project type:** Collaborative university project  
**University:** WSB Merito University  
**My role:** Data Expert  
**Primary focus:** SQL, relational databases and database integration