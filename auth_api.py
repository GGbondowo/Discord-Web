import os
import json
import urllib.parse
import urllib.request
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

CONFIG_DIR = os.environ.get("GUILD_CONFIG_DIR", "./guild_configs")
SYNC_SECRET = os.environ.get("WEB_CONFIG_SYNC_SECRET", "")
CLIENT_ID = os.environ.get("DISCORD_CLIENT_ID", "")
CLIENT_SECRET = os.environ.get("DISCORD_CLIENT_SECRET", "")
REDIRECT_URI = os.environ.get("DISCORD_REDIRECT_URI", "")

FRONTEND_HOME_URL = os.environ.get(
    "FRONTEND_HOME_URL", "https://ggbondowo.github.io/Discord-Web/"
).strip()
FRONTEND_SETTINGS_URL = os.environ.get(
    "FRONTEND_SETTINGS_URL",
    "https://ggbondowo.github.io/Discord-Web/welcome-leave-settings.html",
).strip()


def _safe_guild_id(guild_id: str) -> str:
    return "".join(ch for ch in str(guild_id) if ch.isdigit())


def _config_path(guild_id: str) -> str:
    safe_id = _safe_guild_id(guild_id)
    os.makedirs(CONFIG_DIR, exist_ok=True)
    return os.path.join(CONFIG_DIR, f"{safe_id}.json")


def _load_guild_config(guild_id: str) -> dict | None:
    path = _config_path(guild_id)
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else None
    except Exception:
        return None


def _save_guild_config(guild_id: str, payload: dict) -> dict:
    safe_id = _safe_guild_id(guild_id)
    normalized = dict(payload)
    normalized["guild_id"] = safe_id
    path = _config_path(safe_id)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(normalized, f, ensure_ascii=False, indent=2)
    return normalized


def _with_query(base_url: str, params: dict) -> str:
    parsed = urllib.parse.urlparse(base_url)
    existing = dict(urllib.parse.parse_qsl(parsed.query))
    for k, v in params.items():
        if v is not None:
            existing[k] = str(v)
    new_query = urllib.parse.urlencode(existing)
    return urllib.parse.urlunparse(parsed._replace(query=new_query))


def _exchange_code_for_token(code: str) -> tuple[bool, dict | str]:
    if not CLIENT_ID or not CLIENT_SECRET or not REDIRECT_URI:
        return False, "OAuth environment variables not configured"

    data = urllib.parse.urlencode({
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": REDIRECT_URI,
    }).encode("utf-8")

    req = urllib.request.Request(
        "https://discord.com/api/oauth2/token",
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            token_json = json.loads(resp.read().decode("utf-8"))
            if not isinstance(token_json, dict) or not token_json.get("access_token"):
                return False, "Missing access_token in response"
            return True, token_json
    except Exception as exc:
        return False, f"Token exchange failed: {exc}"


def _fetch_discord_user(access_token: str) -> dict | None:
    req = urllib.request.Request(
        "https://discord.com/api/users/@me",
        headers={"Authorization": f"Bearer {access_token}"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            user_data = json.loads(resp.read().decode("utf-8"))
            return user_data if isinstance(user_data, dict) else None
    except Exception:
        return None


def _handle_oauth_callback(code: str = "", error: str = ""):
    err = (error or "").strip()
    auth_code = (code or "").strip()

    if err or not auth_code:
        fail_url = _with_query(
            FRONTEND_HOME_URL,
            {"login_error": err or "missing_code"},
        )
        return RedirectResponse(url=fail_url, status_code=302)

    ok, result = _exchange_code_for_token(auth_code)
    if not ok or not isinstance(result, dict):
        fail_url = _with_query(
            FRONTEND_HOME_URL,
            {"login_error": "token_exchange_failed"},
        )
        return RedirectResponse(url=fail_url, status_code=302)

    access_token = result.get("access_token", "")
    user_info = _fetch_discord_user(access_token) if access_token else None
    user_id = (user_info or {}).get("id", "")
    username = (user_info or {}).get("username", "")

    success_url = _with_query(
        FRONTEND_SETTINGS_URL,
        {
            "auth": "success",
            "user_id": user_id or None,
            "username": username or None,
        },
    )
    return RedirectResponse(url=success_url, status_code=302)


@app.get("/")
def root_home():
    return JSONResponse({"status": "ok", "service": "discord-web-api"}, status_code=200)


@app.get("/health")
def health():
    return JSONResponse({"status": "ok"}, status_code=200)


@app.get("/api/me")
def api_me():
    return JSONResponse({"authenticated": False, "user": None}, status_code=200)


@app.get("/auth/discord/login")
def auth_discord_login():
    if not CLIENT_ID or not REDIRECT_URI:
        return RedirectResponse(
            url=_with_query(FRONTEND_HOME_URL, {"login_error": "oauth_not_configured"}),
            status_code=302,
        )
    params = urllib.parse.urlencode({
        "client_id": CLIENT_ID,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": "identify guilds",
    })
    return RedirectResponse(
        url=f"https://discord.com/api/oauth2/authorize?{params}",
        status_code=302,
    )


@app.get("/auth/discord/callback")
def auth_discord_callback(code: str = "", error: str = ""):
    return _handle_oauth_callback(code=code, error=error)


@app.get("/api/oauth/callback")
def api_oauth_callback(code: str = "", error: str = ""):
    return _handle_oauth_callback(code=code, error=error)


@app.api_route("/api/guilds/{guild_id}/config", methods=["GET", "POST", "PUT", "OPTIONS"])
async def guild_config_endpoint(guild_id: str, request: Request):
    if request.method == "OPTIONS":
        return Response(status_code=204)

    safe_id = _safe_guild_id(guild_id)
    if not safe_id:
        return JSONResponse({"error": "Invalid guild_id"}, status_code=400)

    if request.method == "GET":
        cfg = _load_guild_config(safe_id)
        if cfg is None:
            return JSONResponse({"error": "Guild config not found"}, status_code=404)
        return JSONResponse(cfg, status_code=200)

    try:
        body = await request.json()
    except Exception:
        body = None
    if not isinstance(body, dict):
        return JSONResponse({"error": "Invalid JSON payload"}, status_code=400)

    saved = _save_guild_config(safe_id, body)
    return JSONResponse({"ok": True, "guild_id": safe_id, "config": saved}, status_code=200)


if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", "5000"))
    uvicorn.run(app, host="0.0.0.0", port=port)
