import os
import hmac
import json
import base64
import asyncio
import hashlib
import secrets
import urllib.request
import urllib.error
from urllib.parse import urlencode

import httpx
from fastapi import FastAPI, Request, Response, HTTPException
from fastapi.responses import RedirectResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware

DISCORD_CLIENT_ID = os.environ.get("DISCORD_CLIENT_ID", "")
DISCORD_CLIENT_SECRET = os.environ.get("DISCORD_CLIENT_SECRET", "")
DISCORD_REDIRECT_URI = os.environ.get("DISCORD_REDIRECT_URI", "http://localhost:8000/auth/discord/callback")
FRONTEND_URL = os.environ.get("FRONTEND_URL", "https://ggbondowo.github.io/Discord-Web/")
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
SESSION_SECRET = os.environ.get("SESSION_SECRET", secrets.token_hex(32))

COOKIE_NAME = "shiro_session"

app = FastAPI(title="Shiro Bot Auth API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[FRONTEND_URL, "https://ggbondowo.github.io", "http://localhost:5500", "http://127.0.0.1:5500"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def sign_session(payload: dict) -> str:
    raw = base64.urlsafe_b64encode(json.dumps(payload, ensure_ascii=False).encode("utf-8")).decode("utf-8")
    sig = hmac.new(SESSION_SECRET.encode("utf-8"), raw.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{raw}.{sig}"


def verify_session(token: str | None) -> dict | None:
    if not token or "." not in token:
        return None
    raw, sig = token.rsplit(".", 1)
    expected = hmac.new(SESSION_SECRET.encode("utf-8"), raw.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        return json.loads(base64.urlsafe_b64decode(raw.encode("utf-8")).decode("utf-8"))
    except Exception:
        return None


def has_admin_perm(guild: dict) -> bool:
    if guild.get("owner"):
        return True
    try:
        perm = int(guild.get("permissions", "0"))
        return (perm & 0x8) == 0x8
    except Exception:
        return False


def _fetch_discord_channels_sync(guild_id: str, bot_token: str) -> list[dict]:
    url = f"https://discord.com/api/v10/guilds/{guild_id}/channels"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bot {bot_token}",
            "User-Agent": "ShiroBotDashboard (https://github.com/ggbondowo/Discord-Web, 1.0)",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        raise HTTPException(status_code=exc.code, detail=f"Discord API 錯誤: {detail}") from exc
    except urllib.error.URLError as exc:
        raise HTTPException(status_code=502, detail=f"無法連線至 Discord API: {exc.reason}") from exc

    # type == 0 為一般文字頻道；若要包含公告頻道可改為 (0, 5)
    text_channels = [
        ch for ch in data
        if isinstance(ch, dict) and ch.get("type") in (0,)
    ]
    text_channels.sort(key=lambda ch: (ch.get("position", 0), str(ch.get("id", ""))))

    return [
        {"id": str(ch["id"]), "name": str(ch.get("name", ""))}
        for ch in text_channels
        if "id" in ch
    ]


@app.get("/api/guilds/{guild_id}/channels")
async def get_guild_channels(guild_id: str, request: Request):
    session = verify_session(request.cookies.get(COOKIE_NAME))
    if not session:
        raise HTTPException(status_code=401, detail="尚未登入")

    allowed_guild_ids = {str(g.get("id")) for g in session.get("guilds", [])}
    if guild_id not in allowed_guild_ids:
        raise HTTPException(status_code=403, detail="無權限存取此伺服器的頻道")

    bot_token = (os.environ.get("BOT_TOKEN") or BOT_TOKEN or "").strip()
    if not bot_token:
        raise HTTPException(status_code=500, detail="Render 環境變數缺少 BOT_TOKEN")
    if not guild_id.isdigit():
        raise HTTPException(status_code=400, detail="無效的 guild_id")

    return await asyncio.to_thread(_fetch_discord_channels_sync, guild_id, bot_token)


@app.get("/auth/discord/login")
async def discord_login(response: Response):
    if not DISCORD_CLIENT_ID:
        return JSONResponse({"error": "缺少 DISCORD_CLIENT_ID"}, status_code=500)

    state = secrets.token_urlsafe(24)
    params = urlencode({
        "client_id": DISCORD_CLIENT_ID,
        "redirect_uri": DISCORD_REDIRECT_URI,
        "response_type": "code",
        "scope": "identify guilds",
        "state": state,
    })
    redirect = RedirectResponse(url=f"https://discord.com/oauth2/authorize?{params}", status_code=302)
    redirect.set_cookie(
        key="shiro_oauth_state",
        value=state,
        httponly=True,
        samesite="none",
        secure=True,
        max_age=300,
    )
    return redirect


@app.get("/auth/discord/callback")
async def discord_callback(request: Request, code: str | None = None, state: str | None = None):
    saved_state = request.cookies.get("shiro_oauth_state")
    if not code or not state or state != saved_state:
        return JSONResponse({"error": "OAuth state 驗證失敗或缺少 code"}, status_code=400)

    async with httpx.AsyncClient(timeout=15.0) as client:
        token_resp = await client.post(
            "https://discord.com/api/oauth2/token",
            data={
                "client_id": DISCORD_CLIENT_ID,
                "client_secret": DISCORD_CLIENT_SECRET,
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": DISCORD_REDIRECT_URI,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        if token_resp.status_code != 200:
            return JSONResponse({"error": "向 Discord 換取 Token 失敗", "detail": token_resp.text}, status_code=400)

        token_data = token_resp.json()
        access_token = token_data.get("access_token")
        user_headers = {"Authorization": f"Bearer {access_token}"}

        me_resp = await client.get("https://discord.com/api/users/@me", headers=user_headers)
        guilds_resp = await client.get("https://discord.com/api/users/@me/guilds", headers=user_headers)

        if me_resp.status_code != 200 or guilds_resp.status_code != 200:
            return JSONResponse({"error": "無法取得 Discord 使用者或伺服器資料"}, status_code=400)

        me = me_resp.json()
        raw_guilds = guilds_resp.json()

        bot_guild_ids: set[str] = set()
        if BOT_TOKEN:
            bot_g_resp = await client.get(
                "https://discord.com/api/users/@me/guilds",
                headers={"Authorization": f"Bot {BOT_TOKEN}"},
            )
            if bot_g_resp.status_code == 200:
                bot_guild_ids = {str(g.get("id")) for g in bot_g_resp.json()}

        admin_guilds = []
        for g in raw_guilds:
            if has_admin_perm(g):
                gid = str(g.get("id"))
                icon_hash = g.get("icon")
                icon_url = f"https://cdn.discordapp.com/icons/{gid}/{icon_hash}.png" if icon_hash else ""
                admin_guilds.append({
                    "id": gid,
                    "name": g.get("name", "未命名伺服器"),
                    "owner": bool(g.get("owner")),
                    "permissions": str(g.get("permissions", "0")),
                    "icon_url": icon_url,
                    "bot_joined": gid in bot_guild_ids,
                })

        uid = str(me.get("id"))
        avatar_hash = me.get("avatar")
        if avatar_hash:
            avatar_url = f"https://cdn.discordapp.com/avatars/{uid}/{avatar_hash}.png?size=128"
        else:
            default_idx = (int(uid) >> 22) % 6 if uid.isdigit() else 0
            avatar_url = f"https://cdn.discordapp.com/embed/avatars/{default_idx}.png"

        session_payload = {
            "user": {
                "id": uid,
                "username": me.get("username"),
                "global_name": me.get("global_name") or me.get("username"),
                "avatar_url": avatar_url,
            },
            "guilds": admin_guilds,
        }

        signed = sign_session(session_payload)
        redirect = RedirectResponse(url=FRONTEND_URL, status_code=302)
        redirect.delete_cookie("shiro_oauth_state")
        redirect.set_cookie(
            key=COOKIE_NAME,
            value=signed,
            httponly=True,
            samesite="none",
            secure=True,
            max_age=86400 * 7,
        )
        return redirect


@app.get("/api/me")
async def get_me(request: Request):
    session = verify_session(request.cookies.get(COOKIE_NAME))
    if not session:
        return JSONResponse({"authenticated": False}, status_code=401)
    return {
        "authenticated": True,
        "user": session.get("user"),
        "guilds": session.get("guilds", []),
    }


@app.post("/api/logout")
async def logout(response: Response):
    res = JSONResponse({"ok": True})
    res.delete_cookie(key=COOKIE_NAME, samesite="none", secure=True)
    return res
