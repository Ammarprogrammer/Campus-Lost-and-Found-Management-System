# Campus Lost and Found

A web app for students to report lost or found belongings, search campus
reports, and submit claims for found items. Administrators review claims and
manage reports.

**Live app:** <https://campus-lost-and-found-management-sy-tau.vercel.app/>

## Contents

- [Features](#features)
- [Technology](#technology)
- [Screenshots](#screenshots)
- [Project structure](#project-structure)
- [Requirements](#requirements)
- [Supabase setup](#supabase-setup)
- [Local setup](#local-setup)
- [Using the application](#using-the-application)
- [Running tests](#running-tests)
- [Security and data notes](#security-and-data-notes)
- [Troubleshooting](#troubleshooting)

## Features

### Student accounts

- Register with a name, roll number, email, and password.
- Log in and log out.
- Passwords are stored as hashes, not plaintext.
- A roll number and email can only be registered once.

### Item reports

- Report an item as **Lost** or **Found**.
- Add a title, category, campus location, date, description, and photo.
- The report date cannot be in the future.
- Photos must be JPG/JPEG or PNG and no larger than 2 MB.
- Search reports by title, description, or location.
- Filter by item type, category, location, and status.
- Students can edit or delete their own reports. Administrators can manage any
  report.

Categories: Electronics, ID Cards, Books, Keys, Bags, Clothing, Other.

Locations: Classroom, Lab, Library, Cafeteria, Parking, Ground, Other.

### Claims

- A student can submit written proof for an open found item.
- Students cannot claim their own report or submit a second claim for the same
  item.
- Proof must be 20–500 characters. It is shown to the claimant and
  administrators, not the item owner or other students.
- Administrators can approve or reject pending claims for open found items.
- Approving a claim rejects the other pending claims for that item and marks
  the item returned.
- Rejecting a claim changes only that claim's status; the item remains open.

### Responsive interface

- Responsive layouts for desktop, tablet, and phone.
- Phone navigation opens with a keyboard-accessible CSS checkbox menu.
- Phone home-page filters collapse into a native `<details>` disclosure.
- Reduced-motion preferences are respected.

## Screenshots

These screenshots were captured by the Playwright UI suite. More viewport
captures are available in [`screenshots/after/`](./screenshots/after/).

### Home page

![Home page at desktop width](./screenshots/after/home_1280.png)

![Home page at phone width](./screenshots/after/home_375.png)

### Report form

![Report form at desktop width](./screenshots/after/report_1280.png)

### Admin dashboard

![Admin dashboard at desktop width](./screenshots/after/admin_1280.png)

## Technology

- Python and Flask
- Supabase PostgreSQL and private Supabase Storage
- HTML, Jinja templates, and CSS
- Playwright for browser-based feature and responsive UI tests

## Project structure

| Path | Purpose |
|---|---|
| `app.py` | Flask routes, sessions, and application actions |
| `auth.py` | Login-required and admin-required helpers |
| `db.py` | Supabase database and photo-storage helpers |
| `validators.py` | Server-side validation rules |
| `schema.sql` | Database tables, constraints, indexes, and RLS setup |
| `templates/` | Jinja page templates and shared macros |
| `static/css/style.css` | Responsive styles and animations |
| `tests/` | Playwright feature and UI regression scripts |
| `screenshots/before/` | Screenshots preserved before the UI redesign |
| `screenshots/after/` | Screenshots from the responsive UI suite |
| `.env.example` | Environment-variable template; contains no real keys |

## Requirements

- Windows with PowerShell (commands below use PowerShell syntax)
- Python 3 and `pip`
- A Supabase project with PostgreSQL and Storage enabled
- Chromium for the Playwright tests

## Supabase setup

1. Create a Supabase project.
2. In the Supabase SQL Editor, run [`schema.sql`](./schema.sql).
3. In Supabase Storage, create a **private** bucket named `item-photos`.
   Do not make the bucket public; Flask creates short-lived signed photo URLs.
4. From the project settings, copy the project URL and the server-side service
   role key. Keep the service role key private and use it only in Flask.

The schema creates `users`, `items`, and `claims`, enables Row Level Security on
all three tables, and intentionally creates no public policies. The browser
does not connect directly to Supabase.

## Local setup

Open PowerShell in the project directory.

### 1. Create and activate a virtual environment

```powershell
py -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

If PowerShell activation is blocked, run the interpreter directly instead:

```powershell
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 2. Configure environment variables

Create a local `.env` file:

```powershell
Copy-Item .env.example .env
```

Edit `.env` and set at least:

```dotenv
SUPABASE_URL=https://your-project-ref.supabase.co
SUPABASE_SERVICE_KEY=your-server-side-service-role-key
FLASK_SECRET_KEY=replace-with-a-long-random-secret
```

Generate a random Flask secret in PowerShell, then copy the output into
`FLASK_SECRET_KEY`:

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
```

For browser tests, also set the `TEST_USER_EMAIL` and `TEST_USER_PASSWORD`
values in `.env`. Use dedicated test credentials and a development/test
Supabase project; see [Running tests](#running-tests).

The `.env` file is ignored by Git. Never commit it, paste its contents into an
issue, or expose the service role key in a template or browser.

### 3. Start the app

```powershell
python app.py
```

Open <http://127.0.0.1:5000>. The local server binds to `127.0.0.1`; its
default port is `5000`. Set `PORT` in the environment to use another port.
If the virtual environment is not activated, start it with:

```powershell
.\venv\Scripts\python.exe app.py
```

## Using the application

### Register and sign in

1. Open **Register** and enter your name, roll number, email, and password.
2. Open **Login** and sign in with that account.
3. Use **Logout** in the navigation menu when finished.

Registration requires a roll number in the format `YYYYF-CS-001` or
`YYYYS-CS-001` (the department code can be 2–8 letters). Passwords must have
at least 8 characters.

### Report and manage items

1. Choose **Report Item**.
2. Select Lost or Found and complete the required details.
3. Upload a JPG/JPEG or PNG image up to 2 MB and submit.
4. Use the home page search and filters to find reports.
5. Open **My Reports** to edit or delete your own reports.

The **My Reports** page also lists claims you have submitted, with their
current status and your proof.

### Review claims and manage reports as an administrator

`ADMIN_EMAIL` grants admin access to an already registered account whose email
matches that value. It does **not** create an account or set its password.

1. Register the account normally, if it does not already exist.
2. Set `ADMIN_EMAIL` in `.env` to that account's email.
3. Restart Flask and sign in to the existing account.
4. Open **Admin** in the navigation menu or visit
   <http://127.0.0.1:5000/admin>.
5. In **Claims**, review the proof and use **Approve** or **Reject** beside a
   pending claim. The **All Reports** section has report-management actions.

Alternatively, after registering, an administrator can persist the database
role from the Supabase SQL Editor:

```sql
update public.users
set is_admin = true
where email = 'admin@example.com';
```

Use the real registered account email in that query; do not put credentials in
the README. Log out and back in after changing the role.

## Running tests

The feature tests use Playwright in a visible Chromium browser. Playwright is
not listed in `requirements.txt`, so install it separately in the virtual
environment:

```powershell
python -m pip install playwright
python -m playwright install chromium
```

Each feature script starts its own Flask test server on port `5001`. Run the
scripts from the project directory:

```powershell
python tests/test_feature1.py
python tests/test_feature2.py
python tests/test_feature3.py
python tests/test_feature4.py
python tests/test_feature5.py
python tests/test_feature6.py
python tests/test_ui_redesign.py
```

The scripts cover authentication, report validation and ownership, search and
filters, claims, admin actions, and the responsive interface. The UI suite
checks pages at 1280px, 768px, and 375px and saves screenshots under
`screenshots/after/`. The feature scripts save their screenshots in
`screenshots/`.

**Test data warning:** these scripts create and remove test accounts, reports,
claims, and photos in the Supabase project configured in `.env`. They are not
read-only. Use a dedicated test project and test accounts only; do not run
them against production or personal data. Some scripts clean records associated
with the configured test accounts.

## Security and data notes

- Passwords are hashed with Werkzeug.
- Forms use server-side CSRF tokens and server-side validation.
- The private Storage bucket is accessed by Flask; signed photo URLs expire.
- Supabase service-role credentials belong only in the server-side `.env`.
- RLS is enabled on all application tables; no public RLS policies are added.
- Students can edit or delete only their own reports.
- Claim proof is restricted to the claimant and administrators.
- Deleting a report removes its claims and attempts to remove its stored photo.
- Do not use the development server as a public production deployment.

## Troubleshooting

### The app cannot connect to Supabase

- Check that `SUPABASE_URL` and `SUPABASE_SERVICE_KEY` are set correctly in
  `.env`.
- Confirm that `schema.sql` was run and that the private `item-photos` bucket
  exists.
- Restart Flask after editing `.env`. Missing Supabase settings cause database
  requests to fail; they do not create or configure a project automatically.

### Login says “Invalid email or password”

The email must already have an account in the connected Supabase project, and
the password must be the one chosen during registration. Setting `ADMIN_EMAIL`
only assigns admin access to a matching existing account; it does not register
one or change its password.

### The Admin link is missing or `/admin` denies access

Confirm that the signed-in account email matches `ADMIN_EMAIL`, or that its
`users.is_admin` value is `true`. Restart Flask and log out and back in after
changing admin configuration.

### Photos are missing

Confirm that `item-photos` exists and is private, the service role key is
correct, and the stored photo is a JPG/JPEG or PNG no larger than 2 MB.
