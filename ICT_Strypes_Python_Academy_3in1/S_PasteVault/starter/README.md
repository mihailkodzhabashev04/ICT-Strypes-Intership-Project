# PasteVault

PasteVault is a Django REST API for sharing text pastes with visibility controls,
expiration, comments, audit history, and daily activity reports.

## Requirements

- Python 3.12+
- PostgreSQL
- A PostgreSQL database named `pastevault_exam`

## Setup

Run these commands from the repository root in PowerShell:

```powershell
cd starter
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` and set your local Django secret key and PostgreSQL credentials.
Do not commit `.env` or use the example values in production.

Apply the migrations:

```powershell
python manage.py migrate
```

## Run the API

```powershell
python manage.py runserver 8000
```

The health endpoint is `http://127.0.0.1:8000/health`. The root URL `/` is not
an API endpoint.

## Authentication

The API uses Django REST Framework Token authentication. Register, then log in
to receive a token. Send it on authenticated requests as:

```http
Authorization: Token <your_token>
```

Register:

```powershell
curl.exe -i -X POST http://127.0.0.1:8000/api/v1/auth/register `
  -H "Content-Type: application/json" `
  -d '{\"username\":\"dana\",\"email\":\"dana@example.test\",\"password\":\"Password123!\"}'
```

Log in:

```powershell
curl.exe -i -X POST http://127.0.0.1:8000/api/v1/auth/login `
  -H "Content-Type: application/json" `
  -d '{\"username\":\"dana\",\"password\":\"Password123!\"}'
```

The login response contains a token, for example:

```json
{"token":"<your_token>","token_type":"Token"}
```

Use the returned token in the examples below.

## Paste endpoints

All endpoints are JSON and do not require a trailing slash.

Errors use `{"code": "ERROR_CODE", "detail": "Explanation"}`. Validation
errors include field names and messages in `detail`.

Create a paste (authenticated):

```powershell
curl.exe -i -X POST http://127.0.0.1:8000/api/v1/pastes `
  -H "Authorization: Token <your_token>" `
  -H "Content-Type: application/json" `
  -d '{\"title\":\"API notes\",\"content\":\"Use clear HTTP status codes.\",\"visibility\":\"UNLISTED\",\"expires_at\":null}'
```

List public, non-expired pastes:

```powershell
curl.exe -i "http://127.0.0.1:8000/api/v1/pastes?page=1&page_size=20"
```

Search titles case-insensitively:

```powershell
curl.exe -i "http://127.0.0.1:8000/api/v1/pastes?q=api&page=1&page_size=20"
```

List your own non-expired pastes of all visibility types:

```powershell
curl.exe -i "http://127.0.0.1:8000/api/v1/pastes?mine=true" `
  -H "Authorization: Token <your_token>"
```

Read, update, or delete one paste (replace `<paste_id>` with its UUID):

```powershell
curl.exe -i http://127.0.0.1:8000/api/v1/pastes/<paste_id>
```

```powershell
curl.exe -i -X PATCH http://127.0.0.1:8000/api/v1/pastes/<paste_id> `
  -H "Authorization: Token <your_token>" `
  -H "Content-Type: application/json" `
  -d '{\"title\":\"Updated title\"}'
```

```powershell
curl.exe -i -X DELETE http://127.0.0.1:8000/api/v1/pastes/<paste_id> `
  -H "Authorization: Token <your_token>"
```

Visibility rules:

- `PUBLIC` pastes appear in the public list and can be read by anyone.
- `UNLISTED` pastes do not appear in the public list but can be read by UUID.
- `PRIVATE` pastes can be read only by their author; others receive `404`.
- Expired pastes cannot be read, listed, or commented on. Their authors may still
  delete them.
- Expiration values must be future ISO 8601 datetimes with an explicit timezone.

List results include a count, page number, and paste summaries; they do not
include paste content. Pagination uses `page` (minimum 1) and `page_size`
(1–50).

## Comments

Read comments on a paste:

```powershell
curl.exe -i http://127.0.0.1:8000/api/v1/pastes/<paste_id>/comments
```

Add a comment (authenticated and allowed to read the paste):

```powershell
curl.exe -i -X POST http://127.0.0.1:8000/api/v1/pastes/<paste_id>/comments `
  -H "Authorization: Token <your_token>" `
  -H "Content-Type: application/json" `
  -d '{\"body\":\"Thanks for sharing.\"}'
```

Delete a comment as its author or the paste author:

```powershell
curl.exe -i -X DELETE http://127.0.0.1:8000/api/v1/comments/<comment_id> `
  -H "Authorization: Token <your_token>"
```

Comment creation metadata is retained after comment deletion so daily activity
counts remain available.

## Daily activity

The authenticated user's report accepts an inclusive UTC date range of at most
31 days:

```powershell
curl.exe -i "http://127.0.0.1:8000/api/v1/analytics/daily?from=2026-11-01&to=2026-11-03" `
  -H "Authorization: Token <your_token>"
```

The response includes every day in the range, including dates with zero
activity. Counts are aggregated in the database. Paste creation history is
counted from audit events, which remain after paste deletion.

## Demo data (optional)

For local testing only:

```powershell
python manage.py seed_pastevault_demo
```

The command creates demo accounts and sample pastes. Do not use its demo
credentials in production. Newly created demo pastes receive creation audit
events; rerunning the command does not create duplicates or backfill events for
previously existing pastes.

## Tests

Run the test suite from the `starter` directory:

```powershell
python -m pytest -q
```

The database-sensitive tests require PostgreSQL.
