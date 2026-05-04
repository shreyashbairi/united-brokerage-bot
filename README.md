# United Brokerage Briefing Bot

A Telegram bot that turns a raw UzEX trading-session dump into an elite,
trader-grade market briefing — with memory of past sessions so it can
calculate exact price and volume changes session-over-session.

## The problem

After every UzEX (Uzbekistan Commodity Exchange) trading session, a
trader gets the raw session data dumped into a chat: dozens of polymer
grades, prices, volumes, sold/unsold flags, in mixed Russian/Uzbek text.
Turning that into a useful briefing — *what changed since yesterday? what
should we trade tomorrow? where are the bubbles?* — takes 30 minutes of
analyst time per session. This bot does it in 10 seconds.

## What it does

1. The trader replies to the raw session message and tags the bot.
2. The bot **embeds** the new session data with Gemini's embedding model.
3. **Retrieves prior context** in two ways:
   - **Recent**: the last few sessions, unconditionally.
   - **Similar**: semantically nearest historical sessions above a
     similarity threshold.
4. **Loads** a curated `market_context.md` file containing standing
   facts about the market — grade conventions (PE film vs pipe vs
   injection), trading-day archetypes (Vector / Stabilization / Storm),
   import-arbitrage rules, global benchmark ranges.
5. **Prompts Gemini** with a strict persona ("elite Market Analyst and
   Operations Strategist") and a hard-required output structure: opening
   theme, segment-by-segment analysis with mathematical price diffs,
   markdown comparison table, and a strategic recommendation.
6. **Stores** the new session + analysis with its embedding so it
   becomes context for the next briefing.

The result: every briefing is anchored against real historical numbers
(no hallucinated past prices), always speaks in the trader's preferred
language, and follows a consistent format the desk can scan in seconds.

## Why this is more than just "ChatGPT in a Telegram bot"

- **Multi-tenant by design** — `GROUP_PROFILES` keys behaviour per chat:
  language, trader name, client notes. The bot adapts to who's asking.
- **Persistent memory** — every interaction is stored with its embedding
  vector in SQLite, so the bot can do retrieval-augmented analysis
  weeks into the future.
- **Hybrid retrieval** — recency-first (always include the last 2
  sessions) + cosine similarity over a 30-day window for relevant
  history.
- **Curated knowledge layer** — `market_context.md` is a hand-edited
  domain-knowledge file the AI consults on every call. The trader can
  update it without redeploying.
- **Robust delivery** — long replies are split at paragraph/line
  boundaries to fit Telegram's 4096-character limit, with markdown→plain
  fallback on parse errors.

## How it works

```
Trader replies to data + tags @bot
         │
         ▼
   Embed query (Gemini)
         │
         ▼
   Retrieve: 2 recent + top-k similar from SQLite
         │
         ▼
   Build prompt: client profile + market_context.md + prior context + new data
         │
         ▼
   Gemini generates briefing
         │
         ▼
   Split + send to Telegram, store result with embedding
```

## Tech

Python · python-telegram-bot · Google Gemini (`google-genai`, both
generation and embedding endpoints) · SQLite (with cosine-similarity
retrieval done in Python — no vector DB needed at this scale).

## Setup

1. `pip install -r requirements.txt`
2. Replace placeholders in `bot1.py`:
   - `TELEGRAM_BOT_TOKEN` — from [@BotFather](https://t.me/BotFather)
   - `GEMINI_API_KEY` — from [Google AI Studio](https://aistudio.google.com/app/apikey)
   - `BOT_USERNAME` — your bot's `@handle`
   - `GROUP_PROFILES` — add an entry per chat the bot should serve.
3. (Optional) Edit `market_context.md` with your standing market knowledge.
4. Run it:
   ```bash
   python bot1.py
   ```

## Resilience

- A supervisor wrapper restarts the bot with exponential backoff (5s →
  300s) on any network or unexpected error.
- A heartbeat task pings `getMe` every 5 minutes; two consecutive failures
  force a restart.
- Per-call retries with backoff on embedding generation and Gemini
  inference (handles 503 overloads cleanly).
- Markdown send → plain-text fallback on parse errors (so a stray `*`
  in the input never blocks the response).
