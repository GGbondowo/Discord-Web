import os
import json
import urllib.parse
import urllib.request
from flask import Flask, request, jsonify

app = Flask(__name__)

CONFIG_DIR = os.environ.get("GUILD_CONFIG_DIR", "./guild_configs")
SYNC_SECRET = os.environ.get("WEB_CONFIG_SYNC_SECRET", "")
CLIENT_ID = os.environ.get("DISCORD_CLIENT_ID", "")
CLIENT_SECRET = os.environ.get("DISCORD_CLIENT_SECRET", "")
REDIRECT_URI = os.environ.get("DISCORD_REDIRECT_URI", "")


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


@app.after_request
def add_cors_headers(response):
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type, X-Bot-Sync-Secret, Authorization"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, OPTIONS"
    return response


@app.route("/api/guilds/<guild_id>/config", methods=["GET", "POST", "PUT", "OPTIONS"])
def guild_config_endpoint(guild_id: str):
    if request.method == "OPTIONS":
        return ("", 204)

    safe_id = _safe_guild_id(guild_id)
    if not safe_id:
        return jsonify({"error": "Invalid guild_id"}), 400

    if request.method == "GET":
        cfg = _load_guild_config(safe_id)
        if cfg is None:
            return jsonify({"error": "Guild config not found"}), 404
        return jsonify(cfg), 200

    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"error": "Invalid JSON payload"}), 400

    saved = _save_guild_config(safe_id, body)
    return jsonify({"ok": True, "guild_id": safe_id, "config": saved}), 200


@app.route("/api/oauth/callback", methods=["GET"])
def oauth_callback():
    code = request.args.get("code", "").strip()
    if not code:
        return jsonify({"error": "Missing OAuth code"}), 400
    if not CLIENT_ID or not CLIENT_SECRET or not REDIRECT_URI:
        return jsonify({"error": "OAuth environment variables not configured"}), 500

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
            return jsonify(token_json), 200
    except Exception as exc:
        return jsonify({"error": f"Token exchange failed: {exc}"}), 502


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok"}), 200


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port)
