#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ONYX STORE - single-file Telegram Bot + Mini App.

Install: pip install python-telegram-bot==21.10 flask requests

Windows CMD example:
  set "BOT_TOKEN=123456:ABC..."
  set "ADMIN_IDS=123456789,987654321"
  set "WEBAPP_URL=https://your-https-domain/"
  set "PAYMENT_TEXT=KPay/Wave payment instructions..."
  set "PRIVATE_CHANNEL_ID=-1001234567890"
  set "CREATOR_INVITE_LINK=https://t.me/+your_invite"
  python onyx_store.py

Only use this store for content you own or are authorized to distribute.
The creator library is a lawful, non-adult digital-content category.
"""
import os, json, time, hmac, hashlib, sqlite3, secrets, logging, threading
from urllib.parse import parse_qsl
from flask import Flask, request, jsonify, render_template_string, Response
from telegram import (Update, InlineKeyboardButton, InlineKeyboardMarkup,
                      WebAppInfo, KeyboardButton, ReplyKeyboardMarkup)
from telegram.ext import (Application, CommandHandler, MessageHandler,
                          CallbackQueryHandler, ConversationHandler, ContextTypes, filters)

BOT_TOKEN = os.getenv('BOT_TOKEN', '9297449968:AAE2H67R2IY7EDcrwJcLFQIPZrCsf7uF7yc').strip()
ADMIN_IDS = {int(x.strip()) for x in os.getenv('ADMIN_IDS', '7519707454').split(',') if x.strip().isdigit()}
WEBAPP_URL = os.getenv('WEBAPP_URL', '').strip().rstrip('/')
PAYMENT_TEXT = os.getenv('PAYMENT_TEXT', 'ငွေလွှဲပြီးပါက Screenshot ကို Bot Chat သို့ ပို့ပါ။')
PRIVATE_CHANNEL_ID = os.getenv('PRIVATE_CHANNEL_ID', '-1005736379080').strip()
CREATOR_INVITE_LINK = os.getenv('CREATOR_INVITE_LINK', '-1005967676156').strip()
DB_PATH = os.getenv('DB_PATH', 'onyx_store.db')
PORT = int(os.getenv('PORT', '8080'))
logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
log = logging.getLogger('onyx')

# Conversation states
(C_CODE_NO, C_COVER, C_CAPTION, C_MEDIA, E_CODE_NO, E_COVER, E_CAPTION, E_MEDIA,
 C_CREATOR_NAME, C_CREATOR_COVER, E_CREATOR_NAME, E_CREATOR_COVER,
 MANUAL_UID, MUSIC) = range(14)
PLANS = {
    'VIP': {'price': 30000, 'desc': 'Licensed local content library access.\nBackup service: 1,000 Ks/month.'},
    'VVIP': {'price': 50000, 'desc': 'Licensed content access with permitted save features.\nBackup service: 1,000 Ks/month.'},
    'PREMIUM': {'price': 50000, 'desc': 'Premium creator library access.\nBackup service: 1,000 Ks/month.'},
}

# ---------------- DB ----------------
def conn():
    c = sqlite3.connect(DB_PATH); c.row_factory = sqlite3.Row; return c

def init_db():
    with conn() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS users(user_id INTEGER PRIMARY KEY, first_name TEXT DEFAULT '', username TEXT DEFAULT '', public_id TEXT UNIQUE, created_at INTEGER);
        CREATE TABLE IF NOT EXISTS plans(user_id INTEGER, plan TEXT, active INTEGER DEFAULT 1, updated_at INTEGER, PRIMARY KEY(user_id,plan));
        CREATE TABLE IF NOT EXISTS codes(id INTEGER PRIMARY KEY AUTOINCREMENT, code_no TEXT UNIQUE, cover_id TEXT, caption TEXT, media_ids TEXT DEFAULT '[]', created_at INTEGER);
        CREATE TABLE IF NOT EXISTS creators(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE, cover_id TEXT, created_at INTEGER);
        CREATE TABLE IF NOT EXISTS payments(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, plan TEXT, receipt_id TEXT DEFAULT '', status TEXT DEFAULT 'AWAITING_RECEIPT', created_at INTEGER, reviewed_at INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT DEFAULT '');
        ''')
        c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES('music_file_id','')")

def register_user(u):
    with conn() as c:
        r = c.execute('SELECT public_id FROM users WHERE user_id=?',(u.id,)).fetchone()
        if r: pid = r['public_id']
        else:
            pid = str(secrets.randbelow(900000000)+100000000)
            c.execute('INSERT INTO users(user_id,first_name,username,public_id,created_at) VALUES(?,?,?,?,?)',
                      (u.id,u.first_name or '',u.username or '',pid,int(time.time())))
        c.execute('UPDATE users SET first_name=?,username=? WHERE user_id=?',(u.first_name or '',u.username or '',u.id))
        return pid

def user_plans(uid):
    with conn() as c: return [r['plan'] for r in c.execute('SELECT plan FROM plans WHERE user_id=? AND active=1',(uid,)).fetchall()]

def admin(uid): return uid in ADMIN_IDS

# ---------------- Mini App ----------------
web = Flask(__name__)
PAGE = r'''<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1"><title>ONYX STORE</title><script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
:root{color-scheme:dark;--bg:#050505;--panel:#111;--line:#292929;--white:#f5f5f5;--muted:#999}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--white);font-family:Arial,sans-serif}button{border:1px solid #eee;border-radius:12px;padding:12px 15px;background:#f4f4f4;color:#050505;font-weight:700;font-size:14px}button.dark{background:#171717;color:#fff;border-color:#333}header{padding:18px 16px 12px;display:flex;align-items:center;justify-content:space-between;gap:10px}.profile{display:flex;align-items:center;gap:11px;min-width:0}.avatar{width:48px;height:48px;border-radius:50%;background:#222;object-fit:cover}.name{font-weight:700;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.small{font-size:11px;color:var(--muted);margin-top:4px}.planline{font-size:11px;color:#ccc;margin-top:5px}.cart{width:45px;height:45px;font-size:19px}.tabs{display:flex;gap:8px;padding:10px 16px}.tab{flex:1;background:#141414;color:#aaa;border:1px solid #292929}.tab.active{background:#eee;color:#080808}main{padding:8px 16px 30px}.title{font-size:15px;font-weight:700;margin:10px 0 13px}.card{background:var(--panel);border:1px solid var(--line);border-radius:18px;overflow:hidden;margin-bottom:14px}.cover{width:100%;aspect-ratio:16/9;object-fit:cover;background:#222;display:block}.body{padding:13px}.caption{font-size:13px;color:#ddd;white-space:pre-wrap;margin:0 0 12px}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}.creator{background:var(--panel);border:1px solid var(--line);border-radius:16px;overflow:hidden}.creator img{width:100%;aspect-ratio:1/1;object-fit:cover;background:#222;display:block}.creator .body{padding:10px}.creator .caption{font-weight:700;margin:0}.page{display:none}.page.active{display:block}.plan-card{border:1px solid #333;background:#111;border-radius:20px;aspect-ratio:4/3;padding:18px;display:flex;flex-direction:column;justify-content:space-between}.price{font-size:27px;font-weight:800;margin:10px 0}.desc{font-size:13px;line-height:1.6;color:#ccc;white-space:pre-line}.dots{display:flex;justify-content:center;gap:6px;margin:12px}.dot{width:6px;height:6px;border-radius:50%;background:#555}.dot.on{background:#fff}.options{display:grid;gap:9px;margin:15px 0}.option{padding:14px;border:1px solid #333;border-radius:13px;background:#111;display:flex;justify-content:space-between;align-items:center}.option.selected{border-color:#fff}.notice{font-size:12px;color:#aaa;line-height:1.5;margin:10px 0}.hidden{display:none!important}#toast{font-size:12px;color:#ddd;padding:10px}
</style></head><body>
<header><div class="profile"><img id="avatar" class="avatar" alt=""><div style="min-width:0"><div id="name" class="name">Telegram User</div><div id="uid" class="small">ID: ---------</div><div id="plans" class="planline">Plans: None</div></div></div><button class="cart" onclick="page('plans')" aria-label="Shop">🛒</button></header>
<div class="tabs"><button id="tc" class="tab active" onclick="tab('codes')">Codes</button><button id="tg" class="tab" onclick="tab('creators')">Creator List</button></div>
<main><section id="catalog" class="page active"><div id="codesPanel"><div class="title">Codes</div><div id="codes"></div></div><div id="creatorsPanel" class="hidden"><div class="title">Creator Library</div><div id="creators" class="grid"></div></div></section>
<section id="plans-page" class="page"><div class="title">Choose your plan</div><div id="planCard" class="plan-card"></div><div class="dots" id="dots"></div><button style="width:100%" onclick="page('checkout')">Purchase a plan</button><button class="dark" style="width:100%;margin-top:9px" onclick="page('catalog')">Back</button></section>
<section id="checkout-page" class="page"><div class="title">Select a plan</div><div id="options" class="options"></div><div class="notice" id="paymentText"></div><button style="width:100%" onclick="pay()">ငွေချေမည်</button><button class="dark" style="width:100%;margin-top:9px" onclick="page('plans')">Back</button></section>
<section id="receipt-page" class="page"><div class="title">Payment Screenshot</div><p class="notice">Bot Chat သို့ပြန်သွားပြီး ငွေလွှဲ Screenshot ပို့ပါ။ Admin က စစ်ဆေးပေးပါမည်။</p><button style="width:100%" onclick="backToBot()">Bot Chat သို့ပြန်ရန်</button></section><div id="toast"></div></main>
<script>
const tgapp=window.Telegram?.WebApp;tgapp?.ready();tgapp?.expand();const u=tgapp?.initDataUnsafe?.user||{};let idx=0,chosen='VIP';const p=[{name:'VIP',price:30000,desc:'Licensed local content library access.\nFull backup service.\nBackup fee: 1,000 Ks/month.'},{name:'VVIP',price:50000,desc:'Licensed content access with permitted save features.\nFull backup service.\nBackup fee: 1,000 Ks/month.'},{name:'PREMIUM',price:50000,desc:'Premium creator library access.\nFull backup service.\nBackup fee: 1,000 Ks/month.'}];
function msg(s){document.getElementById('toast').textContent=s}function page(x){document.querySelectorAll('.page').forEach(e=>e.classList.remove('active'));document.getElementById(x==='catalog'?'catalog':x+'-page').classList.add('active');if(x==='plans')drawPlan();if(x==='checkout')drawOptions()}
function tab(x){codesPanel.classList.toggle('hidden',x!=='codes');creatorsPanel.classList.toggle('hidden',x!=='creators');tc.classList.toggle('active',x==='codes');tg.classList.toggle('active',x==='creators')}
function drawPlan(){let x=p[idx];planCard.innerHTML=`<div><b>${x.name}</b><div class="price">${x.price.toLocaleString()} Ks</div><div class="desc">${x.desc}</div></div><div style="display:flex;justify-content:space-between"><button class="dark" onclick="idx=(idx+2)%3;drawPlan()">‹ Previous</button><button class="dark" onclick="idx=(idx+1)%3;drawPlan()">Next ›</button></div>`;dots.innerHTML=p.map((_,i)=>`<span class="dot ${idx===i?'on':''}"></span>`).join('')}
function drawOptions(){options.innerHTML=p.map(x=>`<div class="option ${chosen===x.name?'selected':''}" onclick="chosen='${x.name}';drawOptions()"><span><b>${x.name}</b><div class="small">${x.price.toLocaleString()} Ks</div></span><b>${chosen===x.name?'●':'○'}</b></div>`).join('')}
async function pay(){let r=await fetch('/api/payment-request',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({initData:tgapp?.initData||'',plan:chosen})});let d=await r.json();if(!r.ok){msg(d.error||'Authentication failed');return}paymentText.textContent=d.payment_text;page('receipt')}
function backToBot(){tgapp?.close();msg('Bot Chat သို့ပြန်ပြီး Screenshot ပို့ပါ။')}
function esc(s){return String(s||'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
async function load(){if(u.first_name)name.textContent=u.first_name+(u.last_name?' '+u.last_name:'');if(u.photo_url)avatar.src=u.photo_url;let r=await fetch('/api/catalog?initData='+encodeURIComponent(tgapp?.initData||''));let d=await r.json();if(!r.ok){msg(d.error||'Open from Telegram');return}uid.textContent='ID: '+d.public_id;plans.textContent='Plans: '+(d.plans.join(', ')||'None');codes.innerHTML=d.codes.map(x=>`<article class="card"><img class="cover" src="${x.cover}" alt=""><div class="body"><p class="caption">${esc(x.caption)}</p><button class="${x.allowed?'':'dark'}" onclick="openCode('${esc(x.number)}',${x.allowed})">${x.allowed?'ကြည့်မည်':'🔒 ကြည့်မည်'}</button></div></article>`).join('')||'<p class="notice">No codes yet.</p>';creators.innerHTML=d.creators.map(x=>`<article class="creator"><img src="${x.cover}" alt=""><div class="body"><p class="caption">${esc(x.name)}</p></div></article>`).join('')||'<p class="notice">No creator items yet.</p>'}
function openCode(n,allowed){if(!allowed){page('plans');msg('Plan ဝယ်ယူထားသူများသာ ကြည့်ရှုနိုင်ပါသည်။');return}tgapp?.sendData(JSON.stringify({action:'open_code',number:n}));tgapp?.close()}
load();
</script></body></html>'''

def verify_init(data):
    if not BOT_TOKEN or not data: return None
    try:
        d=dict(parse_qsl(data,keep_blank_values=True)); got=d.pop('hash',None)
        if not got:return None
        check='\n'.join(f'{k}={v}' for k,v in sorted(d.items()))
        secret=hmac.new(b'WebAppData',BOT_TOKEN.encode(),hashlib.sha256).digest()
        calc=hmac.new(secret,check.encode(),hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calc,got):return None
        if abs(int(time.time())-int(d.get('auth_date','0')))>86400:return None
        return json.loads(d.get('user','{}'))
    except Exception:return None

def request_user():
    data=request.args.get('initData','') or (request.get_json(silent=True) or {}).get('initData','')
    return verify_init(data)

def cover_url(file_id):
    # Serve Telegram-hosted cover through this app without exposing the bot token to JS.
    if not file_id:return ''
    try:
        import requests
        info=requests.get(f'https://api.telegram.org/bot{BOT_TOKEN}/getFile',params={'file_id':file_id},timeout=8).json()
        path=info.get('result',{}).get('file_path')
        return f'/media/{path}' if path else ''
    except Exception:return ''

@web.get('/')
def home(): return render_template_string(PAGE)
@web.get('/health')
def health(): return jsonify(ok=True)
@web.get('/media/<path:file_path>')
def media(file_path):
    try:
        import requests
        r=requests.get(f'https://api.telegram.org/file/bot{BOT_TOKEN}/{file_path}',timeout=15)
        return Response(r.content,status=r.status_code,content_type=r.headers.get('Content-Type','image/jpeg'))
    except Exception:return ('Media unavailable',404)
@web.get('/api/catalog')
def api_catalog():
    u=request_user()
    if not u or not u.get('id'):return jsonify(error='Telegram authentication failed. Open from the Telegram bot.'),401
    class U: pass
    x=U();x.id=int(u['id']);x.first_name=u.get('first_name','');x.username=u.get('username','')
    pid=register_user(x); ps=user_plans(x.id)
    with conn() as c:
        cr=c.execute('SELECT code_no,cover_id,caption FROM codes ORDER BY id DESC').fetchall()
        gr=c.execute('SELECT name,cover_id FROM creators ORDER BY id DESC').fetchall()
    return jsonify(public_id=pid,plans=ps,codes=[{'number':r['code_no'],'cover':cover_url(r['cover_id']),'caption':r['caption'],'allowed':bool(ps)} for r in cr],creators=[{'name':r['name'],'cover':cover_url(r['cover_id'])} for r in gr])
@web.post('/api/payment-request')
def api_payment():
    u=request_user();data=request.get_json(silent=True) or {};plan=str(data.get('plan','')).upper()
    if not u or not u.get('id'):return jsonify(error='Telegram authentication failed.'),401
    if plan not in PLANS:return jsonify(error='Invalid plan'),400
    uid=int(u['id'])
    class U:pass
    x=U();x.id=uid;x.first_name=u.get('first_name','');x.username=u.get('username','');register_user(x)
    with conn() as c:c.execute("INSERT INTO payments(user_id,plan,status,created_at) VALUES(?,?,'AWAITING_RECEIPT',?)",(uid,plan,int(time.time())))
    return jsonify(ok=True,payment_text=PAYMENT_TEXT)

# ---------------- Bot handlers ----------------
def store_keyboard():
    if WEBAPP_URL:return ReplyKeyboardMarkup([[KeyboardButton('🖤 Open ONYX Store',web_app=WebAppInfo(url=WEBAPP_URL))]],resize_keyboard=True)
    return ReplyKeyboardMarkup([[KeyboardButton('Mini App URL not configured')]],resize_keyboard=True)
async def start(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    u=update.effective_user;pid=register_user(u)
    await update.message.reply_text(f'Welcome to ONYX STORE\nYour ID: {pid}\n\nStore ကိုဖွင့်ပါ။',reply_markup=store_keyboard())
    with conn() as c:r=c.execute("SELECT value FROM settings WHERE key='music_file_id'").fetchone()
    if r and r['value']:
        try:await update.message.reply_audio(r['value'])
        except Exception:log.exception('Music send failed')
async def webapp_data(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    try:d=json.loads(update.effective_message.web_app_data.data)
    except Exception:return
    if d.get('action')!='open_code':return
    uid=update.effective_user.id;number=str(d.get('number',''))
    if not user_plans(uid):
        kb=InlineKeyboardMarkup([[InlineKeyboardButton('Plan ဝယ်မည်',web_app=WebAppInfo(url=WEBAPP_URL))]]) if WEBAPP_URL else None
        await update.effective_message.reply_text('Plan ဝယ်ယူထားသူများသာ ကြည့်ရှုနိုင်ပါသည်။',reply_markup=kb);return
    with conn() as c:r=c.execute('SELECT caption,media_ids FROM codes WHERE code_no=?',(number,)).fetchone()
    if not r:await ctx.bot.send_message(uid,'Code မတွေ့ပါ။');return
    ids=json.loads(r['media_ids'] or '[]')
    await ctx.bot.send_message(uid,f'Code: {number}\n{r["caption"]}')
    if PRIVATE_CHANNEL_ID and ids:
        try:await ctx.bot.copy_messages(chat_id=uid,from_chat_id=int(PRIVATE_CHANNEL_ID),message_ids=[int(i) for i in ids])
        except Exception:log.exception('copy_messages failed');await ctx.bot.send_message(uid,'Media ပို့မရပါ။ Admin ကိုဆက်သွယ်ပါ။')
    else:await ctx.bot.send_message(uid,'ဒီ Code အတွက် Media မထည့်ရသေးပါ။')
async def receipt(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    u=update.effective_user;photo=update.message.photo[-1].file_id
    with conn() as c:r=c.execute("SELECT id,plan FROM payments WHERE user_id=? AND status='AWAITING_RECEIPT' ORDER BY id DESC LIMIT 1",(u.id,)).fetchone()
    if not r:await update.message.reply_text('Pending payment မရှိပါ။ Mini App မှ Plan ရွေးပြီး ပြန်စပါ။');return
    with conn() as c:c.execute("UPDATE payments SET receipt_id=?,status='PENDING' WHERE id=?",(photo,r['id']))
    await update.message.reply_text('Screenshot လက်ခံရရှိပါပြီ။ Admin စစ်ဆေးပေးပါမည်။')
    for aid in ADMIN_IDS:
        try:await ctx.bot.send_photo(aid,photo,caption=f'Payment #{r["id"]}\nUser: {u.id}\nPlan: {r["plan"]}',reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton('Approve',callback_data=f'pay:ok:{r["id"]}'),InlineKeyboardButton('Reject',callback_data=f'pay:no:{r["id"]}')]]))
        except Exception:log.exception('Admin notification failed')
async def review_payment(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    q=update.callback_query;await q.answer()
    if not admin(q.from_user.id):return
    _,act,pid=q.data.split(':');pid=int(pid)
    with conn() as c:
        r=c.execute('SELECT user_id,plan,status FROM payments WHERE id=?',(pid,)).fetchone()
        if not r or r['status']!='PENDING':await q.edit_message_caption('Already reviewed.');return
        if act=='ok':
            c.execute('INSERT INTO plans(user_id,plan,active,updated_at) VALUES(?,?,1,?) ON CONFLICT(user_id,plan) DO UPDATE SET active=1,updated_at=excluded.updated_at',(r['user_id'],r['plan'],int(time.time())))
            c.execute("UPDATE payments SET status='APPROVED',reviewed_at=? WHERE id=?",(int(time.time()),pid))
        else:c.execute("UPDATE payments SET status='REJECTED',reviewed_at=? WHERE id=?",(int(time.time()),pid))
    await q.edit_message_caption(f'Payment #{pid}: {act.upper()}')
    await ctx.bot.send_message(r['user_id'],'Payment approved. Your plan is active.' if act=='ok' else 'Payment rejected. Please contact admin.')
    if act=='ok' and r['plan']=='PREMIUM' and CREATOR_INVITE_LINK:
        await ctx.bot.send_message(r['user_id'],f'Creator Library invitation link:\n{CREATOR_INVITE_LINK}')

async def admin_panel(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    if not admin(update.effective_user.id):await update.message.reply_text('Admin only.');return
    kb=InlineKeyboardMarkup([
      [InlineKeyboardButton('➕ Add Code',callback_data='adm:addcode'),InlineKeyboardButton('✏️ Edit Code',callback_data='adm:editcode')],
      [InlineKeyboardButton('➕ Add Creator',callback_data='adm:addcreator'),InlineKeyboardButton('✏️ Edit Creator',callback_data='adm:editcreator')],
      [InlineKeyboardButton('👤 Manual Plan',callback_data='adm:manual'),InlineKeyboardButton('🎵 Set Music',callback_data='adm:music')],
      [InlineKeyboardButton('📊 User Count',callback_data='adm:count')]])
    await update.message.reply_text('ONYX ADMIN PANEL',reply_markup=kb)
async def admin_action(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    q=update.callback_query;await q.answer()
    if not admin(q.from_user.id):return ConversationHandler.END
    a=q.data.split(':')[1]
    prompts={'addcode':('Code Number ပို့ပါ။',C_CODE_NO),'editcode':('ပြင်မည့် Code Number ပို့ပါ။',E_CODE_NO),'addcreator':('Creator Name ပို့ပါ။',C_CREATOR_NAME),'editcreator':('ပြင်မည့် Creator Name ပို့ပါ။',E_CREATOR_NAME),'manual':('Plan ထည့်ပေးမည့် Telegram User ID ပို့ပါ။',MANUAL_UID),'music':('Audio file ပို့ပါ။',MUSIC)}
    if a=='count':
        with conn() as c:n=c.execute('SELECT COUNT(*) n FROM users').fetchone()['n']
        await q.message.reply_text(f'Registered users: {n}');return ConversationHandler.END
    if a in prompts:
        text,state=prompts[a];await q.message.reply_text(text);return state
    return ConversationHandler.END
async def code_no(update,ctx):
    ctx.user_data['code_no']=update.message.text.strip();await update.message.reply_text('Cover photo ပို့ပါ။');return C_COVER
async def code_cover(update,ctx):
    if not update.message.photo:await update.message.reply_text('Photo ပို့ပါ။');return C_COVER
    ctx.user_data['cover']=update.message.photo[-1].file_id;await update.message.reply_text('Caption ပို့ပါ။');return C_CAPTION
async def code_caption(update,ctx):
    ctx.user_data['caption']=update.message.text;ctx.user_data['media_ids']=[]
    await update.message.reply_text('ဒီ Code အတွက် media file/photo/video များကို တစ်ခုချင်းပို့ပါ။ ပြီးရင် /done ပို့ပါ။');return C_MEDIA
async def collect_media(update,ctx):
    if not PRIVATE_CHANNEL_ID:await update.message.reply_text('PRIVATE_CHANNEL_ID မသတ်မှတ်ရသေးပါ။');return C_MEDIA
    try:
        m=await ctx.bot.copy_message(chat_id=int(PRIVATE_CHANNEL_ID),from_chat_id=update.effective_chat.id,message_id=update.message.message_id)
        ctx.user_data.setdefault('media_ids',[]).append(m.message_id)
        await update.message.reply_text(f'Media သိမ်းပြီးပါပြီ ({len(ctx.user_data["media_ids"])}). နောက်ထပ်ပို့ပါ သို့မဟုတ် /done။')
    except Exception:log.exception('copy media');await update.message.reply_text('Private Channel ထဲသို့ copy မရပါ။ Bot ကို Channel Admin ပေးထားပါ။')
    return C_MEDIA
async def finish_code(update,ctx):
    d=ctx.user_data
    with conn() as c:
        try:c.execute('INSERT INTO codes(code_no,cover_id,caption,media_ids,created_at) VALUES(?,?,?,?,?)',(d['code_no'],d['cover'],d['caption'],json.dumps(d.get('media_ids',[])),int(time.time())))
        except sqlite3.IntegrityError:await update.message.reply_text('ဒီ Code Number ရှိပြီးသားပါ။');ctx.user_data.clear();return ConversationHandler.END
    await update.message.reply_text('Code တင်ပြီးပါပြီ။');ctx.user_data.clear();return ConversationHandler.END
async def edit_code_no(update,ctx):
    n=update.message.text.strip()
    with conn() as c:r=c.execute('SELECT code_no FROM codes WHERE code_no=?',(n,)).fetchone()
    if not r:await update.message.reply_text('Code မတွေ့ပါ။');return ConversationHandler.END
    ctx.user_data['edit_no']=n;await update.message.reply_text('အသစ် Cover photo ပို့ပါ။');return E_COVER
async def edit_cover(update,ctx):
    if not update.message.photo:await update.message.reply_text('Photo ပို့ပါ။');return E_COVER
    ctx.user_data['edit_cover']=update.message.photo[-1].file_id;await update.message.reply_text('အသစ် Caption ပို့ပါ။');return E_CAPTION
async def edit_caption(update,ctx):
    ctx.user_data['edit_caption']=update.message.text;ctx.user_data['edit_media']=[];await update.message.reply_text('Media အသစ်များပို့ပါ။ ပြီးရင် /done ပို့ပါ။');return E_MEDIA
async def edit_media(update,ctx):
    if not PRIVATE_CHANNEL_ID:await update.message.reply_text('PRIVATE_CHANNEL_ID မသတ်မှတ်ရသေးပါ။');return E_MEDIA
    try:
        m=await ctx.bot.copy_message(chat_id=int(PRIVATE_CHANNEL_ID),from_chat_id=update.effective_chat.id,message_id=update.message.message_id)
        ctx.user_data.setdefault('edit_media',[]).append(m.message_id);await update.message.reply_text(f'Media သိမ်းပြီး ({len(ctx.user_data["edit_media"])}). /done ပို့ပါ။')
    except Exception:await update.message.reply_text('Media copy မရပါ။');return E_MEDIA
    return E_MEDIA
async def finish_edit_code(update,ctx):
    d=ctx.user_data
    with conn() as c:c.execute('UPDATE codes SET cover_id=?,caption=?,media_ids=? WHERE code_no=?',(d['edit_cover'],d['edit_caption'],json.dumps(d.get('edit_media',[])),d['edit_no']))
    await update.message.reply_text('Code ကို အစအဆုံးပြင်ပြီးပါပြီ။');ctx.user_data.clear();return ConversationHandler.END
async def creator_name(update,ctx):ctx.user_data['creator_name']=update.message.text.strip();await update.message.reply_text('Cover photo ပို့ပါ။');return C_CREATOR_COVER
async def creator_cover(update,ctx):
    if not update.message.photo:await update.message.reply_text('Photo ပို့ပါ။');return C_CREATOR_COVER
    with conn() as c:
        try:c.execute('INSERT INTO creators(name,cover_id,created_at) VALUES(?,?,?)',(ctx.user_data['creator_name'],update.message.photo[-1].file_id,int(time.time())))
        except sqlite3.IntegrityError:await update.message.reply_text('ဒီ Name ရှိပြီးသားပါ။');return ConversationHandler.END
    await update.message.reply_text('Creator တင်ပြီးပါပြီ။');ctx.user_data.clear();return ConversationHandler.END
async def edit_creator_name(update,ctx):
    n=update.message.text.strip()
    with conn() as c:r=c.execute('SELECT name FROM creators WHERE name=?',(n,)).fetchone()
    if not r:await update.message.reply_text('Name မတွေ့ပါ။');return ConversationHandler.END
    ctx.user_data['old_creator']=n;await update.message.reply_text('အသစ် Cover photo ပို့ပါ။');return E_CREATOR_COVER
async def edit_creator_cover(update,ctx):
    if not update.message.photo:await update.message.reply_text('Photo ပို့ပါ။');return E_CREATOR_COVER
    with conn() as c:c.execute('UPDATE creators SET cover_id=? WHERE name=?',(update.message.photo[-1].file_id,ctx.user_data['old_creator']))
    await update.message.reply_text('Creator ပြင်ပြီးပါပြီ။');ctx.user_data.clear();return ConversationHandler.END
async def manual_uid(update,ctx):
    try:uid=int(update.message.text.strip())
    except ValueError:await update.message.reply_text('Telegram User ID မှန်ကန်စွာပို့ပါ။');return MANUAL_UID
    ctx.user_data['manual_uid']=uid
    await update.message.reply_text('Plan ရွေးပါ။',reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton(x,callback_data='manual:'+x) for x in PLANS]]));return ConversationHandler.END
async def manual_plan(update,ctx):
    q=update.callback_query;await q.answer()
    if not admin(q.from_user.id):return
    plan=q.data.split(':',1)[1];uid=ctx.user_data.get('manual_uid')
    if not uid:return
    with conn() as c:c.execute('INSERT INTO plans(user_id,plan,active,updated_at) VALUES(?,?,1,?) ON CONFLICT(user_id,plan) DO UPDATE SET active=1,updated_at=excluded.updated_at',(uid,plan,int(time.time())))
    await q.message.reply_text(f'{uid} အတွက် {plan} ထည့်ပြီးပါပြီ။')
    try:await ctx.bot.send_message(uid,f'Admin က သင့်အတွက် {plan} Plan ထည့်ပေးထားပါသည်။')
    except Exception:pass
    ctx.user_data.clear()
async def set_music(update,ctx):
    if not update.message.audio:await update.message.reply_text('Audio file ပို့ပါ။');return MUSIC
    with conn() as c:c.execute("UPDATE settings SET value=? WHERE key='music_file_id'",(update.message.audio.file_id,))
    await update.message.reply_text('Music သိမ်းပြီးပါပြီ။ /start ပြန်နှိပ်ပါ။');return ConversationHandler.END
async def cancel(update,ctx):ctx.user_data.clear();await update.message.reply_text('Cancelled.');return ConversationHandler.END

# ---------------- Run ----------------
def run_web():web.run(host='0.0.0.0',port=PORT,debug=False,use_reloader=False)
def main():
    if not BOT_TOKEN:raise SystemExit('BOT_TOKEN environment variable မထည့်ရသေးပါ။')
    if not ADMIN_IDS:raise SystemExit('ADMIN_IDS environment variable မထည့်ရသေးပါ။')
    init_db();threading.Thread(target=run_web,daemon=True).start()
    app=Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler('start',start));app.add_handler(CommandHandler('admin',admin_panel))
    app.add_handler(MessageHandler(filters.StatusUpdate.WEB_APP_DATA,webapp_data))
    app.add_handler(CallbackQueryHandler(review_payment,pattern=r'^pay:'))
    app.add_handler(CallbackQueryHandler(manual_plan,pattern=r'^manual:'))
    conv=ConversationHandler(entry_points=[CallbackQueryHandler(admin_action,pattern=r'^adm:')],states={
      C_CODE_NO:[MessageHandler(filters.TEXT & ~filters.COMMAND,code_no)],C_COVER:[MessageHandler(filters.PHOTO,code_cover)],C_CAPTION:[MessageHandler(filters.TEXT & ~filters.COMMAND,code_caption)],C_MEDIA:[MessageHandler(filters.ALL & ~filters.COMMAND,collect_media)],
      E_CODE_NO:[MessageHandler(filters.TEXT & ~filters.COMMAND,edit_code_no)],E_COVER:[MessageHandler(filters.PHOTO,edit_cover)],E_CAPTION:[MessageHandler(filters.TEXT & ~filters.COMMAND,edit_caption)],E_MEDIA:[MessageHandler(filters.ALL & ~filters.COMMAND,edit_media)],
      C_CREATOR_NAME:[MessageHandler(filters.TEXT & ~filters.COMMAND,creator_name)],C_CREATOR_COVER:[MessageHandler(filters.PHOTO,creator_cover)],E_CREATOR_NAME:[MessageHandler(filters.TEXT & ~filters.COMMAND,edit_creator_name)],E_CREATOR_COVER:[MessageHandler(filters.PHOTO,edit_creator_cover)],MANUAL_UID:[MessageHandler(filters.TEXT & ~filters.COMMAND,manual_uid)],MUSIC:[MessageHandler(filters.AUDIO,set_music)]},fallbacks=[CommandHandler('cancel',cancel),CommandHandler('done',finish_code),CommandHandler('done',finish_edit_code)],per_user=True,per_chat=True)
    # /done handler dispatches based on active state using a dedicated handler below.
    async def done(update,ctx):
        if 'edit_no' in ctx.user_data:return await finish_edit_code(update,ctx)
        if 'code_no' in ctx.user_data:return await finish_code(update,ctx)
        await update.message.reply_text('လုပ်ဆောင်နေသော upload မရှိပါ။');return ConversationHandler.END
    conv.fallbacks=[CommandHandler('cancel',cancel),CommandHandler('done',done)]
    app.add_handler(conv)
    # Keep receipt handler after the admin conversation so admin cover photos are not mistaken for receipts.
    app.add_handler(MessageHandler(filters.PHOTO,receipt))
    log.info('ONYX STORE running on port %s',PORT)
    app.run_polling(allowed_updates=Update.ALL_TYPES)
if __name__=='__main__':main()
