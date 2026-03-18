# CMM Report Converter — Web App

A FastAPI web application that converts CMM inspection reports to JSON.
Format-agnostic, multi-user, with separate admin and client roles.

## Database

Uses **SQLite** — stored at `data/cmm.db`. Zero config, ships with Python.
Tables: `users`, `files`, `logs`. WAL mode enabled for safe concurrent writes.

## Quick Start

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Run the server
python main.py

# 3. Open in browser
http://localhost:8000
```

## Login

| Role   | Password (default) | What they see            |
|--------|--------------------|--------------------------|
| Admin  | `admin123`         | All users, all files, templates, logs |
| Client | `client123`        | Only their own files     |

Use **any username** with the shared role password.
The account is created automatically on first login.

**Change passwords** in `config.py` before deploying:
```python
ADMIN_PASSWORD  = "your-strong-admin-password"
CLIENT_PASSWORD = "your-strong-client-password"
SECRET_KEY      = "your-random-secret-key"
```

## Features

### Client
- Upload CMM report files (XLS, XLSX, CSV, PDF, TXT, DOCX)
- Files are auto-converted to JSON immediately on upload
- View JSON with syntax highlighting and measurement table
- Manual download — files are never auto-downloaded
- Only sees their own files — completely isolated from other users

### Admin
- Dashboard with system-wide stats and recent activity
- **Users** — create, disable, or delete user accounts
- **All Files** — browse every upload across all users, view and download any JSON, trigger re-conversion
- **CMM Templates** — upload new templates, delete old ones, download for backup
- **Activity Logs** — full audit trail of every upload, conversion, download and login

## Project Structure

```
cmm_web/
├── main.py                  ← FastAPI routes
├── auth.py                  ← JWT auth
├── config.py                ← passwords & settings
├── storage.py               ← users, files, logs helpers
├── converter/
│   └── convert_to_json_v3.py
├── cmm_templates/           ← 6 built-in CMM templates
├── templates/               ← Jinja2 HTML
│   ├── base.html
│   ├── login.html
│   ├── client/
│   └── admin/
├── static/
│   ├── css/style.css
│   └── js/app.js
├── data/                    ← created at runtime
│   ├── users.json
│   ├── logs.json
│   └── files/{username}/uploads|outputs/
└── requirements.txt
```

## Adding a New CMM Template

1. Log in as admin → **CMM Templates** → **Add Template**
2. Upload a `.json` file with at minimum:
   ```json
   {
     "template_id": "my_new_template",
     "description": "My CMM machine report format",
     "detection": {
       "method": "keyword",
       "keyword": "Unique text from the report header",
       "search_lines": 10
     }
   }
   ```
3. The template is immediately available for all future conversions.

## PASS / FAIL Logic

Each measurement record gets a `status` field:
- **PASS** — deviation is within `lower_tol` to `upper_tol`
- **FAIL** — deviation is outside tolerance band
- **INFO** — tolerance values are missing, cannot judge
