#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ONYX STORE — Telegram Bot + Telegram Mini App (Onyx Black & White UI)
"""

import os
import json
import hmac
import time
import asyncio
import hashlib
import sqlite3
import logging
import secrets
import threading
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

WEBAPP_URL = os.getenv("WEBAPP_URL", "").strip().rstrip("/")
ONLYFANS_INVITE_LINK = os.getenv("ONLYFANS_INVITE_LINK", "https://t.me/+9w6mCWfwd9VkODY9").strip()
PAYMENT_TEXT = os.getenv(
    "PAYMENT_TEXT",
    "KBZPay / WavePay ဖြင့် ငွေလွှဲပြီးနောက် Screenshot ပုံကို Bot Chat ထဲသို့ တိုက်ရိုက်ပို့ပေးပါ။"
)
PRIVATE_CHANNEL_ID = os.getenv("PRIVATE_CHANNEL_ID", "-1005736379080").strip()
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

def is_admin(user_id):
    return int(user_id) in ADMIN_IDS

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
  --surface:#0d0d0d;
  --card:#121212;
  --line:#2b2b2b;
  --white:#ffffff;
  --soft:#d8d8d8;
  --muted:#8e8e8e;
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
button.ghost{
  background:var(--card);
  color:var(--white);
  border:1px solid var(--line);
}
button.locked{
  background:#141414;
  color:#b5b5b5;
  border:1px solid #333;
}
header{
  padding:18px 16px 12px;
  display:flex;
  align-items:center;
  justify-content:space-between;
  gap:12px;
  background:var(--bg);
  border-bottom:1px solid #181818;
}
.profile-left{
  display:flex;
  align-items:center;
  gap:12px;
  min-width:0;
  flex:1;
}
.avatar{
  width:50px;
  height:50px;
  border-radius:50%;
  object-fit:cover;
  background:#161616;
  border:1px solid #3a3a3a;
  flex:none;
}
.user-info{
  min-width:0;
  flex:1;
}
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
  margin-top:3px;
  letter-spacing:0.4px;
}
.user-plans{
  color:var(--soft);
  font-size:11px;
  margin-top:3px;
  font-weight:600;
}
.cart-btn{
  width:46px;
  height:46px;
  border-radius:14px;
  background:var(--card);
  color:var(--white);
  border:1px solid #383838;
  display:flex;
  align-items:center;
  justify-content:center;
  font-size:18px;
  flex:none;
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
  color:#9d9d9d;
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
main{
  padding:8px 16px 36px;
}
.page{display:none}
.page.active{display:block}
.hidden{display:none!important}
.code-list{
  display:flex;
  flex-direction:column;
  gap:16px;
}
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
  background:#191919;
}
.card-body{
  padding:13px 14px 14px;
}
.caption{
  color:var(--soft);
  font-size:13px;
  line-height:1.5;
  margin:0 0 12px;
  white-space:pre-wrap;
  word-break:break-word;
}
.code-meta{
  color:var(--muted);
  font-size:11px;
  margin-bottom:6px;
  font-weight:700;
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
  background:#191919;
}
.girl-body{
  padding:10px 11px 12px;
}
.girl-name{
  color:var(--white);
  font-size:13px;
  font-weight:700;
  margin:0;
  white-space:nowrap;
  overflow:hidden;
  text-overflow:ellipsis;
}
.plan-stage{
  touch-action:pan-y;
  user-select:none;
}
.plan-card-4-3{
  width:100%;
  aspect-ratio:4/3;
  min-height:250px;
  background:var(--card);
  border:1px solid #3c3c3c;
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
.plan-title{
  font-size:18px;
  font-weight:800;
  color:var(--white);
}
.plan-price{
  font-size:18px;
  font-weight:800;
  color:var(--white);
}
.plan-desc{
  margin:12px 0;
  display:flex;
  flex-direction:column;
  gap:8px;
  font-size:13px;
  line-height:1.5;
  color:var(--soft);
}
.plan-nav{
  display:flex;
  justify-content:space-between;
  gap:10px;
}
.dots{
  display:flex;
  justify-content:center;
  gap:7px;
  margin:12px 0 14px;
}
.dot{
  width:7px;
  height:7px;
  border-radius:50%;
  background:#3b3b3b;
}
.dot.active{
  background:var(--white);
}
.section-head{
  font-size:14px;
  font-weight:700;
  color:var(--white);
  margin:6px 0 12px;
}
.box-list{
  display:flex;
  flex-direction:column;
  gap:10px;
  margin-bottom:14px;
}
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
.select-box.selected{
  border-color:var(--white);
  background:#191919;
}
.box-sub{
  font-size:12px;
  color:var(--muted);
  margin-top:3px;
}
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
.empty{
  color:var(--muted);
  font-size:13px;
  text-align:center;
  padding:28px 12px;
  border:1px dashed #252525;
  border-radius:16px;
}
.toast{
  position:fixed;
  left:16px;
  right:16px;
  bottom:14px;
  background:#1b1b1b;
  color:var(--white);
  border:1px solid #444;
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
  <button class="cart-btn" onclick="openPlansPage()" title="Plan ဝယ်မည်">🛒</button>
</header>

<div class="tabs">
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
    <button class="ghost" style="width:100%;margin-top:9px" onclick="showPage('catalog')">ပြန်ထွက်မည်</button>
  </section>

  <!-- PLAN SELECTION BOX & PAYMENT -->
  <section id="page-checkout" class="page">
    <div class="section-head">ဝယ်ယူမည့် Plan ကို ရွေးချယ်ပါ</div>
    <div id="plan-boxes" class="box-list"></div>
    <button style="width:100%" onclick="proceedToPayment()">ငွေချေမည်</button>
    <button class="ghost" style="width:100%;margin-top:9px" onclick="showPage('plans')">နောက်သို့</button>
  </section>

  <!-- PAYMENT & SCREENSHOT STEP -->
  <section id="page-payment" class="page">
    <div class="section-head">ငွေပေးချေမှု နှင့် Screenshot ပို့ရန်</div>
    <div id="payment-details" class="info-box"></div>
    <button style="width:100%" onclick="goSendScreenshot()">Screenshot ပို့ရန် Bot သို့သွားမည်</button>
    <button class="ghost" style="width:100%;margin-top:9px" onclick="showPage('checkout')">နောက်သို့</button>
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
let touchStartX = 0;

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

async function proceedToPayment() {
  const res = await fetch("/api/payment-request", {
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
  const chosen = PLANS_DATA.find(x => x.key === selectedPlan);
  document.getElementById("payment-details").textContent =
    `ရွေးချယ်ထားသော Plan: ${chosen.title} (${chosen.priceText})\n\n${data.payment_text}`;
  showPage("payment");
}

function goSendScreenshot() {
  showToast("Bot Chat ထဲတွင် ငွေလွှဲ Screenshot ပုံကို ပို့ပေးပါ။");
  setTimeout(() => tg?.close(), 450);
}

function handleLockedClick() {
  showToast("Plan ဝယ်ယူသူများသာ ကြည့်ရှုနိုင်ပါမည်");
  openPlansPage();
}

function handleViewCode(codeNumber, allowed) {
  if (!allowed) {
    handleLockedClick();
    return;
  }
  if (tg?.sendData) {
    tg.sendData(JSON.stringify({ action: "open_code", number: codeNumber }));
    showToast(`Code ${codeNumber} ၏ Album ကို Telegram ထဲသို့ ပို့ပေးနေပါသည်...`);
  } else {
    showToast("Telegram Mini App မှ ဖွင့်ကြည့်ပါ။");
  }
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
    init_data = request.args.get("initData", "") or (
        request.get_json(silent=True) or {}
    ).get("initData", "")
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

def telegram_file_url(file_id):
    if not file_id or not BOT_TOKEN:
        return ""
    try:
        import urllib.request
        req = urllib.request.urlopen(
            f"https://api.telegram.org/bot{BOT_TOKEN}/getFile?file_id={file_id}",
            timeout=5
        )
        info = json.loads(req.read().decode())
        if info.get("ok") and info.get("result", {}).get("file_path"):
            return f"https://api.telegram.org/file/bot{BOT_TOKEN}/{info['result']['file_path']}"
    except Exception:
        pass
    return ""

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

@app.post("/api/payment-request")
def payment_request():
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
    with db() as con:
        con.execute(
            "INSERT INTO payments(user_id,plan,receipt_file_id,status,created_at) "
            "VALUES(?,?,?,'AWAITING_RECEIPT',?)",
            (uid, plan, "WAITING", int(time.time()))
        )
    return jsonify({"ok": True, "payment_text": PAYMENT_TEXT})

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
        await send_code_album(context, uid, number)

async def send_code_album(context, user_id, number):
    with db() as con:
        row = con.execute(
            "SELECT caption,media_link FROM codes WHERE code_number=?",
            (number,)
        ).fetchone()
    if not row:
        await context.bot.send_message(user_id, f"Code #{number} ကို ရှာမတွေ့ပါ။")
        return

    raw_links = [
        line.strip()
        for part in (row["media_link"] or "").splitlines()
        for line in part.split(",")
        if line.strip()
    ]

    await context.bot.send_message(
        user_id,
        f"📦 Code #{number}\n{row['caption'] or ''}"
    )

    if not raw_links:
        await context.bot.send_message(user_id, "ဒီ Code အတွက် Album link မထည့်ရသေးပါ။")
        return

    for item in raw_links:
        # Support private channel message links like https://t.me/c/1234567890/12
        if item.startswith("https://t.me/c/"):
            parts = item.replace("https://t.me/c/", "").split("/")
            if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
                chat_id = int("-100" + parts[0])
                msg_id = int(parts[1])
                try:
                    await context.bot.copy_message(
                        chat_id=user_id,
                        from_chat_id=chat_id,
                        message_id=msg_id
                    )
                    continue
                except Exception:
                    log.exception("Failed copying channel item %s", item)
        await context.bot.send_message(user_id, f"🔗 {item}")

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

async def receipt_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    photo = update.message.photo[-1].file_id
    pid = register_user(user)
    with db() as con:
        row = con.execute("""
            SELECT id,plan FROM payments
            WHERE user_id=? AND status='AWAITING_RECEIPT'
            ORDER BY id DESC LIMIT 1
        """, (user.id,)).fetchone()
        if not row:
            await update.message.reply_text(
                "လက်ရှိ ဝယ်ယူရန် ရွေးချယ်ထားသော Plan မရှိပါ။ Store ထဲမှ Plan ရွေးချယ်ပြီးမှ Screenshot ပို့ပါ။"
            )
            return
        con.execute(
            "UPDATE payments SET receipt_file_id=?,status='PENDING' WHERE id=?",
            (photo, row["id"])
        )

    await update.message.reply_text("✅ Payment screenshot ပို့ပြီးပါပြီ။ Admin မှ စစ်ဆေးပေးပါမည်။")
    for admin_id in ADMIN_IDS:
        try:
            kb = InlineKeyboardMarkup([[
                InlineKeyboardButton("✅ Approve", callback_data=f"pay:ok:{row['id']}"),
                InlineKeyboardButton("❌ Reject", callback_data=f"pay:no:{row['id']}")
            ]])
            await context.bot.send_photo(
                admin_id,
                photo,
                caption=(
                    f"🧾 Payment #{row['id']}\n"
                    f"User: {user.first_name or ''} (@{user.username or 'none'})\n"
                    f"TG ID: {user.id} | Random ID: {pid}\n"
                    f"Plan: {row['plan']}"
                ),
                reply_markup=kb
            )
        except Exception:
            log.exception("Could not notify admin %s", admin_id)

async def payment_review(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin(q.from_user.id):
        return
    _, action, payment_id = q.data.split(":")
    with db() as con:
        row = con.execute(
            "SELECT user_id,plan,status FROM payments WHERE id=?",
            (int(payment_id),)
        ).fetchone()
        if not row or row["status"] != "PENDING":
            await q.edit_message_caption("Already reviewed or not found.")
            return
        if action == "ok":
            grant_user_plan(row["user_id"], row["plan"])
            con.execute(
                "UPDATE payments SET status='APPROVED',reviewed_at=? WHERE id=?",
                (int(time.time()), int(payment_id))
            )
        else:
            con.execute(
                "UPDATE payments SET status='REJECTED',reviewed_at=? WHERE id=?",
                (int(time.time()), int(payment_id))
            )

    await q.edit_message_caption(f"Payment #{payment_id}: {action.upper()}")
    if action == "ok":
        await notify_plan_granted(context, row["user_id"], row["plan"])
    else:
        await context.bot.send_message(
            row["user_id"],
            "❌ ငွေပေးချေမှု ပယ်ချခံရပါသည်။ Admin ထံ ဆက်သွယ်ပါ။"
        )

# ----------------------------- ADMIN PANEL -----------------------------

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
    await update.message.reply_text("🖤 ONYX ADMIN PANEL", reply_markup=kb)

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

# Add Code flow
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
    await update.message.reply_text("ဒီ Code နဲ့ပတ်သက်တဲ့ Album link များ ထည့်ပေးပါ (တစ်ကြောင်းတစ်ခု သို့မဟုတ် comma ခြား၍ ထည့်နိုင်သည်)။")
    return ADD_CODE_ALBUM_LINKS

async def add_code_links(update, context):
    d = context.user_data
    with db() as con:
        try:
            con.execute(
                "INSERT INTO codes(code_number,cover_file_id,caption,media_link,created_at) "
                "VALUES(?,?,?,?,?)",
                (d["code_number"], d["cover"], d["caption"], update.message.text.strip(), int(time.time()))
            )
            await update.message.reply_text("✅ Code တင်ပြီးပါပြီ။ Codes tab အောက်တွင် ရောက်ရှိသွားပါပြီ။")
        except sqlite3.IntegrityError:
            await update.message.reply_text("❌ ဒီ Code number ရှိပြီးသားပါ။ /admin မှ ပြန်စပါ။")
    context.user_data.clear()
    return ConversationHandler.END

# Edit Code flow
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
    await update.message.reply_text("အသစ် Album link များ ထည့်ပေးပါ။")
    return EDIT_CODE_ALBUM_LINKS

async def edit_code_links(update, context):
    d = context.user_data
    with db() as con:
        con.execute(
            "UPDATE codes SET cover_file_id=?,caption=?,media_link=? WHERE code_number=?",
            (d["edit_cover"], d["edit_caption"], update.message.text.strip(), d["edit_code_number"])
        )
    await update.message.reply_text("✅ Code ကို အစအဆုံး ပြန်ပြင်ပြီးပါပြီ။")
    context.user_data.clear()
    return ConversationHandler.END

# Add Onlyfans flow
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

# Edit Onlyfans flow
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
            await update.message.reply_text("✅ Onlyfans item ကို ပြင်ဆင်ပြီးပါပြီ။")
        except sqlite3.IntegrityError:
            await update.message.reply_text("❌ ထို Name အသစ် ရှိနေပြီးသား ဖြစ်ပါသည်။")
    context.user_data.clear()
    return ConversationHandler.END

# Manual plan flow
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
    application.add_handler(MessageHandler(filters.PHOTO, receipt_photo))
    application.add_handler(CallbackQueryHandler(payment_review, pattern=r"^pay:"))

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
