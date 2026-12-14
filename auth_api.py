import os
import json
import hmac
import base64
import hashlib
import urllib.parse
import urllib.request
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://ggbondowo.github.io",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

CONFIG_DIR = os.environ.get("GUILD_CONFIG_DIR", "./guild_configs")
CLIENT_ID = os.environ.get("DISCORD_CLIENT_ID", "").strip()
CLIENT_SECRET = os.environ.get("DISCORD_CLIENT_SECRET", "").strip()
REDIRECT_URI = os.environ.get("DISCORD_REDIRECT_URI", "").strip()
BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
SESSION_SECRET = os.environ.get("SESSION_SECRET", "shiro-bot-default-secret-change-me").strip()
COOKIE_NAME = "shiro_session"

FRONTEND_HOME_URL = os.environ.get(
    "FRONTEND_URL",
    os.environ.get("FRONTEND_HOME_URL", "https://ggbondowo.github.io/Discord-Web/"),
).strip()
if not FRONTEND_HOME_URL.endswith("/"):
    FRONTEND_HOME_URL_BASE = FRONTEND_HOME_URL
else:
    FRONTEND_HOME_URL_BASE = FRONTEND_HOME_URL

FRONTEND_SETTINGS_URL = os.environ.get(
    "FRONTEND_SETTINGS_URL",
    f"{FRONTEND_HOME_URL_BASE.rstrip('/')}/welcome-leave-settings.html",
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


def _sign_session(payload_obj: dict) -> str:
    raw = json.dumps(payload_obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii")
    sig = hmac.new(SESSION_SECRET.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def _verify_session(token: str | None) -> dict | None:
    if not token or "." not in token:
        return None
    b64, sig = token.rsplit(".", 1)
    expected = hmac.new(SESSION_SECRET.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        padded = b64 + "=" * (-len(b64) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _http_get_json(url: str, headers: dict) -> tuple[int, dict | list | None]:
    req_headers = dict(headers)
    req_headers.setdefault("User-Agent", "DiscordBot (https://discord-web-ag31.onrender.com, 1.0)")
    req = urllib.request.Request(url, headers=req_headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            status = resp.getcode() or 200
            raw_text = resp.read().decode("utf-8")
            try:
                body = json.loads(raw_text)
            except Exception as parse_err:
                print(f"[HTTP GET JSON Parse Error] url={url} status={status} err={parse_err} raw={raw_text[:300]}", flush=True)
                return status, None
            return status, body
    except urllib.error.HTTPError as exc:
        raw_err = ""
        try:
            raw_err = exc.read().decode("utf-8")
            err_body = json.loads(raw_err)
        except Exception:
            err_body = raw_err[:300]
        print(f"[HTTP GET HTTPError] url={url} status={exc.code} body={err_body}", flush=True)
        return exc.code, err_body if isinstance(err_body, (dict, list)) else None
    except Exception as exc:
        print(f"[HTTP GET Exception] url={url} err={exc}", flush=True)
        return 502, None


def _http_post_form_json(url: str, form_fields: dict) -> tuple[int, dict | str]:
    data = urllib.parse.urlencode(form_fields).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "ShiroBotAuth/1.0 (+https://discord-web-ag31.onrender.com)",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            status = resp.getcode() or 200
            raw = resp.read().decode("utf-8")
            try:
                return status, json.loads(raw)
            except Exception:
                return status, raw
    except urllib.error.HTTPError as exc:
        try:
            raw_err = exc.read().decode("utf-8")
            try:
                return exc.code, json.loads(raw_err)
            except Exception:
                return exc.code, raw_err
        except Exception:
            return exc.code, str(exc)
    except Exception as exc:
        return 502, str(exc)


def _http_post_json(url: str, headers: dict, payload: dict) -> tuple[int, dict | str]:
    req_headers = dict(headers)
    req_headers["Content-Type"] = "application/json"
    req_headers.setdefault("User-Agent", "ShiroBotAuth/1.0 (+https://discord-web-ag31.onrender.com)")
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=req_headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            status = resp.getcode() or 200
            raw = resp.read().decode("utf-8")
            try:
                return status, json.loads(raw)
            except Exception:
                return status, raw
    except urllib.error.HTTPError as exc:
        try:
            raw_err = exc.read().decode("utf-8")
            try:
                return exc.code, json.loads(raw_err)
            except Exception:
                return exc.code, raw_err
        except Exception:
            return exc.code, str(exc)
    except Exception as exc:
        return 502, str(exc)


def _exchange_code_for_token(code: str) -> tuple[bool, dict | str]:
    if not CLIENT_ID or not CLIENT_SECRET or not REDIRECT_URI:
        print(f"[OAuth Config Missing] has_id={bool(CLIENT_ID)} has_secret={bool(CLIENT_SECRET)} has_redirect={bool(REDIRECT_URI)}", flush=True)
        return False, "oauth_env_missing"

    status, body = _http_post_form_json(
        "https://discord.com/api/oauth2/token",
        {
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
        },
    )
    if status != 200 or not isinstance(body, dict) or not body.get("access_token"):
        err_code = body.get("error") if isinstance(body, dict) else "bad_response"
        print(f"[OAuth Token Exchange Failed] status={status} err={err_code} body={body} redirect_uri={REDIRECT_URI}", flush=True)
        return False, f"status_{status}_{err_code}"
    return True, body


def _fetch_user_and_guilds(access_token: str) -> tuple[dict | None, list]:
    _, user_raw = _http_get_json(
        "https://discord.com/api/users/@me",
        {"Authorization": f"Bearer {access_token}"},
    )
    user_info = None
    if isinstance(user_raw, dict) and user_raw.get("id"):
        uid = str(user_raw["id"])
        avatar = user_raw.get("avatar")
        avatar_url = (
            f"https://cdn.discordapp.com/avatars/{uid}/{avatar}.png?size=128"
            if avatar
            else ""
        )
        user_info = {
            "id": uid,
            "username": user_raw.get("username", ""),
            "global_name": user_raw.get("global_name") or user_raw.get("username") or "",
            "avatar_url": avatar_url,
        }

    _, guilds_raw = _http_get_json(
        "https://discord.com/api/users/@me/guilds",
        {"Authorization": f"Bearer {access_token}"},
    )

    bot_guild_ids = set()
    if BOT_TOKEN:
        b_status, bot_guilds_raw = _http_get_json(
            "https://discord.com/api/users/@me/guilds",
            {"Authorization": f"Bot {BOT_TOKEN}"},
        )
        if b_status == 200 and isinstance(bot_guilds_raw, list):
            for bg in bot_guilds_raw:
                if isinstance(bg, dict) and bg.get("id"):
                    bot_guild_ids.add(str(bg["id"]))

    managed_guilds = []
    if isinstance(guilds_raw, list):
        for g in guilds_raw:
            if not isinstance(g, dict) or not g.get("id"):
                continue
            gid = str(g["id"])
            try:
                perms = int(g.get("permissions", 0))
            except Exception:
                perms = 0
            is_owner = bool(g.get("owner"))
            has_manage = is_owner or bool(perms & 0x8) or bool(perms & 0x20)
            if has_manage:
                icon = g.get("icon")
                icon_url = (
                    f"https://cdn.discordapp.com/icons/{gid}/{icon}.png?size=128"
                    if icon
                    else ""
                )
                managed_guilds.append({
                    "id": gid,
                    "name": g.get("name", gid),
                    "icon_url": icon_url,
                    "bot_joined": gid in bot_guild_ids if BOT_TOKEN else True,
                })

    return user_info, managed_guilds


def _set_session_cookie(response: Response, session_payload: dict) -> None:
    signed = _sign_session(session_payload)
    response.set_cookie(
        key=COOKIE_NAME,
        value=signed,
        httponly=True,
        samesite="none",
        secure=True,
        path="/",
        max_age=60 * 60 * 24 * 7,
    )


def _clear_session_cookie(response: Response) -> None:
    response.delete_cookie(
        key=COOKIE_NAME,
        samesite="none",
        secure=True,
        path="/",
    )


def _handle_oauth_callback(code: str = "", error: str = ""):
    err = (error or "").strip()
    auth_code = (code or "").strip()

    if err or not auth_code:
        fail_url = _with_query(FRONTEND_HOME_URL_BASE, {"login_error": err or "missing_code"})
        return RedirectResponse(url=fail_url, status_code=302)

    ok, result = _exchange_code_for_token(auth_code)
    if not ok or not isinstance(result, dict):
        err_detail = result if isinstance(result, str) else "unknown"
        fail_url = _with_query(FRONTEND_HOME_URL_BASE, {"login_error": f"token_exchange_failed:{err_detail}"})
        return RedirectResponse(url=fail_url, status_code=302)

    access_token = str(result.get("access_token", ""))
    user_info, managed_guilds = _fetch_user_and_guilds(access_token)
    if not user_info:
        fail_url = _with_query(FRONTEND_HOME_URL_BASE, {"login_error": "user_fetch_failed"})
        return RedirectResponse(url=fail_url, status_code=302)

    session_obj = {
        "user": user_info,
        "guilds": managed_guilds,
    }
    signed_token = _sign_session(session_obj)
    success_url = _with_query(
        FRONTEND_SETTINGS_URL,
        {
            "auth": "success",
            "user_id": user_info.get("id") or None,
            "username": user_info.get("username") or None,
            "session_token": signed_token,
        },
    )
    resp = RedirectResponse(url=success_url, status_code=302)
    _set_session_cookie(resp, session_obj)
    return resp


@app.get("/")
def root_home():
    return JSONResponse({"status": "ok", "service": "shiro-bot-auth-api"}, status_code=200)


@app.get("/health")
def health():
    return JSONResponse({"status": "ok"}, status_code=200)


def _extract_session(request: Request) -> dict | None:
    auth_header = request.headers.get("Authorization", "").strip()
    bearer_token = None
    if auth_header.lower().startswith("bearer "):
        bearer_token = auth_header[7:].strip()
    query_token = request.query_params.get("session_token") or request.query_params.get("token")
    cookie_token = request.cookies.get(COOKIE_NAME)
    for cand in (bearer_token, query_token, cookie_token):
        if cand:
            data = _verify_session(cand)
            if data and data.get("user"):
                return data
    return None


@app.get("/api/me")
def api_me(request: Request):
    session_data = _extract_session(request)
    if not session_data or not session_data.get("user"):
        return JSONResponse({"authenticated": False, "user": None, "guilds": [], "client_id": CLIENT_ID}, status_code=200)
    return JSONResponse({
        "authenticated": True,
        "user": session_data.get("user"),
        "guilds": session_data.get("guilds", []),
        "client_id": CLIENT_ID,
    }, status_code=200)


@app.post("/api/logout")
def api_logout():
    resp = JSONResponse({"ok": True}, status_code=200)
    _clear_session_cookie(resp)
    return resp


@app.get("/auth/discord/login")
def auth_discord_login():
    if not CLIENT_ID or not REDIRECT_URI:
        return RedirectResponse(
            url=_with_query(FRONTEND_HOME_URL_BASE, {"login_error": "oauth_not_configured"}),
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


@app.get("/api/guilds/{guild_id}/channels")
def guild_channels_endpoint(guild_id: str):
    safe_id = _safe_guild_id(guild_id)
    if not safe_id:
        return JSONResponse({"error": "Invalid guild_id"}, status_code=400)
    if not BOT_TOKEN:
        return JSONResponse({"channels": []}, status_code=200)

    status, data = _http_get_json(
        f"https://discord.com/api/guilds/{safe_id}/channels",
        {"Authorization": f"Bot {BOT_TOKEN}"},
    )
    if status != 200 or not isinstance(data, list):
        return JSONResponse({"error": "Failed to fetch channels", "channels": []}, status_code=502)

    text_channels = []
    for ch in data:
        if not isinstance(ch, dict):
            continue
        # type 0 = GUILD_TEXT, type 5 = GUILD_ANNOUNCEMENT
        if ch.get("type") in (0, 5):
            text_channels.append({
                "id": str(ch.get("id", "")),
                "name": ch.get("name", ""),
                "position": ch.get("position", 0),
            })
    text_channels.sort(key=lambda c: c.get("position", 0))
    return JSONResponse({"channels": text_channels}, status_code=200)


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




@app.post("/api/guilds/{guild_id}/send-message")
async def send_guild_channel_message(guild_id: str, request: Request):
    safe_id = _safe_guild_id(guild_id)
    if not safe_id:
        return JSONResponse({"ok": False, "error": "Invalid guild_id"}, status_code=400)
    if not BOT_TOKEN:
        print("[Send Message] BOT_TOKEN not configured", flush=True)
        return JSONResponse({"ok": False, "error": "BOT_TOKEN not configured"}, status_code=500)

    try:
        payload = await request.json()
    except Exception:
        payload = None
    if not isinstance(payload, dict):
        return JSONResponse({"ok": False, "error": "Invalid JSON payload"}, status_code=400)

    channel_id = _safe_guild_id(payload.get("channel_id", ""))
    content = str(payload.get("content", "")).strip()
    if not channel_id:
        return JSONResponse({"ok": False, "error": "請選擇聊天室"}, status_code=400)
    if not content:
        return JSONResponse({"ok": False, "error": "請輸入訊息內容"}, status_code=400)
    if len(content) > 2000:
        return JSONResponse({"ok": False, "error": "訊息長度不可超過 2000 字"}, status_code=400)

    status, resp_body = _http_post_json(
        f"https://discord.com/api/channels/{channel_id}/messages",
        {"Authorization": f"Bot {BOT_TOKEN}"},
        {"content": content},
    )
    if status not in (200, 201):
        return JSONResponse({
            "ok": False,
            "error": f"Discord 發送失敗（HTTP {status}）",
            "detail": resp_body,
        }, status_code=502)

    msg_id = resp_body.get("id") if isinstance(resp_body, dict) else None
    return JSONResponse({
        "ok": True,
        "guild_id": safe_id,
        "channel_id": channel_id,
        "message_id": msg_id,
    }, status_code=200)



BUG_REPORT_EMAIL = "shirobb520@gmail.com"
SMTP_HOST = os.environ.get("SMTP_HOST", "").strip()
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER = os.environ.get("SMTP_USER", "").strip()
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "").strip()
SMTP_FROM = os.environ.get("SMTP_FROM", SMTP_USER or BUG_REPORT_EMAIL).strip()
RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "").strip()


def _send_bug_email_now(subject: str, body_text: str) -> tuple[bool, str]:
    if RESEND_API_KEY:
        req = urllib.request.Request(
            "https://api.resend.com/emails",
            data=json.dumps({
                "from": SMTP_FROM,
                "to": [BUG_REPORT_EMAIL],
                "subject": subject,
                "text": body_text,
            }).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {RESEND_API_KEY}",
                "Content-Type": "application/json",
                "User-Agent": "ShiroBotBugMailer/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                if 200 <= (resp.getcode() or 200) < 300:
                    return True, ""
                return False, f"Resend HTTP {resp.getcode()}"
        except Exception as exc:
            return False, str(exc)

    if SMTP_HOST and SMTP_USER and SMTP_PASSWORD:
        import smtplib
        from email.message import EmailMessage

        msg = EmailMessage()
        msg["From"] = SMTP_FROM
        msg["To"] = BUG_REPORT_EMAIL
        msg["Subject"] = subject
        msg.set_content(body_text)
        try:
            with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=12) as server:
                server.starttls()
                server.login(SMTP_USER, SMTP_PASSWORD)
                server.send_message(msg)
            return True, ""
        except Exception as exc:
            return False, str(exc)

    return False, "尚未設定寄信服務（請在 Render 設定 RESEND_API_KEY 或 SMTP_HOST / SMTP_USER / SMTP_PASSWORD）"


@app.api_route("/api/bug-report", methods=["POST", "OPTIONS"])
async def submit_bug_report_endpoint(request: Request):
    if request.method == "OPTIONS":
        return Response(status_code=204)

    try:
        payload = await request.json()
    except Exception:
        payload = None
    if not isinstance(payload, dict):
        return JSONResponse({"ok": False, "error": "無效的請求格式"}, status_code=400)

    message = str(payload.get("message", "")).strip()
    if not message:
        return JSONResponse({"ok": False, "error": "請輸入 Bug 內容"}, status_code=400)

    guild_id = _safe_guild_id(payload.get("guild_id", ""))
    guild_name = str(payload.get("guild_name", "")).strip()
    reporter = str(payload.get("reporter", "")).strip()

    subject = f"[Shiro Bot Bug 回報] {guild_name or guild_id or '未指定伺服器'}"
    body_lines = [
        f"回報者：{reporter or '匿名'}",
        f"伺服器：{guild_name or '-'} ({guild_id or '-'})",
        "------------------------",
        message,
    ]
    sent, err = _send_bug_email_now(subject, "\n".join(body_lines))
    if not sent:
        print(f"[Bug Report Mail Error] to={BUG_REPORT_EMAIL} err={err}", flush=True)
        return JSONResponse({"ok": False, "error": err}, status_code=500)

    return JSONResponse({"ok": True, "to": BUG_REPORT_EMAIL}, status_code=200)


if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", "5000"))
    uvicorn.run(app, host="0.0.0.0", port=port)
