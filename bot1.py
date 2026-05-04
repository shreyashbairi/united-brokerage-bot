import os
import sqlite3
import logging
import json
import math
import asyncio
import sys
import time
from pathlib import Path
from datetime import datetime, timezone, timedelta
from contextlib import contextmanager

from google import genai
from google.genai import types
from telegram import Update
from telegram.error import NetworkError, TimedOut, RetryAfter
from telegram.ext import ApplicationBuilder, MessageHandler, filters, ContextTypes
from telegram.request import HTTPXRequest

# ==========================================
# LOGGING
# ==========================================
logging.basicConfig(
    format='%(asctime)s | %(levelname)-7s | %(message)s',
    level=logging.INFO, datefmt='%H:%M:%S',
)
logger = logging.getLogger(__name__)
logging.getLogger("httpx").setLevel(logging.WARNING)

# ==========================================
# CONFIG
# ==========================================
# Replace placeholders before running.
# TELEGRAM_BOT_TOKEN: from @BotFather
# GEMINI_API_KEY:     https://aistudio.google.com/app/apikey
# BOT_USERNAME:       the @handle of your bot (used to detect mentions)
TELEGRAM_BOT_TOKEN = "YOUR_TELEGRAM_BOT_TOKEN"
GEMINI_API_KEY = "YOUR_GEMINI_API_KEY"
BOT_USERNAME = "@your_bot_username"

# Add an entry per group/chat the bot should respond in. Each profile
# tunes the briefing's language, persona and trader context.
GROUP_PROFILES = {
    # -100XXXXXXXXXX: {
    #     "client_name": "Trader Name",
    #     "company": "Company",
    #     "language": "Russian",
    #     "notes": "Short description of the trader / market focus."
    # },
}

LLM_MODEL = "gemini-3-flash-preview"
EMBED_MODEL = "gemini-embedding-001"
DB_PATH = "bot_memory.db"
KNOWLEDGE_FILE = "market_context.md"

MEMORY_TOP_K = 3
MEMORY_RECENT_K = 2
MEMORY_LOOKBACK_DAYS = 30
MEMORY_MIN_SIMILARITY = 0.55
MEMORY_MAX_CHARS_PER_ITEM = 1500

TG_MAX_LEN = 4000

# Per-call timeouts
TG_CONNECT_TIMEOUT = 10.0
TG_READ_TIMEOUT = 30.0
TG_WRITE_TIMEOUT = 30.0
TG_POOL_TIMEOUT = 10.0
TG_GETUPDATES_READ_TIMEOUT = 35.0

SEND_MAX_RETRIES = 2
SEND_RETRY_BACKOFF = 1.5

# ── Network resilience ──────────────────
SUPERVISOR_INITIAL_DELAY = 5        # seconds before first restart attempt
SUPERVISOR_MAX_DELAY = 300          # cap on backoff between restarts
HEARTBEAT_INTERVAL = 300            # 5 minutes between get_me checks
HEARTBEAT_FAIL_LIMIT = 2            # consecutive failures before forcing restart

client = genai.Client(api_key=GEMINI_API_KEY)

# ==========================================
# SYSTEM INSTRUCTION
# ==========================================
SYSTEM_INSTRUCTION = """\
You are an elite Market Analyst and Operations Strategist for a DMCC-based commodities trading firm. You don't write generic reports; you write highly specific, data-driven briefings tailored to traders.

VOICE & PERSONA
- Direct, confident, punchy, and highly analytical.
- Be precise: calculate exact price differences and volume changes using the provided PRIOR INTERACTIONS.
- No fluff. Every sentence must deliver strategic value.

OUTPUT STRUCTURE (Strictly follow this layout and formatting, using the specified emojis):
1. **Greeting & Hook:** "[day of week] — день [Theme]..." A punchy summary of what the data implies today versus the last session.
2. **Segment Analysis (e.g., 🌪 Полиэтилен, 📉 Полипропилен, 🏗 ПВХ):**
   - Numbered points for groups (e.g., "1. Пленка (F0320 / F0220S): ...").
   - Mention volume changes (e.g., "увеличился до 100 тонн").
   - Provide explicitly named prices, comparing them mathematically to previous prices.
   - Include "Анализ:" or "Прогноз:" detailing the implication (e.g., psychological bottoms, buyer traps, missing grades).
3. **Comparison Table:**
   - Use a Markdown table with exactly these columns: | Марка | Тип | Вчера/Прошлая Цена (Max, млн) | Прогноз/Цена Сегодня (Max, млн) | Тренд / Изменение |
   - Use emojis in the Trend column: 📉 (Drop/Obval), 🚀 (Growth), ⚖️/➖/стабильно (Stable), ❓ (Unknown).
4. **Strategic Recommendation:**
   - "💡 Стратегическая рекомендация"
   - 2-3 specific, actionable bullet points (e.g., "По Пленке: ...", "По Трубе: ..."). Name exact price thresholds and tactics.

MEMORY AND CONTEXT RULES
- CRITICAL: You are provided with "RECENT AND SIMILAR PRIOR INTERACTIONS". You MUST look at the previous day's (or most recent) prices and volumes in this context to calculate changes.
- E.g., if the prior interaction says F0220S was 21.556, and today's input says 19.060, explicitly state it dropped by ~2.5 млн.
- Do NOT hallucinate past prices. Extract them ONLY from the given context history.
- Handle missing grades: If a major grade (like PY342) was present yesterday but is missing today, explicitly highlight this as a trap, supply shock, or shift in strategy.
- Distinguish clearly between PE (Polyethylene), PP (Polypropylene), and PVC (PVX SG5).
- If no prices are given in the current input (e.g., just volumes are posted), provide a precise forecasted price range based on the recent trends.
"""

llm_config = types.GenerateContentConfig(
    system_instruction=SYSTEM_INSTRUCTION,
    temperature=0.4,
    top_p=0.95, top_k=40,
    max_output_tokens=3000,
)

# ==========================================
# DB LAYER
# ==========================================
@contextmanager
def db_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()

def init_db():
    with db_conn() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS interactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id INTEGER NOT NULL,
                triggered_by TEXT,
                ts_utc TEXT NOT NULL,
                original_text TEXT NOT NULL,
                analysis TEXT NOT NULL,
                embedding_json TEXT NOT NULL,
                embed_model TEXT NOT NULL
            )
        """)
        c.execute("CREATE INDEX IF NOT EXISTS idx_chat_ts ON interactions(chat_id, ts_utc)")
    logger.info(f"📦 DB ready at {DB_PATH}")

async def embed_text(text: str) -> list[float]:
    result = await client.aio.models.embed_content(
        model=EMBED_MODEL, contents=text[:8000],
    )
    return result.embeddings[0].values

def store_interaction(chat_id, user, original, analysis, embedding):
    with db_conn() as c:
        c.execute(
            """INSERT INTO interactions
               (chat_id, triggered_by, ts_utc, original_text, analysis, embedding_json, embed_model)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (chat_id, user, datetime.now(timezone.utc).isoformat(),
             original, analysis, json.dumps(embedding), EMBED_MODEL),
        )

def retrieve_context(chat_id, query_embedding, k_sim=MEMORY_TOP_K, k_recent=MEMORY_RECENT_K):
    """Retrieves both the absolute most recent interactions AND semantically similar ones."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=MEMORY_LOOKBACK_DAYS)).isoformat()
    with db_conn() as c:
        rows = c.execute(
            """SELECT id, ts_utc, original_text, analysis, embedding_json
               FROM interactions
               WHERE chat_id=? AND ts_utc>=? AND embed_model=?
               ORDER BY ts_utc DESC LIMIT 500""",
            (chat_id, cutoff, EMBED_MODEL),
        ).fetchall()

    if not rows:
        return []

    # 1. Get absolute most recent interactions unconditionally
    recent_rows = rows[:k_recent]
    recent_ids = {r["id"] for r in recent_rows}

    # 2. Score the remaining for semantic similarity
    scored = []
    for r in rows:
        if r["id"] in recent_ids:
            continue
        sim = cosine(query_embedding, json.loads(r["embedding_json"]))
        if sim >= MEMORY_MIN_SIMILARITY:
            scored.append({
                "id": r["id"], "ts": r["ts_utc"], "original": r["original_text"],
                "analysis": r["analysis"], "similarity": sim,
            })
    
    scored.sort(key=lambda x: x["similarity"], reverse=True)
    similar_rows = scored[:k_sim]

    # 3. Combine and sort chronologically for the prompt
    combined = [{"ts": r["ts_utc"], "original": r["original_text"], "analysis": r["analysis"], "type": "RECENT"} for r in recent_rows]
    combined.extend([{"ts": r["ts"], "original": r["original"], "analysis": r["analysis"], "type": f"SIMILAR ({r['similarity']:.2f})"} for r in similar_rows])
    
    combined.sort(key=lambda x: x["ts"])
    return combined

def format_prior_context(matches):
    if not matches:
        return ""
    parts = ["=== RELEVANT PRIOR INTERACTIONS (Use to calculate price/volume changes) ==="]
    for i, m in enumerate(matches, 1):
        date = m["ts"][:10]
        orig = m["original"][:MEMORY_MAX_CHARS_PER_ITEM]
        ana = m["analysis"][:MEMORY_MAX_CHARS_PER_ITEM]
        parts.append(
            f"\n--- Prior Record [{m['type']}] ({date}) ---\n"
            f"DATA SEEN:\n{orig}\n\nANALYSIS GIVEN:\n{ana}\n"
        )
    parts.append("=== END PRIOR ===\n")
    return "\n".join(parts)

def format_client_profile(chat_id):
    profile = GROUP_PROFILES.get(chat_id)
    if not profile:
        return "=== CLIENT PROFILE ===\n(unknown — keep tone professional, infer language from data)\n"
    return (
        "=== CLIENT PROFILE ===\n"
        f"Trader name: {profile['client_name']}\n"
        f"Company: {profile['company']}\n"
        f"Reply language: {profile['language']}\n"
        f"Notes: {profile['notes']}\n"
    )

def load_market_knowledge() -> str:
    p = Path(KNOWLEDGE_FILE)
    if not p.exists():
        return ""
    try:
        return p.read_text(encoding="utf-8").strip()
    except Exception as e:
        logger.warning(f"⚠️ Could not read {KNOWLEDGE_FILE}: {e}")
        return ""

def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0

# ==========================================
# MESSAGE SPLITTER
# ==========================================
def split_for_telegram(text: str, limit: int = TG_MAX_LEN) -> list[str]:
    if len(text) <= limit:
        return [text]
    chunks, current = [], ""
    for para in text.split("\n\n"):
        candidate = (current + "\n\n" + para) if current else para
        if len(candidate) <= limit:
            current = candidate
            continue
        if current:
            chunks.append(current)
            current = ""
        if len(para) <= limit:
            current = para
        else:
            for line in para.split("\n"):
                cand = (current + "\n" + line) if current else line
                if len(cand) <= limit:
                    current = cand
                else:
                    if current:
                        chunks.append(current)
                    while len(line) > limit:
                        chunks.append(line[:limit])
                        line = line[limit:]
                    current = line
    if current:
        chunks.append(current)
    return chunks

# ==========================================
# ROBUST SEND
# ==========================================
async def _send_one_chunk(context, chat_id, chunk, edit_id=None, reply_to_id=None):
    label = "edit" if edit_id is not None else "send"
    try:
        if edit_id is not None:
            await context.bot.edit_message_text(
                chat_id=chat_id, message_id=edit_id, text=chunk, parse_mode='Markdown',
            )
        else:
            await context.bot.send_message(
                chat_id=chat_id, text=chunk,
                parse_mode='Markdown', reply_to_message_id=reply_to_id,
            )
        logger.info(f"  ✅ {label} OK ({len(chunk)} chars, Markdown)")
        return True
    except Exception as md_err:
        logger.warning(f"  ⚠️ {label} Markdown failed: {md_err!s} — retrying as plain text")
        try:
            if edit_id is not None:
                await context.bot.edit_message_text(
                    chat_id=chat_id, message_id=edit_id, text=chunk,
                )
            else:
                await context.bot.send_message(
                    chat_id=chat_id, text=chunk, reply_to_message_id=reply_to_id,
                )
            logger.info(f"  ✅ {label} OK ({len(chunk)} chars, plain)")
            return True
        except Exception as plain_err:
            logger.error(f"  ❌ {label} plain text also failed: {plain_err!s}")
            raise

async def send_long_reply(context, chat_id, placeholder_id, text, reply_to_id):
    chunks = split_for_telegram(text)
    logger.info(f"📤 Sending {len(chunks)} chunk(s), total {len(text)} chars.")

    async def send_with_retries(chunk, edit_id=None):
        last_exc = None
        for attempt in range(SEND_MAX_RETRIES + 1):
            try:
                await _send_one_chunk(context, chat_id, chunk,
                                      edit_id=edit_id, reply_to_id=reply_to_id)
                return True
            except RetryAfter as ra:
                wait = float(getattr(ra, 'retry_after', 5))
                logger.warning(f"  ⏳ rate limited, sleeping {wait:.1f}s")
                await asyncio.sleep(wait)
            except Exception as e:
                last_exc = e
                if attempt < SEND_MAX_RETRIES:
                    delay = SEND_RETRY_BACKOFF * (attempt + 1)
                    logger.warning(f"  ⏳ retry {attempt+1}/{SEND_MAX_RETRIES} in {delay:.1f}s")
                    await asyncio.sleep(delay)
        logger.error(f"  ❌ all retries exhausted: {last_exc!s}")
        return False

    await send_with_retries(chunks[0], edit_id=placeholder_id)
    for chunk in chunks[1:]:
        await asyncio.sleep(0.3)
        await send_with_retries(chunk)

# ==========================================
# HANDLER
# ==========================================
async def handle_mention(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message
    if not message:
        return
    if message.from_user and message.from_user.is_bot:
        return

    chat_id = update.effective_chat.id
    chat_title = update.effective_chat.title or "DM"
    user = update.effective_user.username if update.effective_user else "unknown"
    text_preview = (message.text or message.caption or "<no text>")[:80]
    logger.info(f"📨 INCOMING | chat={chat_title} ({chat_id}) | user=@{user} | text={text_preview!r}")

    if chat_id not in GROUP_PROFILES:
        logger.warning(f"❌ STOP: chat_id {chat_id} not in GROUP_PROFILES.")
        return
    if BOT_USERNAME not in (message.text or ""):
        return
    if not message.reply_to_message:
        try:
            await message.reply_text(
                f"👋 *Reply* to a message containing data and tag {BOT_USERNAME}.",
                parse_mode='Markdown',
            )
        except Exception as e:
            logger.warning(f"⚠️ Could not send 'reply to data' hint: {e}")
        return

    original_text = message.reply_to_message.text or message.reply_to_message.caption
    if not original_text:
        try:
            await message.reply_text("Error: replied-to message has no text.")
        except Exception as e:
            logger.warning(f"⚠️ Could not send error msg: {e}")
        return

    logger.info(f"✅ Extracted {len(original_text)} chars. Building context...")

    try:
        processing_msg = await message.reply_text("⏳ *Analyzing...*", parse_mode='Markdown')
    except Exception as e:
        logger.error(f"❌ Could not send placeholder: {e}")
        return

    knowledge = load_market_knowledge()
    profile_block = format_client_profile(chat_id)

    query_embedding = None
    prior_block = ""
    
    # Generate Embedding with Backoff
    for embed_attempt in range(3):
        try:
            query_embedding = await embed_text(original_text)
            break
        except Exception as e:
            wait_time = 2 ** embed_attempt
            logger.warning(f"⚠️ Embedding failed (attempt {embed_attempt+1}): {e}. Retrying in {wait_time}s...")
            await asyncio.sleep(wait_time)
            
    if query_embedding is not None:
        try:
            matches = retrieve_context(chat_id, query_embedding)
            if matches:
                logger.info(f"🧠 Retrieved {len(matches)} prior contexts (Recent + Similar)")
                prior_block = format_prior_context(matches)
        except Exception as e:
            logger.warning(f"⚠️ Retrieval failed (continuing): {e}")

    prompt_parts = [profile_block]
    if knowledge:
        prompt_parts.append(f"=== MARKET KNOWLEDGE (curated standing facts) ===\n{knowledge}\n")
    if prior_block:
        prompt_parts.append(prior_block)
    prompt_parts.append(f"=== CURRENT DATA TO ANALYZE ===\n{original_text}")
    prompt_parts.append("\nProduce the briefing per the system instruction.")
    prompt = "\n\n".join(prompt_parts)
    logger.info(f"📝 Prompt assembled: {len(prompt)} chars total.")

    # Generate Content with Exponential Backoff for 503s
    analysis = None
    last_err = None
    for attempt in range(3):
        try:
            response = await client.aio.models.generate_content(
                model=LLM_MODEL, contents=prompt, config=llm_config,
            )
            analysis = response.text
            logger.info(f"✅ Gemini returned {len(analysis)} chars.")
            break
        except Exception as e:
            last_err = e
            wait_time = 2 ** attempt
            logger.warning(f"⚠️ Gemini call failed (attempt {attempt+1}): {e}. Retrying in {wait_time}s...")
            await asyncio.sleep(wait_time)

    if not analysis:
        logger.exception("❌ Gemini call failed after all retries:")
        try:
            await context.bot.edit_message_text(
                chat_id=chat_id, message_id=processing_msg.message_id,
                text=f"⚠️ Analysis failed due to API overload. Please try again. Error: {str(last_err)[:200]}",
            )
        except Exception:
            pass
        return

    if query_embedding is not None:
        try:
            store_interaction(chat_id, user, original_text, analysis, query_embedding)
            logger.info("💾 Stored.")
        except Exception as e:
            logger.warning(f"⚠️ Store failed: {e}")

    await send_long_reply(
        context, chat_id, processing_msg.message_id,
        analysis, reply_to_id=message.message_id,
    )
    logger.info("✅ Reply complete.")

# ==========================================
# NETWORK SUPERVISOR
# ==========================================
def build_app():
    request = HTTPXRequest(
        connection_pool_size=8,
        connect_timeout=TG_CONNECT_TIMEOUT,
        read_timeout=TG_READ_TIMEOUT,
        write_timeout=TG_WRITE_TIMEOUT,
        pool_timeout=TG_POOL_TIMEOUT,
    )
    get_updates_request = HTTPXRequest(
        connection_pool_size=2,
        connect_timeout=TG_CONNECT_TIMEOUT,
        read_timeout=TG_GETUPDATES_READ_TIMEOUT,
        write_timeout=TG_WRITE_TIMEOUT,
        pool_timeout=TG_POOL_TIMEOUT,
    )
    return (
        ApplicationBuilder()
        .token(TELEGRAM_BOT_TOKEN)
        .request(request)
        .get_updates_request(get_updates_request)
        .build()
    )

async def heartbeat_loop(app, stop_event: asyncio.Event):
    consecutive_failures = 0
    while not stop_event.is_set():
        try:
            await asyncio.wait_for(asyncio.sleep(HEARTBEAT_INTERVAL), timeout=HEARTBEAT_INTERVAL + 1)
        except asyncio.TimeoutError:
            pass
        if stop_event.is_set():
            return
        try:
            await app.bot.get_me()
            if consecutive_failures > 0:
                logger.info(f"💓 Heartbeat OK (recovered after {consecutive_failures} failures).")
            consecutive_failures = 0
        except Exception as e:
            consecutive_failures += 1
            logger.warning(f"💔 Heartbeat failed ({consecutive_failures}/{HEARTBEAT_FAIL_LIMIT}): {e}")
            if consecutive_failures >= HEARTBEAT_FAIL_LIMIT:
                logger.error("💔 Heartbeat fail limit reached — forcing restart.")
                try:
                    app.stop_running()
                except Exception:
                    pass
                return

async def run_bot_once():
    app = build_app()
    app.add_handler(MessageHandler(filters.TEXT & (~filters.COMMAND), handle_mention))

    stop_event = asyncio.Event()
    heartbeat_task = asyncio.create_task(heartbeat_loop(app, stop_event))

    try:
        await app.initialize()
        await app.start()
        await app.updater.start_polling(drop_pending_updates=False)
        logger.info("🟢 Polling started. Bot is online.")
        while app.updater.running:
            await asyncio.sleep(1)
        logger.info("🟡 Polling stopped.")
    finally:
        stop_event.set()
        try:
            heartbeat_task.cancel()
            await asyncio.gather(heartbeat_task, return_exceptions=True)
        except Exception:
            pass
        try:
            if app.updater.running:
                await app.updater.stop()
            if app.running:
                await app.stop()
            await app.shutdown()
        except Exception as e:
            logger.warning(f"⚠️ Error during shutdown: {e}")

def supervisor():
    delay = SUPERVISOR_INITIAL_DELAY
    while True:
        logger.info("=" * 60)
        logger.info("🚀 Starting bot session...")
        logger.info("=" * 60)

        start_ts = time.monotonic()
        try:
            asyncio.run(run_bot_once())
            logger.info("🛑 Bot exited cleanly.")
            return
        except (KeyboardInterrupt, SystemExit):
            logger.info("🛑 Shutdown requested by user.")
            return
        except (NetworkError, TimedOut, ConnectionError, OSError) as e:
            logger.error(f"🌐 Network error in main loop: {e}")
        except Exception as e:
            logger.exception(f"💥 Unexpected error in main loop: {e}")

        ran_for = time.monotonic() - start_ts
        if ran_for > 120:
            delay = SUPERVISOR_INITIAL_DELAY
            logger.info(f"   Session lasted {ran_for:.0f}s — resetting backoff.")
        else:
            logger.warning(f"   Session lasted only {ran_for:.0f}s — using backoff {delay}s.")

        logger.info(f"💤 Restarting in {delay}s...")
        try:
            time.sleep(delay)
        except KeyboardInterrupt:
            logger.info("🛑 Cancelled during backoff.")
            return
        delay = min(delay * 2, SUPERVISOR_MAX_DELAY)

# ==========================================
# MAIN
# ==========================================
if __name__ == '__main__':
    print("=" * 60)
    print(f"Allowed groups: {list(GROUP_PROFILES.keys())}")
    print(f"Knowledge file: {KNOWLEDGE_FILE} ({'present' if Path(KNOWLEDGE_FILE).exists() else 'MISSING'})")
    print(f"Per-call timeouts: connect={TG_CONNECT_TIMEOUT}s read={TG_READ_TIMEOUT}s")
    print(f"Network resilience: heartbeat every {HEARTBEAT_INTERVAL}s, "
          f"supervisor backoff {SUPERVISOR_INITIAL_DELAY}-{SUPERVISOR_MAX_DELAY}s")
    print("=" * 60)
    init_db()

    try:
        test = client.models.generate_content(model=LLM_MODEL, contents="Reply with: OK")
        print(f"✅ Gemini OK: {test.text.strip()[:60]!r}")
    except Exception as e:
        print(f"⚠️ Gemini test failed: {e} — bot will start anyway, will retry on first analysis.")

    print("=" * 60)
    print("Bot is starting. Press Ctrl+C to stop.")
    print("=" * 60)

    try:
        supervisor()
    except KeyboardInterrupt:
        print("\n🛑 Goodbye.")
        sys.exit(0)
        
# <!-- ## 4. Import Arbitrage & Regional Substitutes (Iran vs. Local)

# Local prices should continually be cross-checked against imported alternatives (specifically Iranian origin routed via Loftabad to Tashkent). 

# *Arbitrage Formula:* `Iranian FOB Price + Logistics ($100/mt to Tashkent) + VAT/Customs clearance = Delivered Cost`

# **Arbitrage Benchmarks (Late April 2026):**
# * **Iranian PE Film:** Delivered cost ~18.1 mln UZS. (Local prices >22 mln UZS create a massive arbitrage opportunity).
# * **Iranian PE Pipe:** Delivered cost ~18.3 mln UZS. (Local pipe >22 mln UZS makes import highly favorable).
# * **Iranian PE Injection:** Delivered cost ~17.0 mln UZS. (Local prices are usually competitive here).

# *Strategic Rule:* If the gap between local UzEX prices and the Iranian delivered cost exceeds **3.0 - 4.0 mln UZS**, advise shifting procurement to import contracts immediately. -->