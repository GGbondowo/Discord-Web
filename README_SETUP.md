# Shiro Bot 網頁與真實 Discord OAuth2 登入檔案包

## 包含檔案
1. `index.html`：純真實 Discord OAuth2 登入版前端（已移除測試/模擬登入按鈕）。包含：
   - 首頁與「開始設定」按鈕
   - 真實 Discord 登入按鈕（導向後端 `/auth/discord/login`）
   - 擁有管理員權限的伺服器清單（支援直接邀請 BOT 與進入設定）
   - 歡迎訊息設定（上方「歡迎」文字 + 下方用戶自訂大圖上傳與預覽）、離開訊息設定、BUG 回報表單
2. `auth_api.py`：FastAPI 真實 Discord OAuth2 登入後端，負責換取 Token、取得使用者與伺服器清單、篩選管理員伺服器與簽發 Session Cookie。

## 使用步驟
1. 在 **Discord Developer Portal** 的 **OAuth2 > Redirects** 加入你的回呼網址（例如 `http://localhost:8000/auth/discord/callback` 或正式後端網域）。
2. 設定環境變數：
   - `DISCORD_CLIENT_ID`
   - `DISCORD_CLIENT_SECRET`
   - `DISCORD_REDIRECT_URI`
   - `FRONTEND_URL`（例如 `https://ggbondowo.github.io/Discord-Web/`）
   - `BOT_TOKEN`（選填，用於判斷 Bot 是否已在該伺服器內）
   - `SESSION_SECRET`
3. 啟動後端：
   ```bash
   pip install fastapi uvicorn httpx
   uvicorn auth_api:app --host 0.0.0.0 --port 8000
   ```
4. 將 `index.html` 中的 `API_BASE` 改為你的後端網址，連同 `shiro.webp` 一同部署到 GitHub Pages。
