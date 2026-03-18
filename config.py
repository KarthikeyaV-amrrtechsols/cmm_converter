from pathlib import Path

# ── Paths ─────────────────────────────────────────────────────
BASE_DIR      = Path(__file__).parent
DATA_DIR      = BASE_DIR / "data"
FILES_DIR     = DATA_DIR / "files"
USERS_FILE    = DATA_DIR / "users.json"
LOGS_FILE     = DATA_DIR / "logs.json"
CMM_TMPL_DIR  = BASE_DIR / "cmm_templates"
CONVERTER     = BASE_DIR / "converter" / "convert_to_json_v3.py"

# ── Auth ──────────────────────────────────────────────────────
# Change these before deploying!
ADMIN_PASSWORD  = "admin123"
CLIENT_PASSWORD = "client123"
SECRET_KEY      = "cmm-secret-key-change-in-production-2024"
ALGORITHM       = "HS256"
TOKEN_EXPIRE_HOURS = 8

# ── Supported file extensions ─────────────────────────────────
SUPPORTED_EXTENSIONS = {".xls", ".xlsx", ".csv", ".pdf", ".txt", ".docx"}
