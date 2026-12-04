#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ONYX STORE — Telegram Bot + Telegram Mini App (Onyx Black & White UI + In-App Admin Panel)
"""

import os
import re
import json
import hmac
import time
import asyncio
import hashlib
import sqlite3
import logging
import secrets
import threading
import urllib.request
from urllib.parse import parse_qsl

from flask import Flask, request, jsonify, render_template_string
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    WebAppInfo, KeyboardButton, ReplyKeyboardMarkup
)
from telegram.ext import (
    Application, CommandHandler, MessageHandler, CallbackQueryHandler,
    ConversationHandler, ContextTypes, filters
)

# ----------------------------- CONFIG ---------------------------------

BOT_TOKEN = os.getenv("BOT_TOKEN", "9297449968:AAE2H67R2IY7EDcrwJcLFQIPZrCsf7uF7yc").strip()
ADMIN_TELEGRAM_ID = os.getenv("ADMIN_TELEGRAM_ID", "7519707454").strip()
ADMIN_IDS = {
    int(x.strip()) for x in os.getenv("ADMIN_IDS", ADMIN_TELEGRAM_ID).split(",")
    if x.strip().isdigit()
}
if ADMIN_TELEGRAM_ID.isdigit():
    ADMIN_IDS.add(int(ADMIN_TELEGRAM_ID))

# Optional default Private Channel ID (e.g. -1001234567890) if admin enters message IDs without full link
PRIVATE_CHANNEL_ID = os.getenv("PRIVATE_CHANNEL_ID", "-1005736379080").strip()

WEBAPP_URL = os.getenv("WEBAPP_URL", "").strip().rstrip("/")
ONLYFANS_INVITE_LINK = os.getenv("ONLYFANS_INVITE_LINK", "https://t.me/+6ZN2kN59XKBkYzY1").strip()
PAYMENT_TEXT = os.getenv(
    "PAYMENT_TEXT",
    "KBZPay / WavePay / AyaPayဖြင့် ငွေလွှဲပြီးနောက် Mini App ထဲမှ ပြေစာပုံကို တိုက်ရိုက်တင်ပေးပါ။"
)
DB_PATH = os.getenv("DB_PATH", "onyx_store.db")
PORT = int(os.getenv("PORT", "8080"))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)
log = logging.getLogger("onyx-store")

(
    ADD_CODE_NUMBER, ADD_CODE_COVER, ADD_CODE_CAPTION, ADD_CODE_ALBUM_LINKS,
    ADD_OF_NAME, ADD_OF_COVER,
    EDIT_CODE_NUMBER, EDIT_CODE_COVER, EDIT_CODE_CAPTION, EDIT_CODE_ALBUM_LINKS,
    EDIT_OF_LOOKUP, EDIT_OF_NAME, EDIT_OF_COVER,
    MANUAL_PLAN_USER, MANUAL_PLAN_TYPE,
    MUSIC_UPLOAD,
) = range(16)

PLANS = {
    "VIP": {
        "price": 30000,
        "lines": [
            "Local leak တွေတစ်ဝကြီးကြည့်လို့ရမယ်။",
            "Full backup ရှိတာမလို့ ပျက်မာစိတ်ပူစရာမလို။",
            "Backup ကြေးတစ်လတစ်ထောင်ပေးသွင်းရမယ်။",
        ],
    },
    "VVIP": {
        "price": 50000,
        "lines": [
            "Local leak တွေတစ်ဝကြီးကြည့်လို့ရမယ်။",
            "Save open မလို့ save ထားလို့ရမယ်။",
            "Full backup ရှိတာမလို့ ပျက်မာစိတ်ပူစရာမလို။",
            "Backup ကြေးတစ်လတစ်ထောင်ပေးသွင်းရမယ်။",
        ],
    },
    "Onlyfans": {
        "price": 50000,
        "lines": [
            "Onlyfans တွေတစ်ဝကြီးကြည့်လို့ရမယ်။",
            "Full backup ရှိတာမလို့ ပျက်မာစိတ်ပူစရာမလို။",
            "Backup ကြေးတစ်လတစ်ထောင်ပေးသွင်းရမယ်။",
        ],
    },
}

PLAN_LOOKUP = {k.lower(): k for k in PLANS}

# ----------------------------- DATABASE --------------------------------

def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with db() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            first_name TEXT DEFAULT '',
            username TEXT DEFAULT '',
            public_id TEXT UNIQUE,
            created_at INTEGER
        );
        CREATE TABLE IF NOT EXISTS user_plans (
            user_id INTEGER NOT NULL,
            plan TEXT NOT NULL,
            active INTEGER DEFAULT 1,
            updated_at INTEGER,
            PRIMARY KEY(user_id, plan)
        );
        CREATE TABLE IF NOT EXISTS codes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code_number TEXT UNIQUE NOT NULL,
            cover_file_id TEXT DEFAULT '',
            caption TEXT DEFAULT '',
            media_link TEXT DEFAULT '',
            created_at INTEGER
        );
        CREATE TABLE IF NOT EXISTS creator_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            cover_file_id TEXT DEFAULT '',
            created_at INTEGER
        );
        CREATE TABLE IF NOT EXISTS payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            plan TEXT NOT NULL,
            receipt_file_id TEXT NOT NULL,
            status TEXT DEFAULT 'PENDING',
            created_at INTEGER,
            reviewed_at INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT DEFAULT ''
        );
        """)
        con.execute("INSERT OR IGNORE INTO settings(key,value) VALUES('music_file_id','')")
        con.execute(
            "INSERT OR IGNORE INTO settings(key,value) VALUES('onlyfans_link',?)",
            (ONLYFANS_INVITE_LINK,)
        )
        con.execute(
            "INSERT OR IGNORE INTO settings(key,value) VALUES('private_channel_id',?)",
            (PRIVATE_CHANNEL_ID,)
        )

def public_id_for(user_id):
    with db() as con:
        row = con.execute("SELECT public_id FROM users WHERE user_id=?", (user_id,)).fetchone()
        if row and row["public_id"]:
            return row["public_id"]
        while True:
            pid = str(secrets.randbelow(900_000_000) + 100_000_000)
            try:
                con.execute(
                    "INSERT INTO users(user_id, public_id, created_at) VALUES(?,?,?)",
                    (user_id, pid, int(time.time()))
                )
                return pid
            except sqlite3.IntegrityError:
                continue

def register_user(tg_user):
    pid = public_id_for(tg_user.id)
    with db() as con:
        con.execute(
            "UPDATE users SET first_name=?, username=? WHERE user_id=?",
            (tg_user.first_name or "", tg_user.username or "", tg_user.id)
        )
    return pid

def get_user_plans(user_id):
    with db() as con:
        rows = con.execute(
            "SELECT plan FROM user_plans WHERE user_id=? AND active=1",
            (user_id,)
        ).fetchall()
    return [r["plan"] for r in rows]

def grant_user_plan(user_id, plan):
    with db() as con:
        con.execute(
            "INSERT INTO user_plans(user_id,plan,active,updated_at) VALUES(?,?,1,?) "
            "ON CONFLICT(user_id,plan) DO UPDATE SET active=1,updated_at=excluded.updated_at",
            (user_id, plan, int(time.time()))
        )

def get_onlyfans_link():
    with db() as con:
        row = con.execute("SELECT value FROM settings WHERE key='onlyfans_link'").fetchone()
    return (row["value"] if row and row["value"] else ONLYFANS_INVITE_LINK).strip()

def get_private_channel_id():
    with db() as con:
        row = con.execute("SELECT value FROM settings WHERE key='private_channel_id'").fetchone()
    return (row["value"] if row and row["value"] else PRIVATE_CHANNEL_ID).strip()

def is_admin(user_id):
    return int(user_id) in ADMIN_IDS

# ----------------------------- PRIVATE CHANNEL MEDIA PARSER ------------

def normalize_chat_id(raw_cid):
    s = str(raw_cid or "").strip()
    if not s:
        return None
    if s.startswith("-100"):
        return int(s) if s[4:].isdigit() else None
    if s.startswith("-"):
        return int(s) if s[1:].isdigit() else None
    if s.isdigit():
        return int("-100" + s)
    return None

def parse_channel_media_refs(raw_text):
    """
    Parses Private Channel post links / ranges into [(chat_id, [msg_ids...]), ...].
    Supports:
      - https://t.me/c/1234567890/15
      - https://t.me/c/1234567890/15?single
      - https://t.me/c/1234567890/15-22  (Album / Media Group range)
      - https://t.me/c/1234567890/15 - https://t.me/c/1234567890/22
      - 15 or 15-22 (if default private_channel_id is configured)
    """
    if not raw_text:
        return []

    default_cid = normalize_chat_id(get_private_channel_id())
    tokens = [
        tok.strip()
        for line in raw_text.splitlines()
        for tok in line.split(",")
        if tok.strip()
    ]

    grouped = []

    def add_msgs(cid, msg_ids):
        if not cid or not msg_ids:
            return
        if grouped and grouped[-1][0] == cid:
            for m in msg_ids:
                if m not in grouped[-1][1]:
                    grouped[-1][1].append(m)
        else:
            dedup = []
            for m in msg_ids:
                if m not in dedup:
                    dedup.append(m)
            grouped.append((cid, dedup))

    for tok in tokens:
        clean = tok.split("?")[0].strip()

        # Range of two full t.me/c links: https://t.me/c/123/10 - https://t.me/c/123/18
        m_two = re.match(
            r"^https?://t\.me/c/(\d+)/(\d+)\s*[-~]\s*https?://t\.me/c/(\d+)/(\d+)$",
            clean
        )
        if m_two and m_two.group(1) == m_two.group(3):
            cid = normalize_chat_id(m_two.group(1))
            a, b = int(m_two.group(2)), int(m_two.group(4))
            lo, hi = min(a, b), max(a, b)
            if hi - lo <= 100:
                add_msgs(cid, list(range(lo, hi + 1)))
            continue

        # Single t.me/c link or range: https://t.me/c/123/10 or https://t.me/c/123/10-18
        m_link = re.match(r"^https?://t\.me/c/(\d+)/(\d+)(?:\s*[-~]\s*(\d+))?$", clean)
        if m_link:
            cid = normalize_chat_id(m_link.group(1))
            start_id = int(m_link.group(2))
            end_id = int(m_link.group(3)) if m_link.group(3) else start_id
            lo, hi = min(start_id, end_id), max(start_id, end_id)
            if hi - lo <= 100:
                add_msgs(cid, list(range(lo, hi + 1)))
            continue

        # Plain message id or range using default private channel: 10 or 10-18
        m_num = re.match(r"^(\d+)(?:\s*[-~]\s*(\d+))?$", clean)
        if m_num and default_cid:
            start_id = int(m_num.group(1))
            end_id = int(m_num.group(2)) if m_num.group(2) else start_id
            lo, hi = min(start_id, end_id), max(start_id, end_id)
            if hi - lo <= 100:
                add_msgs(default_cid, list(range(lo, hi + 1)))
            continue

    return grouped

# ----------------------------- MINI APP --------------------------------

app = Flask(__name__)

HTML = """
<!doctype html>
<html lang="my">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no">
<title>ONYX STORE</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
:root{
  color-scheme:dark;
  --bg:#050505;
  --surface:#0c0c0c;
  --card:#111111;
  --card2:#171717;
  --line:#282828;
  --line-bright:#464646;
  --white:#ffffff;
  --soft:#dcdcdc;
  --muted:#8d8d8d;
}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{
  margin:0;
  padding:0;
  background:var(--bg);
  color:var(--white);
  font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;
  min-height:100vh;
}
button{
  border:1px solid var(--white);
  border-radius:12px;
  padding:11px 14px;
  background:var(--white);
  color:var(--bg);
  font-weight:700;
  font-size:13px;
  cursor:pointer;
}
button:active{transform:scale(0.99)}
button.ghost{
  background:var(--card);
  color:var(--white);
  border:1px solid var(--line);
}
button.locked{
  background:#121212;
  color:#b0b0b0;
  border:1px solid #2e2e2e;
}
button.sm{
  padding:8px 11px;
  font-size:12px;
  border-radius:10px;
}
header{
  padding:16px 16px 12px;
  display:flex;
  align-items:center;
  justify-content:space-between;
  gap:10px;
  background:var(--bg);
  border-bottom:1px solid #191919;
}
.profile-left{
  display:flex;
  align-items:center;
  gap:11px;
  min-width:0;
  flex:1;
}
.avatar{
  width:48px;
  height:48px;
  border-radius:50%;
  object-fit:cover;
  background:#151515;
  border:1px solid #3c3c3c;
  flex:none;
}
.user-info{min-width:0;flex:1}
.user-name{
  color:var(--white);
  font-size:15px;
  font-weight:700;
  white-space:nowrap;
  overflow:hidden;
  text-overflow:ellipsis;
}
.user-id{
  color:var(--muted);
  font-size:11px;
  margin-top:2px;
  letter-spacing:0.3px;
}
.user-plans{
  color:var(--soft);
  font-size:11px;
  margin-top:2px;
  font-weight:600;
}
.top-actions{
  display:flex;
  align-items:center;
  gap:8px;
  flex:none;
}
.admin-pill{
  padding:10px 11px;
  border-radius:12px;
  background:var(--card);
  color:var(--white);
  border:1px solid #444;
  font-size:12px;
  font-weight:700;
  display:none;
}
.admin-pill.visible{display:inline-flex;align-items:center;gap:4px}
.admin-pill.active-mode{
  background:var(--white);
  color:var(--bg);
  border-color:var(--white);
}
.cart-btn{
  width:44px;
  height:44px;
  border-radius:13px;
  background:var(--card);
  color:var(--white);
  border:1px solid #3a3a3a;
  display:flex;
  align-items:center;
  justify-content:center;
  font-size:17px;
  padding:0;
}
.tabs{
  display:grid;
  grid-template-columns:1fr 1fr;
  gap:8px;
  padding:12px 16px 8px;
  background:var(--bg);
}
.tab{
  background:var(--card);
  color:#9c9c9c;
  border:1px solid var(--line);
  border-radius:12px;
  padding:11px 10px;
  font-size:13px;
}
.tab.active{
  background:var(--white);
  color:var(--bg);
  border-color:var(--white);
}
main{padding:8px 16px 40px}
.page{display:none}
.page.active{display:block}
.hidden{display:none!important}
.code-list{display:flex;flex-direction:column;gap:16px}
.code-card{
  background:var(--card);
  border:1px solid var(--line);
  border-radius:18px;
  overflow:hidden;
}
.cover-16-9{
  width:100%;
  aspect-ratio:16/9;
  object-fit:cover;
  display:block;
  background:#171717;
}
.card-body{padding:13px 14px 14px}
.code-meta{
  color:var(--muted);
  font-size:11px;
  margin-bottom:6px;
  font-weight:700;
}
.caption{
  color:var(--soft);
  font-size:13px;
  line-height:1.5;
  margin:0 0 12px;
  white-space:pre-wrap;
  word-break:break-word;
}
.girl-grid{
  display:grid;
  grid-template-columns:repeat(2,minmax(0,1fr));
  gap:12px;
}
.girl-card{
  background:var(--card);
  border:1px solid var(--line);
  border-radius:16px;
  overflow:hidden;
}
.cover-1-1{
  width:100%;
  aspect-ratio:1/1;
  object-fit:cover;
  display:block;
  background:#171717;
}
.girl-body{padding:10px 11px 12px}
.girl-name{
  color:var(--white);
  font-size:13px;
  font-weight:700;
  margin:0;
  white-space:nowrap;
  overflow:hidden;
  text-overflow:ellipsis;
}
.plan-stage{touch-action:pan-y;user-select:none}
.plan-card-4-3{
  width:100%;
  aspect-ratio:4/3;
  min-height:255px;
  background:var(--card);
  border:1px solid var(--line-bright);
  border-radius:20px;
  padding:18px;
  display:flex;
  flex-direction:column;
  justify-content:space-between;
}
.plan-top{
  display:flex;
  align-items:baseline;
  justify-content:space-between;
  gap:8px;
  border-bottom:1px solid #262626;
  padding-bottom:10px;
}
.plan-title{font-size:18px;font-weight:800;color:var(--white)}
.plan-price{font-size:18px;font-weight:800;color:var(--white)}
.plan-desc{
  margin:12px 0;
  display:flex;
  flex-direction:column;
  gap:8px;
  font-size:13px;
  line-height:1.5;
  color:var(--soft);
}
.plan-nav{display:flex;justify-content:space-between;gap:10px}
.dots{display:flex;justify-content:center;gap:7px;margin:12px 0 14px}
.dot{width:7px;height:7px;border-radius:50%;background:#3a3a3a}
.dot.active{background:var(--white)}
.section-head{
  font-size:14px;
  font-weight:700;
  color:var(--white);
  margin:6px 0 12px;
}
.box-list{display:flex;flex-direction:column;gap:10px;margin-bottom:14px}
.select-box{
  background:var(--card);
  border:1px solid var(--line);
  border-radius:14px;
  padding:13px 14px;
  display:flex;
  align-items:center;
  justify-content:space-between;
  cursor:pointer;
}
.select-box.selected{border-color:var(--white);background:var(--card2)}
.box-sub{font-size:12px;color:var(--muted);margin-top:3px}
.info-box{
  background:var(--card);
  border:1px solid var(--line);
  border-radius:14px;
  padding:13px 14px;
  font-size:13px;
  line-height:1.6;
  color:var(--soft);
  white-space:pre-line;
  margin-bottom:14px;
}
.receipt-box{
  background:var(--card);
  border:1px solid var(--line);
  border-radius:16px;
  padding:14px;
  margin-bottom:14px;
}
.receipt-preview{
  width:100%;
  max-height:260px;
  object-fit:contain;
  background:#080808;
  border-radius:12px;
  border:1px solid #262626;
  margin-top:10px;
  display:none;
}
.receipt-preview.show{display:block}
.admin-menu{
  display:grid;
  grid-template-columns:1fr 1fr;
  gap:9px;
  margin-bottom:14px;
}
.admin-tool-btn{
  background:var(--card);
  color:var(--white);
  border:1px solid var(--line);
  border-radius:13px;
  padding:12px 10px;
  font-size:12px;
  text-align:center;
}
.admin-tool-btn.active{
  background:var(--white);
  color:var(--bg);
  border-color:var(--white);
}
.panel-box{
  background:var(--card);
  border:1px solid var(--line);
  border-radius:18px;
  padding:15px;
  margin-bottom:14px;
}
.field-label{
  display:block;
  font-size:12px;
  color:var(--soft);
  font-weight:700;
  margin:10px 0 5px;
}
.field-label:first-child{margin-top:0}
.hint-text{
  font-size:11px;
  color:var(--muted);
  margin-top:5px;
  line-height:1.45;
}
.input, .textarea, .select{
  width:100%;
  background:#090909;
  color:var(--white);
  border:1px solid #303030;
  border-radius:12px;
  padding:11px 12px;
  font-size:13px;
  font-family:inherit;
}
.input:focus, .textarea:focus, .select:focus{
  outline:none;
  border-color:var(--white);
}
.textarea{min-height:82px;resize:vertical}
.file-status{
  font-size:11px;
  color:var(--muted);
  margin-top:6px;
  word-break:break-all;
}
.pay-card{
  background:#0a0a0a;
  border:1px solid #2b2b2b;
  border-radius:14px;
  padding:12px;
  margin-bottom:10px;
}
.pay-img{
  width:100%;
  max-height:240px;
  object-fit:contain;
  background:#050505;
  border-radius:10px;
  border:1px solid #222;
  margin:8px 0;
  display:block;
}
.pay-actions{display:flex;gap:8px;margin-top:8px}
.empty{
  color:var(--muted);
  font-size:13px;
  text-align:center;
  padding:26px 12px;
  border:1px dashed #252525;
  border-radius:16px;
}
.toast{
  position:fixed;
  left:16px;
  right:16px;
  bottom:14px;
  background:#191919;
  color:var(--white);
  border:1px solid #484848;
  border-radius:12px;
  padding:11px 14px;
  font-size:12px;
  text-align:center;
  z-index:99;
  display:none;
}
.toast.show{display:block}
</style>
</head>
<body>

<header>
  <div class="profile-left">
    <img id="avatar" class="avatar" src="" alt="Profile">
    <div class="user-info">
      <div id="user-name" class="user-name">Telegram User</div>
      <div id="user-id" class="user-id">ID: ---------</div>
      <div id="user-plans" class="user-plans">Plan: None</div>
    </div>
  </div>
  <div class="top-actions">
    <button id="admin-btn" class="admin-pill" onclick="toggleAdminPanel()">🛡️ Admin</button>
    <button class="cart-btn" onclick="openPlansPage()" title="Plan ဝယ်မည်">🛒</button>
  </div>
</header>

<div id="store-tabs" class="tabs">
  <button id="tab-codes" class="tab active" onclick="switchTab('codes')">Codes</button>
  <button id="tab-onlyfans" class="tab" onclick="switchTab('onlyfans')">Onlyfans Girl List</button>
</div>

<main>
  <!-- MAIN STORE -->
  <section id="page-catalog" class="page active">
    <div id="panel-codes" class="code-list"></div>
    <div id="panel-onlyfans" class="girl-grid hidden"></div>
  </section>

  <!-- PLANS SWIPE PAGE (4:3 CARD) -->
  <section id="page-plans" class="page">
    <div class="section-head">Plan များ ရွေးချယ်ရန် (ဘယ်/ညာ ဆွဲကြည့်ပါ)</div>
    <div id="plan-stage" class="plan-stage">
      <div id="plan-card" class="plan-card-4-3"></div>
    </div>
    <div id="plan-dots" class="dots"></div>
    <button style="width:100%" onclick="openCheckoutBox()">Plan ဝယ်ယူမည်</button>
    <button class="ghost" style="width:100%;margin-top:9px" onclick="backToCatalog()">ပြန်ထွက်မည်</button>
  </section>

  <!-- PLAN SELECTION BOX -->
  <section id="page-checkout" class="page">
    <div class="section-head">ဝယ်ယူမည့် Plan ကို ရွေးချယ်ပါ</div>
    <div id="plan-boxes" class="box-list"></div>
    <button style="width:100%" onclick="proceedToPayment()">ငွေချေမည်</button>
    <button class="ghost" style="width:100%;margin-top:9px" onclick="showPage('plans')">နောက်သို့</button>
  </section>

  <!-- PAYMENT & IN-APP RECEIPT UPLOAD -->
  <section id="page-payment" class="page">
    <div class="section-head">ငွေပေးချေမှု နှင့် ပြေစာတင်ရန်</div>
    <div id="payment-details" class="info-box"></div>

    <div class="receipt-box">
      <label class="field-label" style="margin-top:0">ငွေလွှဲပြေစာ Screenshot ပုံ တင်ရန်</label>
      <input id="receipt-file-input" type="file" accept="image/*" style="display:none" onchange="onReceiptSelected(this)">
      <button type="button" class="ghost" style="width:100%" onclick="document.getElementById('receipt-file-input').click()">
        🧾 ပြေစာပုံ ရွေးချယ်မည်
      </button>
      <div id="receipt-file-status" class="file-status">ပြေစာပုံ မရွေးရသေးပါ။</div>
      <img id="receipt-preview" class="receipt-preview" alt="Receipt Preview">
      <button id="submit-receipt-btn" type="button" style="width:100%;margin-top:12px" onclick="submitReceipt()">
        ပြေစာတင်မည်
      </button>
    </div>

    <button class="ghost" style="width:100%" onclick="showPage('checkout')">နောက်သို့</button>
  </section>

  <!-- IN-APP ADMIN PANEL -->
  <section id="page-admin" class="page">
    <div class="section-head">🛡️ ONYX ADMIN PANEL</div>

    <div class="admin-menu">
      <button id="atool-add_code" class="admin-tool-btn active" onclick="selectAdminTool('add_code')">➕ Codes တင်မည်</button>
      <button id="atool-add_of" class="admin-tool-btn" onclick="selectAdminTool('add_of')">➕ Onlyfans တင်မည်</button>
      <button id="atool-edit_code" class="admin-tool-btn" onclick="selectAdminTool('edit_code')">✏️ Codes ပြင်မည်</button>
      <button id="atool-edit_of" class="admin-tool-btn" onclick="selectAdminTool('edit_of')">✏️ Onlyfans ပြင်မည်</button>
      <button id="atool-manual_plan" class="admin-tool-btn" onclick="selectAdminTool('manual_plan')">👤 Manual Plan ထည့်မည်</button>
      <button id="atool-payments" class="admin-tool-btn" onclick="selectAdminTool('payments')">🧾 SS စစ်ဆေးရန်</button>
    </div>

    <!-- 1. ADD CODE -->
    <div id="form-add_code" class="panel-box admin-form">
      <div class="section-head" style="margin-top:0">Codes တင်မည်</div>
      <label class="field-label">Code Number</label>
      <input id="add-code-num" class="input" placeholder="ဥပမာ - 101">

      <label class="field-label">Cover Picture</label>
      <input id="add-code-cover-file" type="file" accept="image/*" style="display:none" onchange="uploadCoverFile(this, 'add-code-cover-id', 'add-code-cover-status')">
      <button type="button" class="ghost sm" onclick="document.getElementById('add-code-cover-file').click()">📷 Cover Photo ရွေးမည်</button>
      <input id="add-code-cover-id" class="input" style="margin-top:7px" placeholder="Photo file_id သို့မဟုတ် image link">
      <div id="add-code-cover-status" class="file-status"></div>

      <label class="field-label">Caption</label>
      <textarea id="add-code-caption" class="textarea" placeholder="Caption ရေးပါ..."></textarea>

      <label class="field-label">Private Channel Post / Album Links</label>
      <textarea id="add-code-links" class="textarea" placeholder="https://t.me/c/1234567890/15&#10;https://t.me/c/1234567890/16-24"></textarea>
      <div class="hint-text">Private Channel ထဲက Photo, Video, Album post link များထည့်ပါ (Album ဆိုလျှင် အစ-အဆုံး e.g. .../16-24 ထည့်နိုင်ပါသည်)။ User ကြည့်သည့်အခါ link မပို့ဘဲ media ဖိုင်များကို တိုက်ရိုက်ပို့ပေးပါမည်။</div>

      <button style="width:100%;margin-top:12px" onclick="submitAddCode()">တင်မည်</button>
    </div>

    <!-- 2. ADD ONLYFANS -->
    <div id="form-add_of" class="panel-box admin-form hidden">
      <div class="section-head" style="margin-top:0">Onlyfans Girl တင်မည်</div>
      <label class="field-label">Name</label>
      <input id="add-of-name" class="input" placeholder="Name ထည့်ပါ">

      <label class="field-label">Cover Picture</label>
      <input id="add-of-cover-file" type="file" accept="image/*" style="display:none" onchange="uploadCoverFile(this, 'add-of-cover-id', 'add-of-cover-status')">
      <button type="button" class="ghost sm" onclick="document.getElementById('add-of-cover-file').click()">📷 Cover Photo ရွေးမည်</button>
      <input id="add-of-cover-id" class="input" style="margin-top:7px" placeholder="Photo file_id သို့မဟုတ် image link">
      <div id="add-of-cover-status" class="file-status"></div>

      <button style="width:100%;margin-top:12px" onclick="submitAddOnlyfans()">တင်မည်</button>
    </div>

    <!-- 3. EDIT CODE -->
    <div id="form-edit_code" class="panel-box admin-form hidden">
      <div class="section-head" style="margin-top:0">Codes ပြင်မည်</div>
      <label class="field-label">ပြင်မည့် Code Number</label>
      <div style="display:flex;gap:8px">
        <input id="edit-code-lookup" class="input" placeholder="ပြင်မည့် Code number">
        <button type="button" class="ghost sm" style="flex:none" onclick="loadCodeForEdit()">ရှာမည်</button>
      </div>

      <label class="field-label">Code Number အသစ်</label>
      <input id="edit-code-new-num" class="input" placeholder="Code number">

      <label class="field-label">Cover Picture အသစ်</label>
      <input id="edit-code-cover-file" type="file" accept="image/*" style="display:none" onchange="uploadCoverFile(this, 'edit-code-cover-id', 'edit-code-cover-status')">
      <button type="button" class="ghost sm" onclick="document.getElementById('edit-code-cover-file').click()">📷 Cover Photo အသစ်ရွေးမည်</button>
      <input id="edit-code-cover-id" class="input" style="margin-top:7px" placeholder="Photo file_id သို့မဟုတ် image link">
      <div id="edit-code-cover-status" class="file-status"></div>

      <label class="field-label">Caption အသစ်</label>
      <textarea id="edit-code-caption" class="textarea" placeholder="Caption အသစ်..."></textarea>

      <label class="field-label">Private Channel Post / Album Links အသစ်</label>
      <textarea id="edit-code-links" class="textarea" placeholder="https://t.me/c/1234567890/15&#10;https://t.me/c/1234567890/16-24"></textarea>

      <button style="width:100%;margin-top:12px" onclick="submitEditCode()">ပြင်မည်</button>
    </div>

    <!-- 4. EDIT ONLYFANS -->
    <div id="form-edit_of" class="panel-box admin-form hidden">
      <div class="section-head" style="margin-top:0">Onlyfans ပြင်မည်</div>
      <label class="field-label">ပြင်မည့် Name</label>
      <div style="display:flex;gap:8px">
        <input id="edit-of-lookup" class="input" placeholder="လက်ရှိ Name">
        <button type="button" class="ghost sm" style="flex:none" onclick="loadOfForEdit()">ရှာမည်</button>
      </div>

      <label class="field-label">Name အသစ်</label>
      <input id="edit-of-new-name" class="input" placeholder="Name အသစ်">

      <label class="field-label">Cover Picture အသစ်</label>
      <input id="edit-of-cover-file" type="file" accept="image/*" style="display:none" onchange="uploadCoverFile(this, 'edit-of-cover-id', 'edit-of-cover-status')">
      <button type="button" class="ghost sm" onclick="document.getElementById('edit-of-cover-file').click()">📷 Cover Photo အသစ်ရွေးမည်</button>
      <input id="edit-of-cover-id" class="input" style="margin-top:7px" placeholder="Photo file_id သို့မဟုတ် image link">
      <div id="edit-of-cover-status" class="file-status"></div>

      <button style="width:100%;margin-top:12px" onclick="submitEditOnlyfans()">ပြင်မည်</button>
    </div>

    <!-- 5. MANUAL PLAN -->
    <div id="form-manual_plan" class="panel-box admin-form hidden">
      <div class="section-head" style="margin-top:0">Manual Plan ထည့်ပေးရန်</div>
      <label class="field-label">User ID (Telegram ID သို့မဟုတ် 9-digit ID)</label>
      <input id="manual-user-id" class="input" placeholder="ဥပမာ - 7519707454 သို့မဟုတ် 123456789">

      <label class="field-label">Plan ရွေးချယ်ပါ</label>
      <select id="manual-plan-select" class="select">
        <option value="VIP">VIP (30000ks)</option>
        <option value="VVIP">VVIP (50000ks)</option>
        <option value="Onlyfans">Onlyfans (50000ks)</option>
      </select>

      <button style="width:100%;margin-top:12px" onclick="submitManualPlan()">Plan ထည့်ပေးမည်</button>
    </div>

    <!-- 6. PAYMENTS REVIEW -->
    <div id="form-payments" class="panel-box admin-form hidden">
      <div class="section-head" style="margin-top:0">Pending Screenshot များ</div>
      <div id="payments-list"></div>
    </div>

    <button class="ghost" style="width:100%" onclick="backToCatalog()">Store သို့ ပြန်သွားမည်</button>
  </section>
</main>

<div id="toast" class="toast"></div>

<script>
const tg = window.Telegram?.WebApp;
tg?.ready();
tg?.expand();

const tgUser = tg?.initDataUnsafe?.user || {};
const PLANS_DATA = [
  {
    key: "VIP",
    title: "VIP Plan",
    priceText: "30000ks",
    desc: [
      "• Local leak တွေတစ်ဝကြီးကြည့်လို့ရမယ်။",
      "• Full backup ရှိတာမလို့ ပျက်မာစိတ်ပူစရာမလို။",
      "• Backup ကြေးတစ်လတစ်ထောင်ပေးသွင်းရမယ်။"
    ]
  },
  {
    key: "VVIP",
    title: "VVIP Plan",
    priceText: "50000ks",
    desc: [
      "• Local leak တွေတစ်ဝကြီးကြည့်လို့ရမယ်။",
      "• Save open မလို့ save ထားလို့ရမယ်။",
      "• Full backup ရှိတာမလို့ ပျက်မာစိတ်ပူစရာမလို။",
      "• Backup ကြေးတစ်လတစ်ထောင်ပေးသွင်းရမယ်။"
    ]
  },
  {
    key: "Onlyfans",
    title: "Onlyfans Plan",
    priceText: "50000ks",
    desc: [
      "• Onlyfans တွေတစ်ဝကြီးကြည့်လို့ရမယ်။",
      "• Full backup ရှိတာမလို့ ပျက်မာစိတ်ပူစရာမလို။",
      "• Backup ကြေးတစ်လတစ်ထောင်ပေးသွင်းရမယ်။"
    ]
  }
];

let planIdx = 0;
let selectedPlan = "VIP";
let userPlans = [];
let isAdminUser = false;
let currentAdminTool = "add_code";
let touchStartX = 0;
let selectedReceiptFile = null;

function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(window._toastTimer);
  window._toastTimer = setTimeout(() => el.classList.remove("show"), 2800);
}

function showPage(name) {
  document.querySelectorAll(".page").forEach(p => p.classList.remove("active"));
  document.getElementById("page-" + name).classList.add("active");
  document.getElementById("store-tabs").classList.toggle("hidden", name !== "catalog");
  document.getElementById("admin-btn").classList.toggle("active-mode", name === "admin");
}

function backToCatalog() {
  showPage("catalog");
}

function toggleAdminPanel() {
  if (!isAdminUser) {
    showToast("Admin သာ အသုံးပြုနိုင်ပါသည်။");
    return;
  }
  const adminPage = document.getElementById("page-admin");
  if (adminPage.classList.contains("active")) {
    showPage("catalog");
  } else {
    showPage("admin");
    selectAdminTool(currentAdminTool);
  }
}

function selectAdminTool(tool) {
  currentAdminTool = tool;
  document.querySelectorAll(".admin-tool-btn").forEach(b => b.classList.remove("active"));
  document.getElementById("atool-" + tool)?.classList.add("active");
  document.querySelectorAll(".admin-form").forEach(f => f.classList.add("hidden"));
  document.getElementById("form-" + tool)?.classList.remove("hidden");
  if (tool === "payments") {
    loadPendingPayments();
  }
}

function openPlansPage() {
  renderPlanCard();
  showPage("plans");
}

function openCheckoutBox() {
  selectedPlan = PLANS_DATA[planIdx].key;
  renderPlanBoxes();
  showPage("checkout");
}

function switchTab(tab) {
  const isCodes = tab === "codes";
  document.getElementById("tab-codes").classList.toggle("active", isCodes);
  document.getElementById("tab-onlyfans").classList.toggle("active", !isCodes);
  document.getElementById("panel-codes").classList.toggle("hidden", !isCodes);
  document.getElementById("panel-onlyfans").classList.toggle("hidden", isCodes);
}

function renderPlanCard() {
  const p = PLANS_DATA[planIdx];
  document.getElementById("plan-card").innerHTML = `
    <div>
      <div class="plan-top">
        <span class="plan-title">${esc(p.title)}</span>
        <span class="plan-price">${esc(p.priceText)}</span>
      </div>
      <div class="plan-desc">
        ${p.desc.map(line => `<div>${esc(line)}</div>`).join("")}
      </div>
    </div>
    <div class="plan-nav">
      <button class="ghost" onclick="prevPlan()">‹ ဘယ်သို့</button>
      <button class="ghost" onclick="nextPlan()">ညာသို့ ›</button>
    </div>
  `;
  document.getElementById("plan-dots").innerHTML = PLANS_DATA
    .map((_, i) => `<span class="dot ${i === planIdx ? "active" : ""}"></span>`)
    .join("");
}

function prevPlan() {
  planIdx = (planIdx + PLANS_DATA.length - 1) % PLANS_DATA.length;
  renderPlanCard();
}

function nextPlan() {
  planIdx = (planIdx + 1) % PLANS_DATA.length;
  renderPlanCard();
}

const stage = document.getElementById("plan-stage");
stage.addEventListener("touchstart", e => {
  touchStartX = e.changedTouches[0].screenX;
}, { passive: true });
stage.addEventListener("touchend", e => {
  const dx = e.changedTouches[0].screenX - touchStartX;
  if (Math.abs(dx) > 40) {
    if (dx < 0) nextPlan();
    else prevPlan();
  }
}, { passive: true });

function renderPlanBoxes() {
  document.getElementById("plan-boxes").innerHTML = PLANS_DATA.map(p => {
    const active = selectedPlan === p.key;
    return `
      <div class="select-box ${active ? "selected" : ""}" onclick="pickPlan('${p.key}')">
        <div>
          <b>${esc(p.title)}</b>
          <div class="box-sub">${esc(p.priceText)}</div>
        </div>
        <div>${active ? "●" : "○"}</div>
      </div>
    `;
  }).join("");
}

function pickPlan(key) {
  selectedPlan = key;
  renderPlanBoxes();
}

function resetReceiptForm() {
  selectedReceiptFile = null;
  const inp = document.getElementById("receipt-file-input");
  if (inp) inp.value = "";
  const st = document.getElementById("receipt-file-status");
  if (st) st.textContent = "ပြေစာပုံ မရွေးရသေးပါ။";
  const prev = document.getElementById("receipt-preview");
  if (prev) {
    prev.src = "";
    prev.classList.remove("show");
  }
}

async function proceedToPayment() {
  const res = await fetch("/api/payment-info", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      initData: tg?.initData || "",
      plan: selectedPlan
    })
  });
  const data = await res.json();
  if (!res.ok) {
    showToast(data.error || "ဆက်လုပ်၍မရပါ");
    return;
  }
  resetReceiptForm();
  const chosen = PLANS_DATA.find(x => x.key === selectedPlan);
  document.getElementById("payment-details").textContent =
    `ရွေးချယ်ထားသော Plan: ${chosen.title} (${chosen.priceText})\n\n${data.payment_text}`;
  showPage("payment");
}

function onReceiptSelected(inputEl) {
  const file = inputEl.files?.[0];
  if (!file) return;
  selectedReceiptFile = file;
  document.getElementById("receipt-file-status").textContent = "ရွေးထားသော ပုံ: " + file.name;
  const prev = document.getElementById("receipt-preview");
  prev.src = URL.createObjectURL(file);
  prev.classList.add("show");
}

async function submitReceipt() {
  if (!selectedReceiptFile) {
    showToast("ပြေစာပုံ အရင်ရွေးချယ်ပါ။");
    return;
  }
  const btn = document.getElementById("submit-receipt-btn");
  btn.disabled = true;
  btn.textContent = "တင်နေပါသည်...";
  try {
    const fd = new FormData();
    fd.append("initData", tg?.initData || "");
    fd.append("plan", selectedPlan);
    fd.append("receipt", selectedReceiptFile);

    const res = await fetch("/api/payment/upload", {
      method: "POST",
      body: fd
    });
    const data = await res.json();
    if (!res.ok) {
      showToast(data.error || "ပြေစာတင်၍ မရပါ။");
      return;
    }
    resetReceiptForm();
    showToast("✅ ပြေစာတင်ပြီးပါပြီ။ Admin မှ စစ်ဆေးပေးပါမည်။");
    showPage("catalog");
  } catch (err) {
    showToast("Network error ဖြစ်နေပါသည်။");
  } finally {
    btn.disabled = false;
    btn.textContent = "ပြေစာတင်မည်";
  }
}

function handleLockedClick() {
  showToast("Plan ဝယ်ယူသူများသာ ကြည့်ရှုနိုင်ပါမည်");
  openPlansPage();
}

async function handleViewCode(codeNumber, allowed) {
  if (!allowed) {
    handleLockedClick();
    return;
  }
  showToast(`Code #${codeNumber} ၏ Photo/Video များကို Telegram ထဲသို့ ပို့ပေးနေပါသည်...`);
  try {
    const res = await fetch("/api/codes/deliver", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        initData: tg?.initData || "",
        number: codeNumber
      })
    });
    const data = await res.json();
    if (!res.ok) {
      showToast(data.error || "ပို့၍မရပါ။");
      return;
    }
    showToast(`✅ Code #${codeNumber} ကို Telegram Chat ထဲသို့ ပို့ပြီးပါပြီ။`);
  } catch (e) {
    if (tg?.sendData) {
      tg.sendData(JSON.stringify({ action: "open_code", number: codeNumber }));
    } else {
      showToast("Network error ဖြစ်နေပါသည်။");
    }
  }
}

async function uploadCoverFile(inputEl, targetInputId, statusId) {
  const file = inputEl.files?.[0];
  if (!file) return;
  const statusEl = document.getElementById(statusId);
  statusEl.textContent = "Uploading...";
  const fd = new FormData();
  fd.append("initData", tg?.initData || "");
  fd.append("photo", file);
  const res = await fetch("/api/admin/upload-cover", { method: "POST", body: fd });
  const data = await res.json();
  if (!res.ok) {
    statusEl.textContent = "Upload မအောင်မြင်ပါ";
    showToast(data.error || "Upload failed");
    return;
  }
  document.getElementById(targetInputId).value = data.file_id;
  statusEl.textContent = "Uploaded: " + data.file_id;
  showToast("Cover Photo တင်ပြီးပါပြီ။");
}

async function submitAddCode() {
  const body = {
    initData: tg?.initData || "",
    code_number: document.getElementById("add-code-num").value.trim(),
    cover: document.getElementById("add-code-cover-id").value.trim(),
    caption: document.getElementById("add-code-caption").value,
    media_link: document.getElementById("add-code-links").value.trim(),
  };
  const res = await fetch("/api/admin/codes/add", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body)
  });
  const data = await res.json();
  if (!res.ok) { showToast(data.error || "Error"); return; }
  document.getElementById("add-code-num").value = "";
  document.getElementById("add-code-cover-id").value = "";
  document.getElementById("add-code-caption").value = "";
  document.getElementById("add-code-links").value = "";
  document.getElementById("add-code-cover-status").textContent = "";
  showToast("Code တင်ပြီးပါပြီ။");
  await initStore();
}

async function submitAddOnlyfans() {
  const body = {
    initData: tg?.initData || "",
    name: document.getElementById("add-of-name").value.trim(),
    cover: document.getElementById("add-of-cover-id").value.trim(),
  };
  const res = await fetch("/api/admin/onlyfans/add", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body)
  });
  const data = await res.json();
  if (!res.ok) { showToast(data.error || "Error"); return; }
  document.getElementById("add-of-name").value = "";
  document.getElementById("add-of-cover-id").value = "";
  document.getElementById("add-of-cover-status").textContent = "";
  showToast("Onlyfans တင်ပြီးပါပြီ။");
  await initStore();
}

async function loadCodeForEdit() {
  const num = document.getElementById("edit-code-lookup").value.trim();
  if (!num) { showToast("Code number ထည့်ပါ။"); return; }
  const res = await fetch(`/api/admin/codes/get?initData=${encodeURIComponent(tg?.initData || "")}&code_number=${encodeURIComponent(num)}`);
  const data = await res.json();
  if (!res.ok) { showToast(data.error || "ရှာမတွေ့ပါ"); return; }
  document.getElementById("edit-code-new-num").value = data.code.code_number;
  document.getElementById("edit-code-cover-id").value = data.code.cover_file_id;
  document.getElementById("edit-code-caption").value = data.code.caption;
  document.getElementById("edit-code-links").value = data.code.media_link;
  showToast("Code အချက်အလက် ခေါ်ယူပြီးပါပြီ။");
}

async function submitEditCode() {
  const lookup = document.getElementById("edit-code-lookup").value.trim();
  const newNum = document.getElementById("edit-code-new-num").value.trim() || lookup;
  const body = {
    initData: tg?.initData || "",
    old_code_number: lookup,
    code_number: newNum,
    cover: document.getElementById("edit-code-cover-id").value.trim(),
    caption: document.getElementById("edit-code-caption").value,
    media_link: document.getElementById("edit-code-links").value.trim(),
  };
  const res = await fetch("/api/admin/codes/edit", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body)
  });
  const data = await res.json();
  if (!res.ok) { showToast(data.error || "Error"); return; }
  showToast("Code ပြင်ပြီးပါပြီ။");
  await initStore();
}

async function loadOfForEdit() {
  const name = document.getElementById("edit-of-lookup").value.trim();
  if (!name) { showToast("Name ထည့်ပါ။"); return; }
  const res = await fetch(`/api/admin/onlyfans/get?initData=${encodeURIComponent(tg?.initData || "")}&name=${encodeURIComponent(name)}`);
  const data = await res.json();
  if (!res.ok) { showToast(data.error || "ရှာမတွေ့ပါ"); return; }
  document.getElementById("edit-of-new-name").value = data.item.name;
  document.getElementById("edit-of-cover-id").value = data.item.cover_file_id;
  showToast("Name အချက်အလက် ခေါ်ယူပြီးပါပြီ။");
}

async function submitEditOnlyfans() {
  const oldName = document.getElementById("edit-of-lookup").value.trim();
  const newName = document.getElementById("edit-of-new-name").value.trim();
  const cover = document.getElementById("edit-of-cover-id").value.trim();
  const body = {
    initData: tg?.initData || "",
    old_name: oldName,
    new_name: newName,
    cover: cover,
  };
  const res = await fetch("/api/admin/onlyfans/edit", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body)
  });
  const data = await res.json();
  if (!res.ok) { showToast(data.error || "Error"); return; }
  showToast("Onlyfans ပြင်ပြီးပါပြီ။");
  await initStore();
}

async function submitManualPlan() {
  const userId = document.getElementById("manual-user-id").value.trim();
  const plan = document.getElementById("manual-plan-select").value;
  const res = await fetch("/api/admin/manual-plan", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      initData: tg?.initData || "",
      user_id: userId,
      plan: plan
    })
  });
  const data = await res.json();
  if (!res.ok) { showToast(data.error || "Error"); return; }
  document.getElementById("manual-user-id").value = "";
  showToast(`${data.user_id} အတွက် ${data.plan} Plan ထည့်ပေးပြီးပါပြီ။`);
  await initStore();
}

async function loadPendingPayments() {
  const box = document.getElementById("payments-list");
  box.innerHTML = `<div class="empty">Loading...</div>`;
  const res = await fetch(`/api/admin/payments?initData=${encodeURIComponent(tg?.initData || "")}`);
  const data = await res.json();
  if (!res.ok) { box.innerHTML = `<div class="empty">${esc(data.error || "Error")}</div>`; return; }
  const items = data.payments || [];
  if (!items.length) {
    box.innerHTML = `<div class="empty">စစ်ဆေးရန် ပြေစာ မရှိပါ။</div>`;
    return;
  }
  box.innerHTML = items.map(p => `
    <div class="pay-card">
      <div><b>#${p.id}</b> — User: <b>${esc(p.user_name)}</b> (${p.user_id})</div>
      <div class="box-sub">Plan: <b>${esc(p.plan)}</b></div>
      ${p.receipt_url ? `<img class="pay-img" src="${escAttr(p.receipt_url)}" alt="Receipt">` : `<div class="box-sub">Receipt Photo</div>`}
      <div class="pay-actions">
        <button class="sm" style="flex:1" onclick="reviewPayment(${p.id}, 'approve')">✅ Approve</button>
        <button class="ghost sm" style="flex:1" onclick="reviewPayment(${p.id}, 'reject')">❌ Reject</button>
      </div>
    </div>
  `).join("");
}

async function reviewPayment(paymentId, decision) {
  const res = await fetch("/api/admin/payments/review", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      initData: tg?.initData || "",
      payment_id: paymentId,
      decision: decision
    })
  });
  const data = await res.json();
  if (!res.ok) { showToast(data.error || "Error"); return; }
  showToast(decision === "approve" ? "Approve လုပ်ပြီးပါပြီ။" : "Reject လုပ်ပြီးပါပြီ။");
  await loadPendingPayments();
  await initStore();
}

function esc(s) {
  return String(s || "").replace(/[&<>"']/g, c => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  }[c]));
}

function escAttr(s) {
  return esc(s).replace(/`/g, "");
}

async function initStore() {
  if (tgUser.first_name) {
    const fullName = tgUser.first_name + (tgUser.last_name ? " " + tgUser.last_name : "");
    document.getElementById("user-name").textContent = fullName;
  }
  if (tgUser.photo_url) {
    document.getElementById("avatar").src = tgUser.photo_url;
  }

  const res = await fetch("/api/catalog?initData=" + encodeURIComponent(tg?.initData || ""));
  const data = await res.json();

  isAdminUser = Boolean(data.is_admin);
  document.getElementById("admin-btn").classList.toggle("visible", isAdminUser);

  document.getElementById("user-id").textContent = "ID: " + (data.public_id || "---------");
  userPlans = data.plans || [];
  document.getElementById("user-plans").textContent =
    "Plan: " + (userPlans.length ? userPlans.join(", ") : "None");

  const hasAnyPlan = userPlans.length > 0;
  const codesEl = document.getElementById("panel-codes");
  const codes = data.codes || [];
  if (!codes.length) {
    codesEl.innerHTML = `<div class="empty">Codes မရှိသေးပါ။</div>`;
  } else {
    codesEl.innerHTML = codes.map(item => {
      const btnClass = hasAnyPlan ? "" : "locked";
      const btnText = hasAnyPlan ? "ကြည့်မယ်" : "🔒 ကြည့်မယ်";
      return `
        <article class="code-card">
          <img class="cover-16-9" src="${escAttr(item.cover || "")}" alt="Cover">
          <div class="card-body">
            <div class="code-meta">CODE #${esc(item.number)}</div>
            <p class="caption">${esc(item.caption)}</p>
            <button class="${btnClass}" style="width:100%" onclick="handleViewCode('${escAttr(item.number)}', ${hasAnyPlan})">${btnText}</button>
          </div>
        </article>
      `;
    }).join("");
  }

  const ofEl = document.getElementById("panel-onlyfans");
  const creators = data.creators || [];
  if (!creators.length) {
    ofEl.innerHTML = `<div class="empty" style="grid-column:1/-1">Onlyfans Girl List မရှိသေးပါ။</div>`;
  } else {
    ofEl.innerHTML = creators.map(g => `
      <article class="girl-card">
        <img class="cover-1-1" src="${escAttr(g.cover || "")}" alt="${escAttr(g.name)}">
        <div class="girl-body">
          <p class="girl-name">${esc(g.name)}</p>
        </div>
      </article>
    `).join("");
  }
}

initStore();
</script>
</body>
</html>
"""

def validate_webapp_init_data(init_data):
    if not BOT_TOKEN or not init_data:
        return None
    try:
        parsed = dict(parse_qsl(init_data, keep_blank_values=True))
        received_hash = parsed.pop("hash", None)
        if not received_hash:
            return None
        data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(parsed.items()))
        secret_key = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
        calculated = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calculated, received_hash):
            return None
        auth_date = int(parsed.get("auth_date", "0"))
        if abs(int(time.time()) - auth_date) > 86400:
            return None
        return json.loads(parsed.get("user", "{}"))
    except Exception:
        return None

def web_user_from_request():
    init_data = (
        request.args.get("initData", "")
        or (request.form.get("initData", "") if request.form else "")
        or (request.get_json(silent=True) or {}).get("initData", "")
    )
    user = validate_webapp_init_data(init_data)
    if not user or not user.get("id"):
        return None
    return user

def register_web_user(uid, user):
    class U:
        id = uid
        first_name = user.get("first_name", "")
        username = user.get("username", "")
    return register_user(U())

def upload_photo_to_telegram(data_bytes, filename="receipt.jpg", chat_id=None, caption=None):
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN missing")
    target_chat = chat_id or (next(iter(ADMIN_IDS)) if ADMIN_IDS else ADMIN_TELEGRAM_ID)
    if not target_chat:
        raise RuntimeError("Target chat ID missing")
    boundary = "----OnyxStoreBoundary" + secrets.token_hex(8)
    parts = [
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"chat_id\"\r\n\r\n{target_chat}\r\n".encode()
    ]
    if caption:
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"caption\"\r\n\r\n{caption}\r\n".encode()
        )
    parts.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="photo"; filename="{filename}"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n"
        ).encode() + data_bytes + f"\r\n--{boundary}--\r\n".encode()
    )
    body = b"".join(parts)
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST"
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        res_json = json.loads(resp.read().decode())
    photos = res_json.get("result", {}).get("photo", [])
    if not photos:
        raise RuntimeError("Telegram photo upload failed")
    return photos[-1]["file_id"]

def telegram_file_url(value):
    if not value:
        return ""
    if value.startswith("http://") or value.startswith("https://"):
        return value
    if not BOT_TOKEN:
        return ""
    try:
        req = urllib.request.urlopen(
            f"https://api.telegram.org/bot{BOT_TOKEN}/getFile?file_id={value}",
            timeout=5
        )
        info = json.loads(req.read().decode())
        if info.get("ok") and info.get("result", {}).get("file_path"):
            return f"https://api.telegram.org/file/bot{BOT_TOKEN}/{info['result']['file_path']}"
    except Exception:
        pass
    return ""

def run_bot_coro(coro):
    try:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop.run_until_complete(coro)
        loop.close()
    except Exception:
        log.exception("Background bot task failed")

async def deliver_code_media_with_bot(bot, user_id, number):
    plans = get_user_plans(user_id)
    if not plans:
        await bot.send_message(user_id, "Plan ဝယ်ယူသူများသာ ကြည့်ရှုနိုင်ပါမည်")
        return False, "Plan ဝယ်ယူသူများသာ ကြည့်ရှုနိုင်ပါမည်"

    with db() as con:
        row = con.execute(
            "SELECT caption,media_link FROM codes WHERE code_number=?",
            (number,)
        ).fetchone()
    if not row:
        await bot.send_message(user_id, f"Code #{number} ကို ရှာမတွေ့ပါ။")
        return False, f"Code #{number} ကို ရှာမတွေ့ပါ။"

    # VVIP gets save-open (protect_content=False); VIP-only gets save-protected (protect_content=True)
    protect = ("VVIP" not in plans)

    groups = parse_channel_media_refs(row["media_link"] or "")
    if not groups:
        await bot.send_message(user_id, f"Code #{number} အတွက် Private Channel media မတွေ့ပါ။")
        return False, "Private Channel media မတွေ့ပါ။"

    header_text = f"📦 Code #{number}"
    if row["caption"]:
        header_text += f"\n{row['caption']}"
    await bot.send_message(user_id, header_text, protect_content=protect)

    sent_any = False
    for from_chat_id, msg_ids in groups:
        # Copy in chunks of up to 10 (Telegram album limit) so albums stay grouped
        for i in range(0, len(msg_ids), 10):
            chunk = msg_ids[i:i + 10]
            try:
                await bot.copy_messages(
                    chat_id=user_id,
                    from_chat_id=from_chat_id,
                    message_ids=chunk,
                    protect_content=protect
                )
                sent_any = True
            except Exception:
                # Fallback one-by-one if some IDs in a range were deleted/service messages
                for mid in chunk:
                    try:
                        await bot.copy_message(
                            chat_id=user_id,
                            from_chat_id=from_chat_id,
                            message_id=mid,
                            protect_content=protect
                        )
                        sent_any = True
                    except Exception:
                        log.exception(
                            "Failed copying private channel media chat=%s msg=%s",
                            from_chat_id, mid
                        )

    if not sent_any:
        await bot.send_message(
            user_id,
            "❌ Private Channel မှ Photo/Video များ ပို့၍မရပါ။ Bot ကို Private Channel ထဲ Admin ထည့်ထားကြောင်း စစ်ဆေးပါ။"
        )
        return False, "Private Channel မှ media ပို့၍မရပါ။"

    return True, "OK"

def deliver_code_async(user_id, number):
    async def _run():
        bot_app = Application.builder().token(BOT_TOKEN).build()
        await deliver_code_media_with_bot(bot_app.bot, user_id, number)
    threading.Thread(target=run_bot_coro, args=(_run(),), daemon=True).start()

def notify_plan_async(user_id, plan):
    async def _send():
        bot_app = Application.builder().token(BOT_TOKEN).build()
        if plan == "Onlyfans":
            invite = get_onlyfans_link()
            await bot_app.bot.send_message(
                user_id,
                f"✅ သင့်အတွက် {plan} Plan အသက်ဝင်သွားပါပြီ။\n"
                f"Onlyfans Channel Invite Link:\n{invite}"
            )
        else:
            await bot_app.bot.send_message(
                user_id,
                f"✅ သင့်အတွက် {plan} Plan အသက်ဝင်သွားပါပြီ။"
            )
    threading.Thread(target=run_bot_coro, args=(_send(),), daemon=True).start()

@app.get("/")
def index():
    return render_template_string(HTML)

@app.get("/health")
def health():
    return jsonify({"ok": True, "service": "onyx-store"})

@app.get("/api/catalog")
def catalog():
    user = web_user_from_request()
    if not user:
        return jsonify({"error": "Telegram Bot ထဲမှ ဖွင့်ပါ။"}), 401
    uid = int(user["id"])
    public_id = register_web_user(uid, user)
    plans = get_user_plans(uid)
    with db() as con:
        codes = con.execute(
            "SELECT code_number,cover_file_id,caption FROM codes ORDER BY id DESC"
        ).fetchall()
        creators = con.execute(
            "SELECT name,cover_file_id FROM creator_items ORDER BY id DESC"
        ).fetchall()
    return jsonify({
        "public_id": public_id,
        "plans": plans,
        "is_admin": is_admin(uid),
        "codes": [{
            "number": r["code_number"],
            "cover": telegram_file_url(r["cover_file_id"]),
            "caption": r["caption"],
            "allowed": bool(plans),
        } for r in codes],
        "creators": [{
            "name": r["name"],
            "cover": telegram_file_url(r["cover_file_id"]),
        } for r in creators],
    })

@app.post("/api/codes/deliver")
def api_codes_deliver():
    user = web_user_from_request()
    if not user:
        return jsonify({"error": "Telegram authentication failed."}), 401
    uid = int(user["id"])
    plans = get_user_plans(uid)
    if not plans:
        return jsonify({"error": "Plan ဝယ်ယူသူများသာ ကြည့်ရှုနိုင်ပါမည်"}), 403
    payload = request.get_json(silent=True) or {}
    number = str(payload.get("number", "")).strip()
    if not number:
        return jsonify({"error": "Code number လိုအပ်ပါသည်။"}), 400
    with db() as con:
        row = con.execute("SELECT id FROM codes WHERE code_number=?", (number,)).fetchone()
    if not row:
        return jsonify({"error": f"Code #{number} ကို ရှာမတွေ့ပါ။"}), 404
    deliver_code_async(uid, number)
    return jsonify({"ok": True})

@app.post("/api/payment-info")
def payment_info():
    user = web_user_from_request()
    if not user:
        return jsonify({"error": "Telegram authentication failed."}), 401
    payload = request.get_json(silent=True) or {}
    raw_plan = str(payload.get("plan", "")).strip()
    plan = PLAN_LOOKUP.get(raw_plan.lower())
    if not plan:
        return jsonify({"error": "Invalid plan."}), 400
    uid = int(user["id"])
    register_web_user(uid, user)
    return jsonify({"ok": True, "plan": plan, "payment_text": PAYMENT_TEXT})

@app.post("/api/payment/upload")
def api_payment_upload():
    user = web_user_from_request()
    if not user:
        return jsonify({"error": "Telegram authentication failed."}), 401
    raw_plan = str(request.form.get("plan", "")).strip()
    plan = PLAN_LOOKUP.get(raw_plan.lower())
    if not plan:
        return jsonify({"error": "Invalid plan."}), 400
    f = request.files.get("receipt")
    if not f:
        return jsonify({"error": "ပြေစာပုံ ထည့်ပေးပါ။"}), 400
    data_bytes = f.read()
    if not data_bytes:
        return jsonify({"error": "ပြေစာပုံ ဗလာဖြစ်နေပါသည်။"}), 400

    uid = int(user["id"])
    pid = register_web_user(uid, user)
    uname = user.get("first_name") or user.get("username") or str(uid)

    try:
        file_id = upload_photo_to_telegram(
            data_bytes,
            filename=f.filename or "receipt.jpg",
            caption=f"🧾 New Mini App Receipt\nUser: {uname} ({uid} | ID: {pid})\nPlan: {plan}"
        )
    except Exception as exc:
        log.exception("Receipt upload error")
        return jsonify({"error": str(exc)}), 500

    with db() as con:
        con.execute(
            "INSERT INTO payments(user_id,plan,receipt_file_id,status,created_at) "
            "VALUES(?,?,?,'PENDING',?)",
            (uid, plan, file_id, int(time.time()))
        )

    return jsonify({"ok": True, "plan": plan})

# ----------------------------- ADMIN WEB API ---------------------------

def require_admin_web():
    user = web_user_from_request()
    if not user or not is_admin(int(user["id"])):
        return None
    return user

@app.post("/api/admin/upload-cover")
def admin_upload_cover():
    if not require_admin_web():
        return jsonify({"error": "Admin only."}), 403
    f = request.files.get("photo")
    if not f or not BOT_TOKEN:
        return jsonify({"error": "Photo file မပါပါ။"}), 400
    try:
        file_id = upload_photo_to_telegram(f.read(), filename=f.filename or "cover.jpg")
        return jsonify({"ok": True, "file_id": file_id})
    except Exception as exc:
        log.exception("Cover upload error")
        return jsonify({"error": str(exc)}), 500

@app.post("/api/admin/codes/add")
def api_admin_add_code():
    if not require_admin_web():
        return jsonify({"error": "Admin only."}), 403
    p = request.get_json(silent=True) or {}
    code_num = str(p.get("code_number", "")).strip()
    if not code_num:
        return jsonify({"error": "Code number ထည့်ပါ။"}), 400
    with db() as con:
        try:
            con.execute(
                "INSERT INTO codes(code_number,cover_file_id,caption,media_link,created_at) VALUES(?,?,?,?,?)",
                (code_num, str(p.get("cover", "")).strip(), str(p.get("caption", "")),
                 str(p.get("media_link", "")).strip(), int(time.time()))
            )
        except sqlite3.IntegrityError:
            return jsonify({"error": "ဒီ Code number ရှိပြီးသားပါ။"}), 400
    return jsonify({"ok": True})

@app.get("/api/admin/codes/get")
def api_admin_get_code():
    if not require_admin_web():
        return jsonify({"error": "Admin only."}), 403
    num = request.args.get("code_number", "").strip()
    with db() as con:
        row = con.execute("SELECT * FROM codes WHERE code_number=?", (num,)).fetchone()
    if not row:
        return jsonify({"error": "Code မတွေ့ပါ။"}), 404
    return jsonify({"ok": True, "code": dict(row)})

@app.post("/api/admin/codes/edit")
def api_admin_edit_code():
    if not require_admin_web():
        return jsonify({"error": "Admin only."}), 403
    p = request.get_json(silent=True) or {}
    old_num = str(p.get("old_code_number", "")).strip()
    new_num = str(p.get("code_number", "")).strip()
    if not old_num or not new_num:
        return jsonify({"error": "Code number လိုအပ်ပါသည်။"}), 400
    with db() as con:
        existing = con.execute("SELECT * FROM codes WHERE code_number=?", (old_num,)).fetchone()
        if not existing:
            return jsonify({"error": "ပြင်မည့် Code မတွေ့ပါ။"}), 404
        cover = str(p.get("cover", "")).strip() or existing["cover_file_id"]
        caption = p.get("caption") if p.get("caption") is not None else existing["caption"]
        links = str(p.get("media_link", "")).strip() or existing["media_link"]
        try:
            con.execute(
                "UPDATE codes SET code_number=?, cover_file_id=?, caption=?, media_link=? WHERE code_number=?",
                (new_num, cover, caption, links, old_num)
            )
        except sqlite3.IntegrityError:
            return jsonify({"error": "ထို Code number အသစ် ရှိနေပြီးသား ဖြစ်ပါသည်။"}), 400
    return jsonify({"ok": True})

@app.post("/api/admin/onlyfans/add")
def api_admin_add_of():
    if not require_admin_web():
        return jsonify({"error": "Admin only."}), 403
    p = request.get_json(silent=True) or {}
    name = str(p.get("name", "")).strip()
    if not name:
        return jsonify({"error": "Name ထည့်ပါ။"}), 400
    with db() as con:
        try:
            con.execute(
                "INSERT INTO creator_items(name,cover_file_id,created_at) VALUES(?,?,?)",
                (name, str(p.get("cover", "")).strip(), int(time.time()))
            )
        except sqlite3.IntegrityError:
            return jsonify({"error": "ဒီ Name ရှိပြီးသားပါ။"}), 400
    return jsonify({"ok": True})

@app.get("/api/admin/onlyfans/get")
def api_admin_get_of():
    if not require_admin_web():
        return jsonify({"error": "Admin only."}), 403
    name = request.args.get("name", "").strip()
    with db() as con:
        row = con.execute("SELECT * FROM creator_items WHERE name=?", (name,)).fetchone()
    if not row:
        return jsonify({"error": "Name မတွေ့ပါ။"}), 404
    return jsonify({"ok": True, "item": dict(row)})

@app.post("/api/admin/onlyfans/edit")
def api_admin_edit_of():
    if not require_admin_web():
        return jsonify({"error": "Admin only."}), 403
    p = request.get_json(silent=True) or {}
    old_name = str(p.get("old_name", "")).strip()
    new_name = str(p.get("new_name", "")).strip() or old_name
    if not old_name:
        return jsonify({"error": "Name ထည့်ပါ။"}), 400
    with db() as con:
        existing = con.execute("SELECT * FROM creator_items WHERE name=?", (old_name,)).fetchone()
        if not existing:
            return jsonify({"error": "ပြင်မည့် Name မတွေ့ပါ။"}), 404
        cover = str(p.get("cover", "")).strip() or existing["cover_file_id"]
        try:
            con.execute(
                "UPDATE creator_items SET name=?, cover_file_id=? WHERE name=?",
                (new_name, cover, old_name)
            )
        except sqlite3.IntegrityError:
            return jsonify({"error": "ထို Name အသစ် ရှိနေပြီးသား ဖြစ်ပါသည်။"}), 400
    return jsonify({"ok": True})

@app.post("/api/admin/manual-plan")
def api_admin_manual_plan():
    if not require_admin_web():
        return jsonify({"error": "Admin only."}), 403
    p = request.get_json(silent=True) or {}
    raw_id = str(p.get("user_id", "")).strip()
    plan = PLAN_LOOKUP.get(str(p.get("plan", "")).strip().lower())
    if not raw_id.isdigit() or not plan:
        return jsonify({"error": "မှန်ကန်သော User ID နှင့် Plan ရွေးပါ။"}), 400
    uid_num = int(raw_id)
    with db() as con:
        row = con.execute("SELECT user_id FROM users WHERE user_id=? OR public_id=?", (uid_num, raw_id)).fetchone()
    target_uid = row["user_id"] if row else uid_num
    grant_user_plan(target_uid, plan)
    notify_plan_async(target_uid, plan)
    return jsonify({"ok": True, "user_id": target_uid, "plan": plan})

@app.get("/api/admin/payments")
def api_admin_payments():
    if not require_admin_web():
        return jsonify({"error": "Admin only."}), 403
    with db() as con:
        rows = con.execute("""
            SELECT p.id, p.user_id, p.plan, p.receipt_file_id, u.first_name, u.username
            FROM payments p
            LEFT JOIN users u ON u.user_id = p.user_id
            WHERE p.status = 'PENDING'
            ORDER BY p.id DESC
        """).fetchall()
    out = []
    for r in rows:
        uname = r["first_name"] or r["username"] or str(r["user_id"])
        out.append({
            "id": r["id"],
            "user_id": r["user_id"],
            "user_name": uname,
            "plan": r["plan"],
            "receipt_url": telegram_file_url(r["receipt_file_id"]),
        })
    return jsonify({"ok": True, "payments": out})

@app.post("/api/admin/payments/review")
def api_admin_payments_review():
    if not require_admin_web():
        return jsonify({"error": "Admin only."}), 403
    p = request.get_json(silent=True) or {}
    payment_id = int(p.get("payment_id", 0))
    decision = str(p.get("decision", "")).strip()
    with db() as con:
        row = con.execute("SELECT user_id, plan, status FROM payments WHERE id=?", (payment_id,)).fetchone()
        if not row or row["status"] != "PENDING":
            return jsonify({"error": "Payment not found or already reviewed."}), 404
        if decision == "approve":
            grant_user_plan(row["user_id"], row["plan"])
            con.execute("UPDATE payments SET status='APPROVED', reviewed_at=? WHERE id=?", (int(time.time()), payment_id))
            notify_plan_async(row["user_id"], row["plan"])
        elif decision == "reject":
            con.execute("UPDATE payments SET status='REJECTED', reviewed_at=? WHERE id=?", (int(time.time()), payment_id))
        else:
            return jsonify({"error": "Invalid decision."}), 400
    return jsonify({"ok": True})

# ----------------------------- BOT HANDLERS ----------------------------

def main_keyboard():
    if not WEBAPP_URL:
        return ReplyKeyboardMarkup(
            [[KeyboardButton("Open Store (WEBAPP_URL လိုအပ်ပါသည်)")]],
            resize_keyboard=True
        )
    return ReplyKeyboardMarkup(
        [[KeyboardButton("🖤 ONYX STORE", web_app=WebAppInfo(url=WEBAPP_URL))]],
        resize_keyboard=True
    )

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    pid = register_user(user)
    music_id = ""
    with db() as con:
        row = con.execute("SELECT value FROM settings WHERE key='music_file_id'").fetchone()
        music_id = row["value"] if row else ""
    await update.message.reply_text(
        f"ONYX STORE မှ ကြိုဆိုပါသည်။\n"
        f"Name: {user.first_name or ''}\n"
        f"ID: {pid}\n\n"
        f"အောက်ပါ ခလုပ်မှ Store ကို ဖွင့်ပါ။",
        reply_markup=main_keyboard()
    )
    if music_id:
        try:
            await update.message.reply_audio(music_id)
        except Exception:
            log.exception("Could not send configured music")

async def web_app_data(update: Update, context: ContextTypes.DEFAULT_TYPE):
    raw = update.effective_message.web_app_data.data
    try:
        data = json.loads(raw)
    except Exception:
        return
    if data.get("action") == "open_code":
        number = str(data.get("number", "")).strip()
        uid = update.effective_user.id
        plans = get_user_plans(uid)
        if not plans:
            kb = InlineKeyboardMarkup([[
                InlineKeyboardButton("🛒 ဝယ်မည်", web_app=WebAppInfo(url=WEBAPP_URL))
            ]]) if WEBAPP_URL else None
            await update.effective_message.reply_text(
                "Plan ဝယ်ယူသူများသာ ကြည့်ရှုနိုင်ပါမည်",
                reply_markup=kb
            )
            return
        await deliver_code_media_with_bot(context.bot, uid, number)

async def notify_plan_granted(context, user_id, plan):
    if plan == "Onlyfans":
        invite = get_onlyfans_link()
        await context.bot.send_message(
            user_id,
            f"✅ သင့်အတွက် {plan} Plan အသက်ဝင်သွားပါပြီ။\n"
            f"Onlyfans Channel Invite Link:\n{invite}"
        )
    else:
        await context.bot.send_message(
            user_id,
            f"✅ သင့်အတွက် {plan} Plan အသက်ဝင်သွားပါပြီ။"
        )

async def admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("Admin သာ အသုံးပြုနိုင်ပါသည်။")
        return
    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("➕ Codes တင်မည်", callback_data="admin:addcode"),
            InlineKeyboardButton("✏️ Codes ပြင်မည်", callback_data="admin:editcode"),
        ],
        [
            InlineKeyboardButton("➕ Onlyfans တင်မည်", callback_data="admin:addof"),
            InlineKeyboardButton("✏️ Onlyfans ပြင်မည်", callback_data="admin:editof"),
        ],
        [
            InlineKeyboardButton("👤 Manual Plan ထည့်မည်", callback_data="admin:manualplan"),
            InlineKeyboardButton("🎵 Store Music", callback_data="admin:music"),
        ],
        [InlineKeyboardButton("📊 User Count", callback_data="admin:count")],
    ])
    await update.message.reply_text("🖤 ONYX ADMIN PANEL (Mini App ထဲမှာလည်း ဖွင့်သုံးနိုင်ပါသည်)", reply_markup=kb)

async def admin_actions(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin(q.from_user.id):
        return ConversationHandler.END
    context.user_data.clear()
    action = q.data.split(":")[1]

    if action == "addcode":
        await q.message.reply_text("Code number ထည့်ပါ။")
        return ADD_CODE_NUMBER
    if action == "editcode":
        await q.message.reply_text("ပြင်မည့် Code number ထည့်ပါ။")
        return EDIT_CODE_NUMBER
    if action == "addof":
        await q.message.reply_text("Onlyfans Name ထည့်ပါ။")
        return ADD_OF_NAME
    if action == "editof":
        await q.message.reply_text("ပြင်မည့် Onlyfans Name ကို ထည့်ပါ။")
        return EDIT_OF_LOOKUP
    if action == "manualplan":
        await q.message.reply_text("Plan ထည့်ပေးမည့် User ၏ Telegram ID (သို့) 9-digit ID ထည့်ပါ။")
        return MANUAL_PLAN_USER
    if action == "music":
        await q.message.reply_text("Store ဖွင့်ချိန်တွင် ပို့မည့် Audio file ပို့ပါ။")
        return MUSIC_UPLOAD
    if action == "count":
        with db() as con:
            count = con.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
        await q.message.reply_text(f"Total users: {count}")
        return ConversationHandler.END
    return ConversationHandler.END

async def add_code_number(update, context):
    context.user_data["code_number"] = update.message.text.strip()
    await update.message.reply_text("Cover picture (Photo) ပို့ပါ။")
    return ADD_CODE_COVER

async def add_code_cover(update, context):
    if not update.message.photo:
        await update.message.reply_text("Photo ပို့ပေးပါ။")
        return ADD_CODE_COVER
    context.user_data["cover"] = update.message.photo[-1].file_id
    await update.message.reply_text("Caption ရေးပို့ပါ။")
    return ADD_CODE_CAPTION

async def add_code_caption(update, context):
    context.user_data["caption"] = update.message.text
    await update.message.reply_text(
        "Private Channel ထဲက Post / Album link များ ထည့်ပေးပါ။\n"
        "(ဥပမာ: https://t.me/c/1234567890/15 သို့မဟုတ် Album အတွက် https://t.me/c/1234567890/15-22)"
    )
    return ADD_CODE_ALBUM_LINKS

async def add_code_links(update, context):
    d = context.user_data
    with db() as con:
        try:
            con.execute(
                "INSERT INTO codes(code_number,cover_file_id,caption,media_link,created_at) VALUES(?,?,?,?,?)",
                (d["code_number"], d["cover"], d["caption"], update.message.text.strip(), int(time.time()))
            )
            await update.message.reply_text("✅ Code တင်ပြီးပါပြီ။")
        except sqlite3.IntegrityError:
            await update.message.reply_text("❌ ဒီ Code number ရှိပြီးသားပါ။")
    context.user_data.clear()
    return ConversationHandler.END

async def edit_code_number(update, context):
    number = update.message.text.strip()
    with db() as con:
        row = con.execute("SELECT id FROM codes WHERE code_number=?", (number,)).fetchone()
    if not row:
        await update.message.reply_text("❌ ဒီ Code number မရှိပါ။")
        return ConversationHandler.END
    context.user_data["edit_code_number"] = number
    await update.message.reply_text("အသစ် Cover picture (Photo) ပို့ပါ။")
    return EDIT_CODE_COVER

async def edit_code_cover(update, context):
    if not update.message.photo:
        await update.message.reply_text("Photo ပို့ပေးပါ။")
        return EDIT_CODE_COVER
    context.user_data["edit_cover"] = update.message.photo[-1].file_id
    await update.message.reply_text("အသစ် Caption ရေးပို့ပါ။")
    return EDIT_CODE_CAPTION

async def edit_code_caption(update, context):
    context.user_data["edit_caption"] = update.message.text
    await update.message.reply_text("အသစ် Private Channel Post / Album link များ ထည့်ပေးပါ။")
    return EDIT_CODE_ALBUM_LINKS

async def edit_code_links(update, context):
    d = context.user_data
    with db() as con:
        con.execute(
            "UPDATE codes SET cover_file_id=?,caption=?,media_link=? WHERE code_number=?",
            (d["edit_cover"], d["edit_caption"], update.message.text.strip(), d["edit_code_number"])
        )
    await update.message.reply_text("✅ Code ကို ပြင်ပြီးပါပြီ။")
    context.user_data.clear()
    return ConversationHandler.END

async def add_of_name(update, context):
    context.user_data["of_name"] = update.message.text.strip()
    await update.message.reply_text("Cover picture (Photo) ပို့ပါ။")
    return ADD_OF_COVER

async def add_of_cover(update, context):
    if not update.message.photo:
        await update.message.reply_text("Photo ပို့ပေးပါ။")
        return ADD_OF_COVER
    name = context.user_data["of_name"]
    cover = update.message.photo[-1].file_id
    with db() as con:
        try:
            con.execute(
                "INSERT INTO creator_items(name,cover_file_id,created_at) VALUES(?,?,?)",
                (name, cover, int(time.time()))
            )
            await update.message.reply_text("✅ Onlyfans Girl List ထဲသို့ တင်ပြီးပါပြီ။")
        except sqlite3.IntegrityError:
            await update.message.reply_text("❌ ဒီ Name ရှိပြီးသားပါ။")
    context.user_data.clear()
    return ConversationHandler.END

async def edit_of_lookup(update, context):
    name = update.message.text.strip()
    with db() as con:
        row = con.execute("SELECT id FROM creator_items WHERE name=?", (name,)).fetchone()
    if not row:
        await update.message.reply_text("❌ ဒီ Name မတွေ့ပါ။")
        return ConversationHandler.END
    context.user_data["edit_of_old_name"] = name
    await update.message.reply_text("Name အသစ် ထည့်ပါ။")
    return EDIT_OF_NAME

async def edit_of_name(update, context):
    context.user_data["edit_of_new_name"] = update.message.text.strip()
    await update.message.reply_text("Cover picture အသစ် (Photo) ပို့ပါ။")
    return EDIT_OF_COVER

async def edit_of_cover(update, context):
    if not update.message.photo:
        await update.message.reply_text("Photo ပို့ပေးပါ။")
        return EDIT_OF_COVER
    old_name = context.user_data["edit_of_old_name"]
    new_name = context.user_data["edit_of_new_name"]
    cover = update.message.photo[-1].file_id
    with db() as con:
        try:
            con.execute(
                "UPDATE creator_items SET name=?, cover_file_id=? WHERE name=?",
                (new_name, cover, old_name)
            )
            await update.message.reply_text("✅ Onlyfans item ကို ပြင်ပြီးပါပြီ။")
        except sqlite3.IntegrityError:
            await update.message.reply_text("❌ ထို Name အသစ် ရှိနေပြီးသား ဖြစ်ပါသည်။")
    context.user_data.clear()
    return ConversationHandler.END

async def manual_plan_user(update, context):
    raw_id = update.message.text.strip()
    if not raw_id.isdigit():
        await update.message.reply_text("ဂဏန်း ID မှန်ကန်စွာ ထည့်ပါ။")
        return MANUAL_PLAN_USER
    uid = int(raw_id)
    with db() as con:
        row = con.execute("SELECT user_id FROM users WHERE user_id=? OR public_id=?", (uid, raw_id)).fetchone()
    target_uid = row["user_id"] if row else uid
    context.user_data["manual_uid"] = target_uid

    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton(p, callback_data=f"manual:{p}")
        for p in PLANS
    ]])
    await update.message.reply_text(f"User ID {target_uid} အတွက် Plan ရွေးပါ။", reply_markup=kb)
    return MANUAL_PLAN_TYPE

async def manual_plan_type(update, context):
    q = update.callback_query
    await q.answer()
    if not is_admin(q.from_user.id) or not q.data.startswith("manual:"):
        return ConversationHandler.END
    plan = q.data.split(":")[1]
    uid = context.user_data.get("manual_uid")
    grant_user_plan(uid, plan)
    await q.message.reply_text(f"✅ {uid} အတွက် {plan} Plan ထည့်ပေးပြီးပါပြီ။")
    try:
        await notify_plan_granted(context, uid, plan)
    except Exception:
        pass
    context.user_data.clear()
    return ConversationHandler.END

async def set_music(update, context):
    if not update.message.audio:
        await update.message.reply_text("Audio file ပို့ပေးပါ။")
        return MUSIC_UPLOAD
    with db() as con:
        con.execute("UPDATE settings SET value=? WHERE key='music_file_id'", (update.message.audio.file_id,))
    await update.message.reply_text("✅ Store music သိမ်းပြီးပါပြီ။")
    return ConversationHandler.END

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text("Cancelled.")
    return ConversationHandler.END

# ----------------------------- STARTUP ---------------------------------

def run_flask():
    app.run(host="0.0.0.0", port=PORT, debug=False, use_reloader=False)

def main():
    if not BOT_TOKEN:
        raise SystemExit("Set BOT_TOKEN environment variable first.")
    if not ADMIN_IDS:
        raise SystemExit("Set ADMIN_IDS or ADMIN_TELEGRAM_ID environment variable first.")
    init_db()

    threading.Thread(target=run_flask, daemon=True).start()

    application = Application.builder().token(BOT_TOKEN).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("admin", admin_panel))
    application.add_handler(MessageHandler(filters.StatusUpdate.WEB_APP_DATA, web_app_data))

    conv = ConversationHandler(
        entry_points=[CallbackQueryHandler(admin_actions, pattern=r"^admin:")],
        states={
            ADD_CODE_NUMBER: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_code_number)],
            ADD_CODE_COVER: [MessageHandler(filters.PHOTO, add_code_cover)],
            ADD_CODE_CAPTION: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_code_caption)],
            ADD_CODE_ALBUM_LINKS: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_code_links)],

            EDIT_CODE_NUMBER: [MessageHandler(filters.TEXT & ~filters.COMMAND, edit_code_number)],
            EDIT_CODE_COVER: [MessageHandler(filters.PHOTO, edit_code_cover)],
            EDIT_CODE_CAPTION: [MessageHandler(filters.TEXT & ~filters.COMMAND, edit_code_caption)],
            EDIT_CODE_ALBUM_LINKS: [MessageHandler(filters.TEXT & ~filters.COMMAND, edit_code_links)],

            ADD_OF_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_of_name)],
            ADD_OF_COVER: [MessageHandler(filters.PHOTO, add_of_cover)],

            EDIT_OF_LOOKUP: [MessageHandler(filters.TEXT & ~filters.COMMAND, edit_of_lookup)],
            EDIT_OF_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, edit_of_name)],
            EDIT_OF_COVER: [MessageHandler(filters.PHOTO, edit_of_cover)],

            MANUAL_PLAN_USER: [MessageHandler(filters.TEXT & ~filters.COMMAND, manual_plan_user)],
            MANUAL_PLAN_TYPE: [CallbackQueryHandler(manual_plan_type, pattern=r"^manual:")],
            MUSIC_UPLOAD: [MessageHandler(filters.AUDIO, set_music)],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        per_user=True,
        per_chat=True,
    )
    application.add_handler(conv)
    log.info("ONYX STORE starting on port %s", PORT)
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    application.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
