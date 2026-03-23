# Telegram Bot Hosting (Railway/Render)

Project is ready for worker hosting.

## Required Env Vars
- `TELEGRAM_BOT_TOKEN` = your bot token
- Optional: `TELEGRAM_ALLOWED_CHAT_IDS` (comma-separated)
- Optional: `TELEGRAM_ALLOWED_USER_IDS` (comma-separated)
- Optional: `TELEGRAM_BOT_TOKEN_FILE` (if you use token file path)

## Start Command
Use one of these:
- From `Procfile`: `python pov.py --telegram-bot`
- Or set manually in host panel: `python pov.py --telegram-bot`

## Railway (quick)
1. Push this folder to GitHub.
2. Create new Railway project from repo.
3. Add env var `TELEGRAM_BOT_TOKEN`.
4. Deploy (Railway detects `Procfile` worker).

## Render (quick)
1. New `Background Worker` from repo.
2. Build command: `pip install -r requirements.txt`
3. Start command: `python pov.py --telegram-bot`
4. Add env var `TELEGRAM_BOT_TOKEN`.
5. If Render detects [`render.yaml`](/c:/Users/Bozz%20Pov/Desktop/Bot-donwload-with-tele%20-%20Copy/render.yaml), you can deploy directly from the repo without typing commands manually.

## Render (recommended)
1. Push this folder to GitHub.
2. In Render, choose `New +` -> `Blueprint`.
3. Select your repo.
4. Render will read [`render.yaml`](/c:/Users/Bozz%20Pov/Desktop/Bot-donwload-with-tele%20-%20Copy/render.yaml) and create a `Background Worker`.
5. Add env var `TELEGRAM_BOT_TOKEN` in Render dashboard.
6. Deploy and watch logs until the bot starts polling Telegram.

## Security
- Do not commit real token.
- Keep `.secrets/` ignored in git.
- Revoke old token if it was shared publicly.
