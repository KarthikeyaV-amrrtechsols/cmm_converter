"""
CMM Report Converter  —  Web App
FastAPI + Jinja2 | Roles: admin / client
"""
import sys, json, shutil, subprocess
from pathlib import Path
from datetime import datetime

from fastapi import (
    FastAPI, Request, Form, UploadFile, File,
    HTTPException, Depends, status
)
from fastapi.responses import (
    HTMLResponse, RedirectResponse, FileResponse, JSONResponse
)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from config import (
    ADMIN_PASSWORD, CLIENT_PASSWORD, CONVERTER,
    CMM_TMPL_DIR, SUPPORTED_EXTENSIONS
)
from auth   import create_token, get_current_user, COOKIE_NAME
from storage import (
    load_users, create_user, delete_user, toggle_user, get_user,
    user_dir, list_user_files, list_all_files,
    load_logs, append_log, clear_logs,
    register_upload, mark_converted, delete_file_record
)

# ── app setup ─────────────────────────────────────────────────────────
app = FastAPI(title="CMM Converter")
BASE = Path(__file__).parent

app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")
tmpl = Jinja2Templates(directory=BASE / "templates")

# ── helpers ───────────────────────────────────────────────────────────
def flash(response, msg: str, kind: str = "info"):
    response.set_cookie("flash_msg",  msg,  max_age=5, httponly=False)
    response.set_cookie("flash_kind", kind, max_age=5, httponly=False)

def get_flash(request: Request) -> tuple[str, str]:
    return (request.cookies.get("flash_msg", ""),
            request.cookies.get("flash_kind", "info"))

def require_role(request: Request, role: str):
    user = get_current_user(request)
    if not user:
        raise HTTPException(303, headers={"Location": "/login"})
    if user["role"] != role:
        raise HTTPException(403, detail="Access denied")
    return user

def run_converter(src: Path, out_dir: Path) -> tuple[bool, str]:
    """Run convert_to_json_v3.py as subprocess, return (success, message)."""
    # tell converter where templates are
    import os
    env = {**os.environ,
           "PYTHONIOENCODING": "utf-8",
           "CMM_TMPL_DIR": str(CMM_TMPL_DIR)}
    try:
        res = subprocess.run(
            [sys.executable, str(CONVERTER),
             "--outdir", str(out_dir), str(src)],
            capture_output=True, text=True, timeout=60,
            encoding="utf-8", errors="replace", env=env
        )
        if res.returncode == 0 and "[OK]" in res.stdout:
            return True, res.stdout.strip()
        return False, (res.stderr or res.stdout or "Unknown error").strip()
    except subprocess.TimeoutExpired:
        return False, "Conversion timed out"
    except Exception as e:
        return False, str(e)

def cmm_template_list() -> list[dict]:
    out = []
    for p in sorted(CMM_TMPL_DIR.glob("*.json")):
        try:
            t = json.loads(p.read_text(encoding="utf-8"))
            t["_filename"] = p.name
            out.append(t)
        except Exception:
            pass
    return out

def ctx(request: Request, **kwargs) -> dict:
    """Base template context."""
    user  = get_current_user(request)
    msg, kind = get_flash(request)
    return {"request": request, "user": user,
            "flash_msg": msg, "flash_kind": kind, **kwargs}


# ═══════════════════════════════════════════════════════════════════════
# AUTH
# ═══════════════════════════════════════════════════════════════════════

@app.get("/", response_class=HTMLResponse)
async def root(request: Request):
    user = get_current_user(request)
    if user:
        return RedirectResponse(f"/{user['role']}/dashboard", 303)
    return RedirectResponse("/login", 303)

@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    user = get_current_user(request)
    if user:
        return RedirectResponse(f"/{user['role']}/dashboard", 303)
    return tmpl.TemplateResponse("login.html", ctx(request))

@app.post("/login")
async def login(request: Request,
                username: str = Form(...),
                password: str = Form(...)):
    # determine role from password
    if password == ADMIN_PASSWORD:
        role = "admin"
    elif password == CLIENT_PASSWORD:
        role = "client"
    else:
        r = tmpl.TemplateResponse("login.html",
            ctx(request, error="Invalid username or password"))
        return r

    # auto-create user account on first login
    create_user(username, role)
    u = get_user(username)
    if u and not u.get("active", True):
        r = tmpl.TemplateResponse("login.html",
            ctx(request, error="Your account has been disabled."))
        return r

    token = create_token(username, role)
    append_log(username, "login", f"role={role}")

    response = RedirectResponse(f"/{role}/dashboard", 303)
    response.set_cookie(COOKIE_NAME, token, httponly=True, samesite="lax")
    return response

@app.get("/logout")
async def logout(request: Request):
    user = get_current_user(request)
    if user:
        append_log(user["sub"], "logout")
    r = RedirectResponse("/login", 303)
    r.delete_cookie(COOKIE_NAME)
    return r


# ═══════════════════════════════════════════════════════════════════════
# CLIENT ROUTES
# ═══════════════════════════════════════════════════════════════════════

@app.get("/client/dashboard", response_class=HTMLResponse)
async def client_dashboard(request: Request):
    user = require_role(request, "client")
    files = list_user_files(user["sub"])
    return tmpl.TemplateResponse("client/dashboard.html",
        ctx(request, files=files,
            total=len(files),
            converted=sum(1 for f in files if f["converted"])))

@app.post("/client/upload")
async def client_upload(request: Request,
                        file: UploadFile = File(...)):
    user = require_role(request, "client")
    uname = user["sub"]

    ext = Path(file.filename).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        r = RedirectResponse("/client/dashboard", 303)
        flash(r, f"Unsupported file type: {ext}", "error")
        return r

    # save upload
    upload_path = user_dir(uname, "uploads") / file.filename
    file_bytes  = await file.read()
    upload_path.write_bytes(file_bytes)
    register_upload(uname, file.filename, len(file_bytes))
    append_log(uname, "upload", file.filename)

    # auto-convert
    out_dir = user_dir(uname, "outputs")
    ok, msg = run_converter(upload_path, out_dir)

    r = RedirectResponse("/client/dashboard", 303)
    if ok:
        jp = out_dir / (upload_path.stem + ".json")
        json_size = jp.stat().st_size if jp.exists() else 0
        mark_converted(uname, file.filename, jp.name, json_size)
        append_log(uname, "convert_ok", file.filename)
        flash(r, f"{file.filename} converted successfully.", "success")
    else:
        append_log(uname, "convert_fail", f"{file.filename}: {msg[:100]}")
        flash(r, f"Conversion failed: {msg[:120]}", "error")
    return r

@app.get("/client/view/{filename}", response_class=HTMLResponse)
async def client_view(request: Request, filename: str):
    user  = require_role(request, "client")
    uname = user["sub"]
    jp    = user_dir(uname, "outputs") / filename
    if not jp.exists() or jp.suffix != ".json":
        raise HTTPException(404, "File not found")
    data = json.loads(jp.read_text(encoding="utf-8"))
    return tmpl.TemplateResponse("client/viewer.html",
        ctx(request, filename=filename,
            data=data, raw=json.dumps(data, indent=2, default=str)))

@app.get("/client/download/{filename}")
async def client_download(request: Request, filename: str):
    user  = require_role(request, "client")
    uname = user["sub"]
    jp    = user_dir(uname, "outputs") / filename
    if not jp.exists():
        raise HTTPException(404)
    append_log(uname, "download", filename)
    return FileResponse(jp, filename=filename,
                        media_type="application/json")

@app.post("/client/delete/{filename}")
async def client_delete(request: Request, filename: str):
    user  = require_role(request, "client")
    uname = user["sub"]
    up    = user_dir(uname, "uploads") / filename
    jp    = user_dir(uname, "outputs") / (Path(filename).stem + ".json")
    for f in (up, jp):
        if f.exists():
            f.unlink()
    delete_file_record(uname, filename)
    append_log(uname, "delete", filename)
    r = RedirectResponse("/client/dashboard", 303)
    flash(r, f"{filename} deleted.", "info")
    return r


# ═══════════════════════════════════════════════════════════════════════
# ADMIN ROUTES
# ═══════════════════════════════════════════════════════════════════════

@app.get("/admin/dashboard", response_class=HTMLResponse)
async def admin_dashboard(request: Request):
    user  = require_role(request, "admin")
    users = load_users()
    files = list_all_files()
    logs  = load_logs()[:20]
    return tmpl.TemplateResponse("admin/dashboard.html",
        ctx(request,
            total_users=len(users),
            total_files=len(files),
            converted=sum(1 for f in files if f["converted"]),
            templates=len(cmm_template_list()),
            recent_logs=logs))

# ── Users ──────────────────────────────────────────────────────────────
@app.get("/admin/users", response_class=HTMLResponse)
async def admin_users(request: Request):
    require_role(request, "admin")
    users = load_users()
    return tmpl.TemplateResponse("admin/users.html",
        ctx(request, users=users))

@app.post("/admin/users/create")
async def admin_create_user(request: Request,
                             username: str = Form(...),
                             role: str = Form("client")):
    require_role(request, "admin")
    ok = create_user(username, role)
    r  = RedirectResponse("/admin/users", 303)
    flash(r, f"User '{username}' created." if ok
          else f"Username '{username}' already exists.", "success" if ok else "error")
    append_log("admin", "create_user", f"{username} role={role}")
    return r

@app.post("/admin/users/delete/{username}")
async def admin_delete_user(request: Request, username: str):
    require_role(request, "admin")
    delete_user(username)
    append_log("admin", "delete_user", username)
    r = RedirectResponse("/admin/users", 303)
    flash(r, f"User '{username}' deleted.", "info")
    return r

@app.post("/admin/users/toggle/{username}")
async def admin_toggle_user(request: Request, username: str):
    require_role(request, "admin")
    state = toggle_user(username)
    append_log("admin", "toggle_user", f"{username} active={state}")
    return RedirectResponse("/admin/users", 303)

# ── Files ──────────────────────────────────────────────────────────────
@app.get("/admin/files", response_class=HTMLResponse)
async def admin_files(request: Request):
    require_role(request, "admin")
    files = list_all_files()
    return tmpl.TemplateResponse("admin/files.html",
        ctx(request, files=files))

@app.get("/admin/view/{username}/{filename}", response_class=HTMLResponse)
async def admin_view(request: Request, username: str, filename: str):
    require_role(request, "admin")
    jp = user_dir(username, "outputs") / filename
    if not jp.exists():
        raise HTTPException(404)
    data = json.loads(jp.read_text(encoding="utf-8"))
    return tmpl.TemplateResponse("client/viewer.html",
        ctx(request, filename=filename,
            data=data, raw=json.dumps(data, indent=2, default=str),
            back_url="/admin/files"))

@app.get("/admin/download/{username}/{filename}")
async def admin_download(request: Request, username: str, filename: str):
    require_role(request, "admin")
    jp = user_dir(username, "outputs") / filename
    if not jp.exists():
        raise HTTPException(404)
    append_log("admin", "download", f"{username}/{filename}")
    return FileResponse(jp, filename=filename, media_type="application/json")

@app.post("/admin/reconvert/{username}/{filename}")
async def admin_reconvert(request: Request, username: str, filename: str):
    require_role(request, "admin")
    up  = user_dir(username, "uploads") / filename
    out = user_dir(username, "outputs")
    if not up.exists():
        raise HTTPException(404)
    ok, msg = run_converter(up, out)
    if ok:
        jp = out / (Path(filename).stem + ".json")
        json_size = jp.stat().st_size if jp.exists() else 0
        mark_converted(username, filename, jp.name, json_size)
    append_log("admin", "reconvert", f"{username}/{filename} ok={ok}")
    r = RedirectResponse("/admin/files", 303)
    flash(r, f"Reconverted: {filename}" if ok else f"Failed: {msg[:100]}",
          "success" if ok else "error")
    return r

# ── CMM Templates ──────────────────────────────────────────────────────
@app.get("/admin/templates", response_class=HTMLResponse)
async def admin_templates(request: Request):
    require_role(request, "admin")
    return tmpl.TemplateResponse("admin/templates.html",
        ctx(request, templates=cmm_template_list()))

@app.post("/admin/templates/upload")
async def admin_upload_template(request: Request,
                                 file: UploadFile = File(...)):
    require_role(request, "admin")
    if not file.filename.endswith(".json"):
        r = RedirectResponse("/admin/templates", 303)
        flash(r, "Only .json files are accepted.", "error")
        return r
    content = await file.read()
    try:
        obj = json.loads(content)
        tid = obj.get("template_id", "").strip()
        if not tid:
            raise ValueError("template_id missing")
    except Exception as e:
        r = RedirectResponse("/admin/templates", 303)
        flash(r, f"Invalid template JSON: {e}", "error")
        return r

    import re
    safe = re.sub(r"[^\w\-]", "_", tid)
    dest = CMM_TMPL_DIR / f"{safe}.json"
    dest.write_bytes(content)
    append_log("admin", "add_template", tid)
    r = RedirectResponse("/admin/templates", 303)
    flash(r, f"Template '{tid}' added.", "success")
    return r

@app.post("/admin/templates/delete/{filename}")
async def admin_delete_template(request: Request, filename: str):
    require_role(request, "admin")
    p = CMM_TMPL_DIR / filename
    if p.exists():
        p.unlink()
        append_log("admin", "delete_template", filename)
    r = RedirectResponse("/admin/templates", 303)
    flash(r, f"Template '{filename}' deleted.", "info")
    return r

@app.get("/admin/templates/download/{filename}")
async def admin_download_template(request: Request, filename: str):
    require_role(request, "admin")
    p = CMM_TMPL_DIR / filename
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p, filename=filename, media_type="application/json")

# ── Logs ───────────────────────────────────────────────────────────────
@app.get("/admin/logs", response_class=HTMLResponse)
async def admin_logs(request: Request):
    require_role(request, "admin")
    logs = load_logs()
    return tmpl.TemplateResponse("admin/logs.html",
        ctx(request, logs=logs))

@app.get("/admin/logs/clear", response_class=HTMLResponse)
async def admin_clear_logs(request: Request):
    require_role(request, "admin")
    clear_logs()
    append_log("admin", "clear_logs")
    r = RedirectResponse("/admin/logs", 303)
    flash(r, "Logs cleared.", "info")
    return r


# ── run ───────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
