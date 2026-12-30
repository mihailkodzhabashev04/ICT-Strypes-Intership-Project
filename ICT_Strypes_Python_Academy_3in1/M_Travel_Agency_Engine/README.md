# Travel Agency Engine

Django REST API for the supplied Travel Agency frontend, with PostgreSQL-backed
reservations and an exact directed-route optimizer. The frontend in
`reference/frontend.zip` is supplied as-is; its Vite proxy forwards requests to
the backend on port 8080.

## Requirements

- Python 3.12 or newer
- PostgreSQL
- Node.js and npm (only when running the frontend)

## Backend setup (Windows PowerShell)

Create the database `travel_exam` if it does not already exist. For example,
from a shell with PostgreSQL command-line tools on `PATH`:

```powershell
createdb -U postgres travel_exam
```

Then configure and run Django:

```powershell
Set-Location starter
python --version # Confirm Python 3.12 or newer
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt

$env:DJANGO_SECRET_KEY = python -c "import secrets; print(secrets.token_urlsafe(50))"
$env:DJANGO_DEBUG = "1"
$env:POSTGRES_DB = "travel_exam"
$env:POSTGRES_USER = "postgres"
$env:POSTGRES_PASSWORD = ""
$env:POSTGRES_HOST = "127.0.0.1"
$env:POSTGRES_PORT = "5432"

python manage.py migrate
python manage.py import_sample_data
python manage.py runserver 8080
```

`starter/.env.example` lists the supported environment variables; Django does
not load that file automatically. The development server uses a generated,
process-local secret if `DJANGO_SECRET_KEY` is unset. Configure a stable secret,
`DJANGO_DEBUG=0`, and the appropriate comma-separated `DJANGO_ALLOWED_HOSTS`
for any persistent deployment. Do not reuse an example secret.

Reservation requests may include the optional `peopleCount` integer (minimum
1). Omitting it reserves one place for compatibility with existing API
clients. Free capacity is reduced by the number of people in the reservation,
and edits/moves check capacity using the updated party size.
Holiday duration must be an integer of at least one day; the API and database
reject zero or negative values. The provided frontend remains unchanged, so
group sizes are supplied by API clients through `peopleCount`.

The sample-data import reads `data/sample_locations.csv` and
`data/transfer_costs.csv`. It is repeatable when existing values match and
aborts rather than overwriting conflicting records.

## Run the unchanged frontend

In a second PowerShell terminal, while Django is running:

```powershell
Set-Location reference\frontend_extracted\Travel_Agency
npm install
npm run dev
```

Open `http://localhost:5173`. Vite proxies `/travel-agency/...` to Django on
`http://localhost:8080`.

For a browser smoke test, create a location on **Locations**, create a
holiday on **Holidays**, reserve it through **Make a reservation**, then find,
edit, and delete that reservation on **Find a reservation**. The unchanged
frontend creates one-person reservations. To exercise a group reservation,
send `peopleCount` in the `POST /reservations` JSON body; for example:

```json
{
  "contactName": "Group Customer",
  "phoneNumber": "+359888123456",
  "peopleCount": 3,
  "holiday": 1
}
```

The holiday's `freeSlots` decreases by 3. Once the reservation is removed,
delete the test holiday and location.

## Verification

Run the API and PostgreSQL concurrency tests from `starter`:

```powershell
.\.venv\Scripts\Activate.ps1
python -m pytest
python manage.py check
python manage.py makemigrations --check --dry-run
```

The concurrency tests require PostgreSQL and use separate database connections;
SQLite is not a valid concurrency check. The lightweight Location contract
probe uses only the Python standard library:

```powershell
python client\contract_probe.py
```

## Reservation concurrency

Creating a reservation starts a database transaction, locks the target Holiday
row with `SELECT ... FOR UPDATE`, checks that enough places remain for
`peopleCount`, and inserts only when capacity is available. Competing requests
therefore serialize on that row. Reservation updates lock the reservation
first, then lock the source and destination Holiday rows in ascending
primary-key order. The deterministic Holiday lock order prevents
opposite-direction moves from deadlocking. Deletion also locks the reservation
and its Holiday in a transaction, so a deleted reservation cannot free
capacity more than once.

## Route optimizer

`POST /routes/optimize` minimizes the sum of directed transfer costs while
visiting each requested destination exactly once. A memoized dynamic program
uses `(current location, remaining destinations)` as its state and compares
`(total cost, destination sequence)` to make equal-cost results deterministic.
For `n` destinations, the worst-case time complexity is `O(n^2 * 2^n)` and the
memoization space complexity is `O(n * 2^n)`. The API limits `n` to 10.

The original CRUD endpoints retain their documented body IDs, response shapes,
array list responses, and HTTP 200 success statuses. Route optimization is
available independently at `/routes/optimize`.
