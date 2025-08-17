#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
FPL Telegram Bot — "مدرب مدمن" لإشعارات الفانتازي
- صباحًا 10:00 (بتوقيتك) موجز رسمي: إصابات/حالات/أسعار/أقرب ديدلاين.
- مساءً 19:00: تذكير قبل الديدلاين + (اختياري) تشكيلتك الجاهزة من config.yaml.
- بعد نهاية كل جولة: موجز أفضل اللاعبين والبونص (قدر الإمكان عبر FPL API).
يعتمد حصريًا على بيانات FPL الرسمية (endpoints العامة المعروفة).
"""

import os
import sys
import json
import time
import math
import yaml
import pytz
import logging
import requests
from datetime import datetime, timedelta
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.jobstores.memory import MemoryJobStore

from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import Application, CommandHandler, ContextTypes

# -----------------------------
# Environment & Config
# -----------------------------
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
DEFAULT_CHAT_ID = os.getenv("CHAT_ID", "").strip()
TZ_NAME = os.getenv("TIMEZONE", "Asia/Baghdad").strip()

if not BOT_TOKEN:
    print("ERROR: BOT_TOKEN is missing in environment.")
    sys.exit(1)

TZ = pytz.timezone(TZ_NAME)

DATA_DIR = os.getenv("DATA_DIR", "./data")
os.makedirs(DATA_DIR, exist_ok=True)

CONFIG_FILE = os.getenv("CONFIG_FILE", "config.yaml")

HEADERS = {
    "User-Agent": "FPL-TelegramBot/1.0 (+https://fantasy.premierleague.com)"
}

FPL_BOOTSTRAP = "https://fantasy.premierleague.com/api/bootstrap-static/"
FPL_FIXTURES = "https://fantasy.premierleague.com/api/fixtures/"
FPL_EVENT_LIVE = "https://fantasy.premierleague.com/api/event/{gw}/live/"

# -----------------------------
# Utilities
# -----------------------------
def now_utc():
    return datetime.now(tz=pytz.UTC)

def now_local():
    return datetime.now(TZ)

def load_yaml(path):
    if not os.path.exists(path):
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}

def save_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)

def load_json(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

def hm(minutes: int):
    # convert minutes to "Hh Mm"
    h = minutes // 60
    m = minutes % 60
    if h and m:
        return f"{h}h {m}m"
    if h:
        return f"{h}h"
    return f"{m}m"

# -----------------------------
# FPL Data Fetchers
# -----------------------------
def get_bootstrap():
    r = requests.get(FPL_BOOTSTRAP, headers=HEADERS, timeout=30)
    r.raise_for_status()
    return r.json()

def get_fixtures():
    r = requests.get(FPL_FIXTURES, headers=HEADERS, timeout=30)
    r.raise_for_status()
    return r.json()

def get_event_live(gw: int):
    r = requests.get(FPL_EVENT_LIVE.format(gw=gw), headers=HEADERS, timeout=30)
    r.raise_for_status()
    return r.json()

# -----------------------------
# Core Logic
# -----------------------------
def get_next_deadline_info():
    data = get_bootstrap()
    events = data.get("events", [])
    upcoming = [e for e in events if not e.get("finished", False) and e.get("deadline_time")]
    if not upcoming:
        return None
    # choose nearest future deadline
    def parse_dt(s):
        return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(pytz.UTC)
    upcoming_sorted = sorted(upcoming, key=lambda e: parse_dt(e["deadline_time"]))
    nxt = upcoming_sorted[0]
    dl_utc = parse_dt(nxt["deadline_time"])
    # Return local-time string and hours remaining
    dl_local = dl_utc.astimezone(TZ)
    remain = dl_utc - now_utc()
    return {
        "gw": nxt.get("id"),
        "deadline_local": dl_local.strftime("%Y-%m-%d %H:%M"),
        "deadline_utc": dl_utc.strftime("%Y-%m-%d %H:%M UTC"),
        "hours_left": int(remain.total_seconds() // 3600)
    }

def summarize_injuries_and_flags(limit=15):
    """
    Returns a concise summary of popular flagged players (status != 'a').
    We filter by selected_by_percent (top picks) to keep it meaningful.
    """
    data = get_bootstrap()
    players = data.get("elements", [])
    # Convert selected_by_percent to float safely
    for p in players:
        try:
            p["sel"] = float(p.get("selected_by_percent", "0") or 0.0)
        except Exception:
            p["sel"] = 0.0
    flagged = [p for p in players if p.get("status") != "a"]
    # sort by popularity
    flagged.sort(key=lambda x: x.get("sel", 0.0), reverse=True)
    flagged = flagged[:limit]
    # map teams
    teams = {t["id"]: t["name"] for t in data.get("teams", [])}
    human_status = {
        "i": "❌ مصاب",
        "d": "🟠 مشكوك",
        "s": "⛔️ موقوف",
        "n": "🧊 غير مؤهل/استبعاد",
        "u": "⚪️ غير متاح",
        "a": "✅ جاهز"
    }
    lines = []
    for p in flagged:
        name = f"{p['first_name']} {p['second_name']}"
        team = teams.get(p["team"], "")
        st = human_status.get(p.get("status", "a"), p.get("status", ""))
        chance = p.get("chance_of_playing_next_round")
        if chance is None:
            chance_txt = ""
        else:
            chance_txt = f" – احتمال لعب {chance}%"
        lines.append(f"• {name} ({team}) — {st}{chance_txt}")
    if not lines:
        return "لا يوجد تحذيرات إصابات/إيقافات بارزة بين اللاعبين الأكثر تملكًا الآن."
    return "\n".join(lines)

def price_change_watch():
    """
    Compare today's prices to last snapshot and report risers/fallers.
    Stores cache in data/last_prices.json
    """
    cache_path = os.path.join(DATA_DIR, "last_prices.json")
    data = get_bootstrap()
    players = data.get("elements", [])
    current = {p["id"]: p["now_cost"] for p in players}
    prev = load_json(cache_path, default={})
    save_json(cache_path, current)

    if not prev:
        return "أول لقطة أسعار تم حفظها اليوم. سأقارن من الغد ✍️."

    risers = []
    fallers = []
    for pid, cost in current.items():
        old = prev.get(str(pid)) if isinstance(prev, dict) else None
        if old is None:
            continue
        diff = cost - old
        if diff >= 1:
            risers.append(pid)
        elif diff <= -1:
            fallers.append(pid)

    # Build readable names
    teams = {t["id"]: t["short_name"] for t in data.get("teams", [])}
    id2p = {p["id"]: p for p in players}

    def format_list(ids):
        out = []
        for pid in ids:
            p = id2p.get(pid)
            if not p: 
                continue
            name = f"{p['first_name']} {p['second_name']}"
            team = teams.get(p["team"], "")
            price = p["now_cost"] / 10.0
            out.append(f"{name} ({team}) — £{price:.1f}m")
        return out

    msg = []
    if risers:
        msg.append("⬆️ ارتفاع أسعار:")
        msg += [f"  - {line}" for line in format_list(risers)]
    if fallers:
        msg.append("⬇️ هبوط أسعار:")
        msg += [f"  - {line}" for line in format_list(fallers)]
    if not msg:
        return "لا تغييرات أسعار ملحوظة منذ آخر متابعة."
    return "\n".join(msg)

def fixtures_outlook(window_gws=3):
    """Give a short fixtures outlook using FPL fixture difficulty (if present)."""
    fixtures = get_fixtures()
    # We group by team and count easy-ish fixtures difficulty 2-3 next few gws.
    # FPL fixtures difficulty fields: team_h, team_a, event, difficulty?
    by_team = {}
    for f in fixtures:
        gw = f.get("event")
        if gw is None:
            continue
        if gw < next_gameweek_id():
            continue
        if gw >= next_gameweek_id() + window_gws:
            continue
        # difficulty is per-side: difficulty is from perspective of team_h?
        # FPL endpoint provides 'difficulty' for the fixture overall; we infer per team by home/away.
        for side in ["H", "A"]:
            team = f["team_h"] if side=="H" else f["team_a"]
            diff = f["difficulty"]
            by_team.setdefault(team, []).append(diff)
    # build ranking: average difficulty (lower is easier)
    avg = {team: (sum(ds)/len(ds)) for team, ds in by_team.items() if ds}
    # Map team id -> short_name via bootstrap
    data = get_bootstrap()
    id2name = {t["id"]: t["short_name"] for t in data.get("teams", [])}
    ranked = sorted(avg.items(), key=lambda kv: kv[1])
    top = ranked[:6]
    if not top:
        return "لا تتوفر نظرة واضحة للجدول القادم الآن."
    lines = ["نظرة جدول (أسهل متوسط صعوبة للجولات القادمة):"]
    for tid, score in top:
        lines.append(f"• {id2name.get(tid, str(tid))}: متوسط صعوبة {score:.2f}")
    return "\n".join(lines)

def next_gameweek_id():
    data = get_bootstrap()
    events = data.get("events", [])
    for e in events:
        # choose first not finished
        if not e.get("finished", False):
            return e.get("id")
    # fallback last
    return events[-1]["id"] if events else None

def last_finished_gw():
    data = get_bootstrap()
    events = data.get("events", [])
    finished = [e for e in events if e.get("finished", False)]
    if not finished:
        return None
    return finished[-1]["id"]

def post_gw_summary():
    """Build brief summary for last finished gw: top element if available, etc."""
    gw = last_finished_gw()
    if not gw:
        return "ماكو جولة مكتملة بعد."
    try:
        live = get_event_live(gw)
    except Exception:
        return f"انتهت GW{gw}، لكن تعذر الحصول على بيانات البث الحي."
    elements = live.get("elements", [])
    # Find top scorers (max total points this gw)
    tops = sorted(elements, key=lambda e: e.get("stats", {}).get("total_points", 0), reverse=True)[:10]
    # Map player ids
    data = get_bootstrap()
    id2p = {p["id"]: p for p in data.get("elements", [])}
    teams = {t["id"]: t["short_name"] for t in data.get("teams", [])}

    lines = [f"📊 ملخص GW{gw} (أفضل النقاط):"]
    for e in tops:
        pid = e.get("id")
        p = id2p.get(pid)
        if not p: 
            continue
        pts = e.get("stats", {}).get("total_points", 0)
        name = f"{p['first_name']} {p['second_name']}"
        team = teams.get(p["team"], "")
        lines.append(f"• {name} ({team}) — {pts} pts")
    if len(lines) == 1:
        return f"GW{gw}: لا توجد بيانات نقاط متاحة."
    return "\n".join(lines)

# -----------------------------
# Messaging
# -----------------------------
async def send(app: Application, chat_id: str, text: str):
    try:
        await app.bot.send_message(chat_id=chat_id, text=text, parse_mode=ParseMode.HTML, disable_web_page_preview=True)
    except Exception as e:
        logging.exception("send failed: %s", e)

def build_morning_brief():
    nd = get_next_deadline_info()
    injuries = summarize_injuries_and_flags(limit=12)
    prices = price_change_watch()
    outlook = fixtures_outlook(window_gws=3)

    header = "🔔 <b>موجز أخبار FPL لليوم</b>"
    dl = "—"
    if nd:
        dl = f"GW{nd['gw']} — الديدلاين (محلي): {nd['deadline_local']} — متبقي ~{nd['hours_left']} ساعة"
    return "\n".join([
        header,
        dl,
        "",
        "🧯 حالات/إصابات بارزة:",
        injuries,
        "",
        "💰 مراقبة أسعار:",
        prices,
        "",
        "🗓️ نظرة جدول سريعة:",
        outlook
    ])

def build_pre_deadline_message():
    nd = get_next_deadline_info()
    header = "🔒 <b>تذكير ما قبل الديدلاين</b>"
    if not nd:
        return header + "\nلا توجد جولة قريبة الآن."
    msg = f"GW{nd['gw']} — الديدلاين (محلي): {nd['deadline_local']} — متبقي ~{nd['hours_left']} ساعة"
    # If lineup config is present, attach suggested XI
    cfg = load_yaml(CONFIG_FILE)
    xi = cfg.get("starting_xi", [])
    bench = cfg.get("bench", [])
    cap = cfg.get("captain")
    vc = cfg.get("vice_captain")
    extra = ""
    if xi:
        extra += "\n\n📋 <b>التشكيلة المقترحة</b>:\n" + ", ".join(xi)
    if bench:
        extra += "\n🪑 <b>الدكة</b>:\n" + ", ".join(bench)
    if cap:
        extra += f"\n🧢 <b>الكابتن</b>: {cap}"
    if vc:
        extra += f"\n👤 <b>النائب</b>: {vc}"
    return "\n".join([header, msg, extra])

# -----------------------------
# Telegram Commands
# -----------------------------
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = str(update.effective_chat.id)
    await send(context.application, chat_id, "أهلًا جعفر! البوت جاهز لإرسال موجزات الفانتازي وتنبيهات الديدلاين.")

async def cmd_ping(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await send(context.application, str(update.effective_chat.id), "pong ✅")

async def cmd_deadline(update: Update, context: ContextTypes.DEFAULT_TYPE):
    nd = get_next_deadline_info()
    if not nd:
        await send(context.application, str(update.effective_chat.id), "ماكو جولة قريبة حاليًا.")
        return
    txt = f"GW{nd['gw']} — الديدلاين (محلي): {nd['deadline_local']} — {nd['hours_left']} ساعة متبقية."
    await send(context.application, str(update.effective_chat.id), txt)

async def cmd_morning(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await send(context.application, str(update.effective_chat.id), build_morning_brief())

async def cmd_pre(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await send(context.application, str(update.effective_chat.id), build_pre_deadline_message())

async def cmd_push(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # admin-only simple broadcast: /push your message here
    user_chat = str(update.effective_chat.id)
    admin = os.getenv("ADMIN_CHAT_ID", DEFAULT_CHAT_ID)
    if admin and user_chat != admin:
        await send(context.application, user_chat, "هذا الأمر مخصص للمشرف فقط.")
        return
    msg = " ".join(context.args) if context.args else "(no text)"
    await send(context.application, DEFAULT_CHAT_ID or user_chat, f"📣 {msg}")

# -----------------------------
# Scheduler Jobs
# -----------------------------
def schedule_jobs(app: Application):
    jobstores = {"default": MemoryJobStore()}
    executors = {"default": ThreadPoolExecutor(5)}
    scheduler = BackgroundScheduler(jobstores=jobstores, executors=executors, timezone=TZ)

    def job_morning():
        text = build_morning_brief()
        chat_id = DEFAULT_CHAT_ID or os.getenv("ADMIN_CHAT_ID", "")
        if chat_id:
            app.create_task(send(app, chat_id, text))

    def job_pre():
        # Only send pre-deadline if the next deadline is within ~36 hours
        nd = get_next_deadline_info()
        if nd and nd["hours_left"] <= 36:
            text = build_pre_deadline_message()
            chat_id = DEFAULT_CHAT_ID or os.getenv("ADMIN_CHAT_ID", "")
            if chat_id:
                app.create_task(send(app, chat_id, text))

    # Daily 10:00 and 19:00 in local TZ
    scheduler.add_job(job_morning, "cron", hour=10, minute=0, id="morning_brief")
    scheduler.add_job(job_pre, "cron", hour=19, minute=0, id="pre_deadline")
    scheduler.start()
    return scheduler

# -----------------------------
# Main
# -----------------------------
def main():
    application = Application.builder().token(BOT_TOKEN).build()

    application.add_handler(CommandHandler("start", cmd_start))
    application.add_handler(CommandHandler("ping", cmd_ping))
    application.add_handler(CommandHandler("deadline", cmd_deadline))
    application.add_handler(CommandHandler("morning", cmd_morning))
    application.add_handler(CommandHandler("pre", cmd_pre))
    application.add_handler(CommandHandler("push", cmd_push))

    # Start scheduler
    schedule_jobs(application)

    print("Bot is running. Press Ctrl+C to stop.", flush=True)
    application.run_polling(close_loop=False)

if __name__ == "__main__":
    main()
