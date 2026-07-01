import telebot
from telebot import types
import json
import os
import random
import logging
import threading
from datetime import datetime
import html
from flask import Flask  # به کد اضافه شد

# ==========================================
# 🌐 ساخت وب‌سرور برای بیدار نگه داشتن ربات در رندر
# ==========================================
app = Flask('')

@app.route('/')
def home():
    return "NitroX Bot is Online!"

def run_web_server():
    # رندر پورت را خودش از طریق Environment برمی‌دارد، اگر نبود روی 8080 اجرا می‌شود
    port = int(os.environ.get("PORT", 8080))
    app.run(host='0.0.0.0', port=port)

# اجرای وب‌سرور در یک بخش جداگانه (Thread) تا خللی در کار ربات ایجاد نکند
threading.Thread(target=run_web_server, daemon=True).start()

# ==========================================
# ⚙️ تنظیمات پایه و امنیت
# ==========================================
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

API_TOKEN = os.environ.get('API_TOKEN', '8761043283:AAEX6l222jFn6dK6dYZyl-4-AxVzkiTN3oI')
bot = telebot.TeleBot(API_TOKEN, parse_mode="HTML")

# آیدی ادمین‌ها
ADMIN_S = [8717737626, 8314218528, 8446019606]
CH_ID = "@NitroX_Config"
MY_WALLET = "UQA-TRBWLAI1LLO1EyuSwq45pHqih0lukSqSKxtL6rwwdUGJ"

DB_FILE = 'bot_data.json'
TX_FILE = 'pending_tx.json'

PRICE_PER_GB_TON = 0.04
STARS_TO_TON_RATE = 0.006383

# متغیر موقت برای نگهداری وضعیت خرید/تمدید کاربران
temp_orders = {}

# ==========================================
# 🗄 مدیریت دیتابیس به صورت ایمن (Thread-Safe)
# ==========================================
class SafeDB:
    def __init__(self, filename, default_schema):
        self.filename = filename
        self.lock = threading.RLock()
        self.data = default_schema
        self._load()

    def _load(self):
        with self.lock:
            if not os.path.exists(self.filename):
                with open(self.filename, 'w', encoding='utf-8') as f:
                    json.dump(self.data, f, ensure_ascii=False, indent=4)
            else:
                try:
                    with open(self.filename, 'r', encoding='utf-8') as f:
                        loaded_data = json.load(f)
                        for k, v in self.data.items():
                            if k not in loaded_data:
                                loaded_data[k] = v
                        self.data = loaded_data
                except Exception as e:
                    logging.error(f"Error loading {self.filename}: {e}")

    def save(self):
        with self.lock:
            try:
                with open(self.filename, 'w', encoding='utf-8') as f:
                    json.dump(self.data, f, ensure_ascii=False, indent=4)
            except Exception as e:
                logging.error(f"Error saving {self.filename}: {e}")

default_db_schema = {
    "users": {}, "banned": [], "is_on": True, "sales_on": True,
    "deposit_on": True, "stars_on": True, "disabled_plans": [],
    "disabled_buttons": [], "orders": {}, "custom_buttons": {}, "custom_prices": {},
    "card_number": "", "rial_prices": {}
}
db = SafeDB(DB_FILE, default_db_schema)
tx_db = SafeDB(TX_FILE, {})

# ==========================================
# 📦 سیستم قیمت‌گذاری و پلن‌ها
# ==========================================
PRICES_CONFIG = {}

# تعریف ساختار جدید پلن‌های نامحدود
UNL_DEF = {
    "unl_1m_1u": ("یک ماهه تک کاربر", 2.0),
    "unl_1m_2u": ("یک ماهه دو کاربره", 3.0),
    "unl_2m_1u": ("دو ماهه تک کاربره", 3.8),
    "unl_2m_2u": ("دو ماهه دو کاربره", 5.8),
    "unl_3m_1u": ("سه ماهه تک کاربره", 5.5),
    "unl_3m_2u": ("سه ماهه دو کاربره", 8.5),
    "unl_4m_3u": ("چهار ماهه ۳ کاربره", 12.0),
    "unl_5m_4u": ("پنج ماهه ۴ کاربره", 16.0),
    "unl_6m_5u": ("شش ماهه ۵ کاربره", 20.0)
}

def update_prices_config():
    global PRICES_CONFIG
    PRICES_CONFIG = {}
    custom_prices = db.data.get("custom_prices", {})

    # افزودن پلن‌های نامحدود
    for k, v in UNL_DEF.items():
        price = custom_prices.get(k, v[1])
        PRICES_CONFIG[k] = {"price_ton": round(float(price), 4), "name": f"{v[0]} ♾️", "type": "unl"}

    # افزودن پلن‌های حجمی ۱ تا ۱۰۰ گیگ
    for gb in range(1, 101):
        gb_str = str(gb)
        price = custom_prices.get(gb_str, round(gb * PRICE_PER_GB_TON, 4))
        PRICES_CONFIG[gb_str] = {"price_ton": round(float(price), 4), "name": f"پلن {gb} گیگ", "type": "vol"}

update_prices_config()

# تابع برای مرتب‌سازی پلن‌ها
def sort_plans_key(k):
    return int(k) if k.isdigit() else 9999

MAIN_BUTTONS_MAP = {
    "buy_config": "🛒 خرید کانفیگ پرسرعت NitroX 🚀",
    "free_config": "🎁 کانفیگ رایگان (زیرمجموعه‌گیری) 💎",
    "my_services": "📂 سرویس‌های خریداری شده من 🔑",
    "renew_service": "🔄 تمدید سرویس",
    "my_account": "👤 حساب کاربری من 💎"
}

# ==========================================
# 🛠 توابع کمکی
# ==========================================
def is_subscribed(uid):
    if int(uid) in ADMIN_S: return True
    try:
        member = bot.get_chat_member(CH_ID, int(uid))
        return member.status in ['member', 'administrator', 'creator']
    except Exception:
        return True

def safe_html(text):
    return html.escape(str(text)) if text else "نامشخص"

def cancel_reply_menu():
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=1)
    markup.add(types.KeyboardButton("❌ لغو عملیات"))
    return markup

def user_reply_menu(uid):
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    disabled_btns = db.data.get("disabled_buttons", [])
    buttons_to_add = []
    for k, v in MAIN_BUTTONS_MAP.items():
        if k not in disabled_btns:
            buttons_to_add.append(types.KeyboardButton(v))
    markup.add(*buttons_to_add)

    custom_btns = db.data.get("custom_buttons", {})
    if custom_btns:
        markup.add(*[types.KeyboardButton(btn_name) for btn_name in custom_btns.keys()])
    if int(uid) in ADMIN_S:
        markup.add(types.KeyboardButton("⚙️ پنل مدیریت ادمین 🛠"))
    return markup

def admin_reply_menu():
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    markup.add(
        types.KeyboardButton("📊 آمار ربات"), types.KeyboardButton("🔄 وضعیت روشن/خاموش ربات"),
        types.KeyboardButton("🛍 وضعیت فروش کانفیگ"), types.KeyboardButton("💳 وضعیت افزایش موجودی"),
        types.KeyboardButton("⭐ روشن کردن پرداخت استارز"), types.KeyboardButton("🚫 خاموش کردن پرداخت استارز"),
        types.KeyboardButton("📋 خروجی لیست کاربران"), types.KeyboardButton("🔎 بررسی خرید کاربر"),
        types.KeyboardButton("🚫 مدیریت موجودی پلن‌ها"), types.KeyboardButton("💰 تغییر دستی قیمت پلن"),
        types.KeyboardButton("💵 تغییر قیمت ریالی پلن"), types.KeyboardButton("💳 تغییر شماره کارت"),
        types.KeyboardButton("💰 مدیریت موجودی کاربر"),
        types.KeyboardButton("➕ ساخت دکمه دلخواه"), types.KeyboardButton("➖ حذف دکمه دلخواه"),
        types.KeyboardButton("📢 ارسال پیام همگانی"), types.KeyboardButton("🚫 مسدود کردن کاربر (Ban)"),
        types.KeyboardButton("✅ آزاد سازی کاربر (Unban)"), types.KeyboardButton("✉️ ارسال پیام به کاربر خاص"),
        types.KeyboardButton("🔙 بازگشت به منوی کاربران")
    )
    return markup

def build_plans_keyboard(page=1, cat='vol', is_renew=False, renew_idx=None):
    markup = types.InlineKeyboardMarkup(row_width=1)

    if cat == 'vol':
        available_keys = sorted([k for k in PRICES_CONFIG if PRICES_CONFIG[k].get('type') == 'vol' and k not in db.data.get("disabled_plans", [])], key=sort_plans_key)
    else:
        available_keys = sorted([k for k in PRICES_CONFIG if PRICES_CONFIG[k].get('type') == 'unl' and k not in db.data.get("disabled_plans", [])])

    if not available_keys:
        markup.add(types.InlineKeyboardButton("⚠️ در حال حاضر هیچ پلنی موجود نیست", callback_data="none"))
        return markup

    per_page = 5
    start_idx = (page - 1) * per_page
    page_keys = available_keys[start_idx:start_idx + per_page]

    for k in page_keys:
        v = PRICES_CONFIG[k]
        cb_data = f"renew_pay_{k}_{renew_idx}" if is_renew else f"select_pay_{k}"
        markup.add(types.InlineKeyboardButton(f"📦 {v['name']} | {v['price_ton']} TON", callback_data=cb_data))

    nav_buttons = []
    if page > 1:
        nav_buttons.append(types.InlineKeyboardButton("⬅️ قبلی", callback_data=f"user_page_{page-1}_{cat}"))
    if start_idx + per_page < len(available_keys):
        nav_buttons.append(types.InlineKeyboardButton("بعدی ➡️", callback_data=f"user_page_{page+1}_{cat}"))

    if nav_buttons: markup.row(*nav_buttons)
    return markup

def build_admin_plans_keyboard(page=1):
    markup = types.InlineKeyboardMarkup(row_width=1)
    keys_vol = sorted([k for k in PRICES_CONFIG if PRICES_CONFIG[k].get('type') == 'vol'], key=sort_plans_key)
    keys_unl = sorted([k for k in PRICES_CONFIG if PRICES_CONFIG[k].get('type') == 'unl'])
    keys = keys_vol + keys_unl

    per_page = 5
    start_idx = (page - 1) * per_page
    page_keys = keys[start_idx:start_idx + per_page]

    for k in page_keys:
        v = PRICES_CONFIG[k]
        status = "✅" if k not in db.data.get("disabled_plans", []) else "❌"
        markup.add(types.InlineKeyboardButton(f"{v['name']} | {status}", callback_data=f"toggle_p_{k}_{page}"))

    nav_buttons = []
    if page > 1:
        nav_buttons.append(types.InlineKeyboardButton("⬅️ قبلی", callback_data=f"admin_plpage_{page-1}"))
    if start_idx + per_page < len(keys):
        nav_buttons.append(types.InlineKeyboardButton("بعدی ➡️", callback_data=f"admin_plpage_{page+1}"))

    if nav_buttons: markup.row(*nav_buttons)
    return markup

def check_cancel(message):
    if message.text == "❌ لغو عملیات":
        uid = message.from_user.id
        bot.clear_step_handler_by_chat_id(message.chat.id)
        if uid in ADMIN_S:
            bot.send_message(message.chat.id, "❌ عملیات جاری لغو شد.", reply_markup=admin_reply_menu())
        else:
            bot.send_message(message.chat.id, "❌ عملیات جاری لغو شد.", reply_markup=user_reply_menu(uid))
        return True
    return False

# ==========================================
# 📩 هندلرهای پیام متنی
# ==========================================
@bot.message_handler(commands=['start'])
def start_cmd(message):
    uid = str(message.from_user.id)
    if uid in db.data.get("banned", []):
        bot.send_message(message.chat.id, "❌ شما از دسترسی به این ربات مسدود شده‌اید.")
        return
    if not is_subscribed(message.from_user.id):
        markup = types.InlineKeyboardMarkup().add(
            types.InlineKeyboardButton("📢 عضویت در کانال", url=f"https://t.me/{CH_ID[1:]}"),
            types.InlineKeyboardButton("✅ عضو شدم (ورود)", callback_data='check_sub_status')
        )
        bot.send_message(message.chat.id, f"⚠️ برای استفاده ابتدا باید عضو کانال شوید:\n{CH_ID}", reply_markup=markup)
        return
    if not db.data.get("is_on", True) and int(uid) not in ADMIN_S:
        bot.send_message(message.chat.id, "😴 ربات در حال حاضر خاموش است.")
        return

    args = message.text.split()
    inviter = str(args[1].replace("ref", "")).strip() if len(args) > 1 and args[1].startswith("ref") else None

    with db.lock:
        if uid not in db.data["users"]:
            ref_by = inviter if (inviter and inviter != uid and inviter in db.data["users"]) else None
            db.data["users"][uid] = {
                "name": message.from_user.first_name,
                "username": message.from_user.username,
                "balance": 0.0,
                "referred_by": ref_by
            }
            db.save()
            if ref_by:
                try: bot.send_message(int(ref_by), "🎉 یک کاربر جدید با لینک شما عضو ربات شد!\nدر صورت اولین خرید او، 0.07 TON دریافت می‌کنید.")
                except: pass
        else:
            if "balance" not in db.data["users"][uid]: db.data["users"][uid]["balance"] = 0.0
            if "referred_by" not in db.data["users"][uid]:
                db.data["users"][uid]["referred_by"] = inviter if (inviter and inviter != uid and inviter in db.data["users"]) else None
            db.save()

    fname = safe_html(message.from_user.first_name)
    bot.send_message(message.chat.id, f"👋 سلام {fname}!\nبه دنیای سرعت <b>نیتروکس</b> خوش آمدی. 🔥", reply_markup=user_reply_menu(uid))

@bot.message_handler(func=lambda message: True)
def handle_text_buttons(message):
    uid = str(message.from_user.id)
    is_admin = int(uid) in ADMIN_S

    if uid in db.data.get("banned", []):
        bot.send_message(message.chat.id, "❌ شما مسدود هستید.")
        return

    if check_cancel(message): return

    custom_btns = db.data.get("custom_buttons", {})
    if message.text in custom_btns:
        if not db.data.get("is_on", True) and not is_admin:
            bot.send_message(message.chat.id, "😴 ربات در حال حاضر خاموش است.")
            return
        bot.send_message(message.chat.id, custom_btns[message.text])
        return

    if not db.data.get("is_on", True) and not is_admin:
        bot.send_message(message.chat.id, "😴 ربات در حال حاضر خاموش است.")
        return

    if message.text == MAIN_BUTTONS_MAP["buy_config"]:
        if not db.data.get("sales_on", True) and not is_admin:
            bot.send_message(message.chat.id, "⚠️ در حال حاضر بخش خرید کانفیگ موقتاً غیرفعال است.")
            return

        markup = types.InlineKeyboardMarkup(row_width=2)
        markup.add(
            types.InlineKeyboardButton("📦 پلن‌های حجمی", callback_data="buy_cat_vol"),
            types.InlineKeyboardButton("♾️ پلن‌های نامحدود", callback_data="buy_cat_unl")
        )
        bot.send_message(message.chat.id, "🚀 لطفاً دسته‌بندی پلن مورد نظر خود را انتخاب کنید:", reply_markup=markup)

    elif message.text == MAIN_BUTTONS_MAP["my_account"]:
        user = db.data["users"].get(uid, {"balance": 0.0})
        current_bal = float(user.get('balance', 0.0))
        txt = f"👤 <b>حساب کاربری شما</b>\n━━━━━━━━━━━━━━\n🆔 آیدی شما: <code>{uid}</code>\n💰 موجودی شما: <code>{current_bal:.4f} TON</code>\n━━━━━━━━━━━━━━"
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(types.InlineKeyboardButton("➕ افزایش موجودی حساب", callback_data='deposit_account'), types.InlineKeyboardButton("📜 تاریخچه تراکنش‌ها", callback_data='wallet_history'))
        bot.send_message(message.chat.id, txt, reply_markup=markup)

    elif message.text == MAIN_BUTTONS_MAP["free_config"]:
        bot_info = bot.get_me()
        ref_link = f"https://t.me/{bot_info.username}?start=ref{uid}"
        txt = f"🎁 <b>سیستم زیرمجموعه‌گیری نیتروکس</b>\n━━━━━━━━━━━━━━\nبا دعوت دوستان خود به ربات، از خریدهای آن‌ها سود دریافت کنید!\n\n💰 با خرید هر کدام از زیرمجموعه‌های شما، مبلغ <b>0.07 TON</b> به موجودی شما اضافه می‌شود.\n\n🔗 <b>لینک دعوت اختصاصی شما:</b>\n<code>{ref_link}</code>"
        bot.send_message(message.chat.id, txt)

    elif message.text == MAIN_BUTTONS_MAP["my_services"]:
        user_orders = db.data.get("orders", {}).get(uid, [])
        if not user_orders:
            bot.send_message(message.chat.id, "❌ شما هنوز هیچ سرویسی خریداری نکرده‌اید.")
            return
        markup = types.InlineKeyboardMarkup(row_width=1)
        for i, order in enumerate(user_orders):
            cname = order.get('custom_name', order['name'])
            markup.add(types.InlineKeyboardButton(f"📦 {cname}", callback_data=f"view_service_{i}"))
        bot.send_message(message.chat.id, "📂 لیست سرویس‌های شما آماده است.\nجهت مشاهده لینک روی سرویس مورد نظر کلیک کنید:", reply_markup=markup)

    elif message.text == MAIN_BUTTONS_MAP["renew_service"]:
        user_orders = db.data.get("orders", {}).get(uid, [])
        if not user_orders:
            bot.send_message(message.chat.id, "❌ شما هیچ سرویسی برای تمدید ندارید.")
            return
        markup = types.InlineKeyboardMarkup(row_width=1)
        for i, order in enumerate(user_orders):
            cname = order.get('custom_name', order['name'])
            markup.add(types.InlineKeyboardButton(f"🔄 تمدید {cname}", callback_data=f"start_renew_{i}"))
        bot.send_message(message.chat.id, "👇 برای تمدید، روی سرویس مورد نظر کلیک کنید:", reply_markup=markup)

    elif message.text == "⚙️ پنل مدیریت ادمین 🛠" and is_admin:
        status_text = "🟢 روشن" if db.data.get("is_on", True) else "🔴 خاموش"
        stars_status = "🟢 روشن" if db.data.get("stars_on", True) else "🔴 خاموش"
        bot.send_message(message.chat.id, f"⚡️ <b>به پنل مدیریت خوش آمدید</b> ⚡️\n━━━━━━━━━━━━━━\n👥 تعداد کاربران: <code>{len(db.data.get('users', {}))}</code>\n🔄 وضعیت ربات: {status_text}\n⭐ وضعیت پرداخت استارز: {stars_status}", reply_markup=admin_reply_menu())

    elif message.text == "🔙 بازگشت به منوی کاربران" and is_admin:
        bot.send_message(message.chat.id, "🔙 به منوی اصلی کاربران هدایت شدید.", reply_markup=user_reply_menu(uid))

    elif message.text == "⭐ روشن کردن پرداخت استارز" and is_admin:
        db.data["stars_on"] = True
        db.save()
        bot.send_message(message.chat.id, "✅ پرداخت با استارز با موفقیت <b>روشن</b> شد. ⭐")

    elif message.text == "🚫 خاموش کردن پرداخت استارز" and is_admin:
        db.data["stars_on"] = False
        db.save()
        bot.send_message(message.chat.id, "🚫 پرداخت با استارز با موفقیت <b>خاموش</b> شد.")

    elif message.text == "📊 آمار ربات" and is_admin:
        today = datetime.now().strftime("%Y-%m-%d")
        total_sales_ton = 0
        order_count = 0
        for u_id, orders in db.data.get("orders", {}).items():
            for o in orders:
                if o.get('date', '').startswith(today):
                    for pk, pv in PRICES_CONFIG.items():
                        if pv['name'] == o['name']:
                            total_sales_ton += pv['price_ton']
                            order_count += 1
        stat_txt = f"📊 <b>آمار فروش امروز ({today})</b>\n━━━━━━━━━━━━━━\n💎 مجموع درآمد: <code>{total_sales_ton:.4f} TON</code>\n📦 تعداد سفارشات: <code>{order_count}</code>"
        bot.send_message(message.chat.id, stat_txt)

    elif message.text == "🔄 وضعیت روشن/خاموش ربات" and is_admin:
        db.data["is_on"] = not db.data.get("is_on", True)
        db.save()
        bot.send_message(message.chat.id, f"🔄 وضعیت کلی ربات تغییر کرد: {'🟢 روشن' if db.data['is_on'] else '🔴 خاموش'}")

    elif message.text == "🛍 وضعیت فروش کانفیگ" and is_admin:
        db.data["sales_on"] = not db.data.get("sales_on", True)
        db.save()
        bot.send_message(message.chat.id, f"🔄 وضعیت فروش کانفیگ تغییر کرد: {'🟢 فعال' if db.data['sales_on'] else '🔴 غیرفعال'}")

    elif message.text == "💳 وضعیت افزایش موجودی" and is_admin:
        db.data["deposit_on"] = not db.data.get("deposit_on", True)
        db.save()
        bot.send_message(message.chat.id, f"🔄 وضعیت افزایش موجودی تغییر کرد: {'🟢 فعال' if db.data['deposit_on'] else '🔴 غیرفعال'}")

    elif message.text == "📋 خروجی لیست کاربران" and is_admin:
        users_list = db.data.get("users", {})
        if not users_list:
            bot.send_message(message.chat.id, "کاربری یافت نشد.")
            return
        txt = "📋 <b>لیست کامل کاربران ربات:</b>\n━━━━━━━━━━━━━━\n"
        for u_id, info in users_list.items():
            username_raw = f"@{info['username']}" if info.get('username') else "بدون آیدی"
            bal_show = float(info.get('balance', 0.0))
            txt += f"👤 نام: {safe_html(info.get('name'))}\n🆔 عددی: <code>{u_id}</code>\n🔑 یوزرنیم: {safe_html(username_raw)}\n💰 موجودی: <code>{bal_show:.4f} TON</code>\n\n"
            if len(txt) > 3500:
                bot.send_message(message.chat.id, txt)
                txt = ""
        if txt: bot.send_message(message.chat.id, txt)

    elif message.text == "🔎 بررسی خرید کاربر" and is_admin:
        msg = bot.send_message(message.chat.id, "🔎 آیدی عددی کاربر مورد نظر را وارد کنید:", reply_markup=cancel_reply_menu())
        bot.register_next_step_handler(msg, check_user_orders_step)

    elif message.text == "📢 ارسال پیام همگانی" and is_admin:
        msg = bot.send_message(message.chat.id, "📢 متن پیام همگانی خود را ارسال کنید:", reply_markup=cancel_reply_menu())
        bot.register_next_step_handler(msg, broadcast_step)

    elif message.text in ["🚫 مسدود کردن کاربر (Ban)", "✅ آزاد سازی کاربر (Unban)"] and is_admin:
        action = "ban" if "مسدود" in message.text else "unban"
        msg = bot.send_message(message.chat.id, f"آیدی عددی کاربر مورد نظر جهت {message.text.split(' ')[1]}:", reply_markup=cancel_reply_menu())
        bot.register_next_step_handler(msg, process_admin_action, action)

    elif message.text == "✉️ ارسال پیام به کاربر خاص" and is_admin:
        msg = bot.send_message(message.chat.id, "✉️ آیدی عددی کاربر مقصد را وارد کنید:", reply_markup=cancel_reply_menu())
        bot.register_next_step_handler(msg, admin_msg_step1)

    elif message.text == "🚫 مدیریت موجودی پلن‌ها" and is_admin:
        bot.send_message(message.chat.id, "⚙️ منوی مدیریت پلن‌ها (صفحه ۱):", reply_markup=build_admin_plans_keyboard(page=1))

    elif message.text == "💰 تغییر دستی قیمت پلن" and is_admin:
        valid_unls = ", ".join(UNL_DEF.keys())
        msg = bot.send_message(message.chat.id, f"✍️ حجم پلن را به صورت <b>عدد</b> (بین ۱ تا ۱۰۰) وارد کنید.\n\n(برای تغییر قیمت پلن‌های نامحدود، یکی از کدهای زیر را وارد کنید):\n<code>{valid_unls}</code>", reply_markup=cancel_reply_menu())
        bot.register_next_step_handler(msg, admin_change_price_step1)

    elif message.text == "💳 تغییر شماره کارت" and is_admin:
        msg = bot.send_message(message.chat.id, "💳 لطفاً شماره کارت جدید خود را جهت پرداخت‌های ریالی وارد کنید:", reply_markup=cancel_reply_menu())
        bot.register_next_step_handler(msg, admin_change_card_step)

    elif message.text == "💵 تغییر قیمت ریالی پلن" and is_admin:
        valid_unls = ", ".join(UNL_DEF.keys())
        msg = bot.send_message(message.chat.id, f"✍️ شناسه پلن مورد نظر (عدد حجم یا کدهای نامحدود) را وارد کنید:\n<code>{valid_unls}</code>", reply_markup=cancel_reply_menu())
        bot.register_next_step_handler(msg, admin_change_rial_price_step1)
        
    elif message.text == "💰 مدیریت موجودی کاربر" and is_admin:
        msg = bot.send_message(message.chat.id, "🔎 آیدی عددی کاربر مورد نظر را جهت افزایش یا کسر موجودی وارد کنید:", reply_markup=cancel_reply_menu())
        bot.register_next_step_handler(msg, admin_manage_balance_step1)

    elif message.text == "➕ ساخت دکمه دلخواه" and is_admin:
        msg = bot.send_message(message.chat.id, "✍️ <b>اسم دکمه جدید</b> را وارد کنید:", reply_markup=cancel_reply_menu())
        bot.register_next_step_handler(msg, create_btn_step1)

    elif message.text == "➖ حذف دکمه دلخواه" and is_admin:
        if not db.data.get("custom_buttons"):
            bot.send_message(message.chat.id, "❌ هیچ دکمه دلخواهی ساخته نشده است.")
            return
        markup = types.InlineKeyboardMarkup(row_width=1)
        for btn_name in db.data["custom_buttons"].keys():
            markup.add(types.InlineKeyboardButton(f"🗑 {btn_name}", callback_data=f"del_btn_{btn_name}"))
        bot.send_message(message.chat.id, "👇 روی دکمه‌ای که می‌خواهید حذف شود کلیک کنید:", reply_markup=markup)

# ==========================================
# 🔄 استپ‌های ادمین و کاربر
# ==========================================
def admin_change_price_step1(message):
    if check_cancel(message): return
    gb_input = message.text.strip().lower()

    if not (gb_input in UNL_DEF or (gb_input.isdigit() and 1 <= int(gb_input) <= 100)):
        msg = bot.send_message(message.chat.id, "❌ ورودی نامعتبر است!\nعدد بین 1 تا 100 بفرستید یا یکی از کدهای پلن نامحدود را وارد کنید:")
        bot.register_next_step_handler(msg, admin_change_price_step1)
        return

    msg = bot.send_message(message.chat.id, f"💵 اکنون قیمت جدید پلن <b>{gb_input}</b> را به واحد <b>TON</b> وارد کنید:\nمثال: <code>0.25</code>", reply_markup=cancel_reply_menu())
    bot.register_next_step_handler(msg, admin_change_price_step2, gb_input)

def admin_change_price_step2(message, gb_input):
    if check_cancel(message): return
    try:
        new_price = float(message.text.strip())
        if new_price < 0: raise ValueError
    except:
        msg = bot.send_message(message.chat.id, "❌ قیمت نامعتبر است. مجدد تلاش کنید:")
        bot.register_next_step_handler(msg, admin_change_price_step2, gb_input)
        return

    db.data["custom_prices"][str(gb_input)] = new_price
    db.save()
    update_prices_config()

    plan_name = UNL_DEF[gb_input][0] if gb_input in UNL_DEF else f"{gb_input} گیگ"
    bot.send_message(message.chat.id, f"✅ قیمت پلن <b>{plan_name}</b> با موفقیت به <b>{new_price} TON</b> تغییر یافت.", reply_markup=admin_reply_menu())

def create_btn_step1(message):
    if check_cancel(message): return
    btn_name = message.text.strip()
    msg = bot.send_message(message.chat.id, f"📝 متن پاسخی که با کلیک روی دکمه «{btn_name}» فرستاده شود را بنویسید:", reply_markup=cancel_reply_menu())
    bot.register_next_step_handler(msg, create_btn_step2, btn_name)

def create_btn_step2(message, btn_name):
    if check_cancel(message): return
    db.data["custom_buttons"][btn_name] = message.text.strip()
    db.save()
    bot.send_message(message.chat.id, f"✅ دکمه «{btn_name}» ساخته شد.", reply_markup=admin_reply_menu())

def process_config_name_step(message, p_id):
    if check_cancel(message): return
    custom_name = message.text.strip()
    uid = str(message.from_user.id)
    if uid not in temp_orders: temp_orders[uid] = {}
    temp_orders[uid] = {"custom_name": custom_name, "is_renew": False, "renew_idx": None}

    ask_pay_method(message.chat.id, p_id, uid)

def ask_pay_method(chat_id, p_id, uid, is_admin=False):
    v = PRICES_CONFIG[p_id]
    markup = types.InlineKeyboardMarkup(row_width=1)

    if db.data.get("stars_on", True) or is_admin:
        markup.add(types.InlineKeyboardButton("⭐ پرداخت مستقیم با استارز (Stars)", callback_data=f"order_stars_{p_id}"))
    
    markup.add(
        types.InlineKeyboardButton("💳 پرداخت کارت به کارت (ریالی)", callback_data=f"order_card_{p_id}"),
        types.InlineKeyboardButton("💎 پرداخت با رمز ارز (ارسال رسید)", callback_data=f"order_receipt_{p_id}"),
        types.InlineKeyboardButton("💰 خرید با موجودی حساب ربات", callback_data=f"buy_wallet_{p_id}"),
        types.InlineKeyboardButton("🔙 بازگشت", callback_data=f"back_to_plans_{v['type']}")
    )
    bot.send_message(chat_id, f"❓ نحوه پرداخت برای <b>{v['name']}</b> را انتخاب کنید:", reply_markup=markup)

# ==========================================
# 🔘 هندلرهای کالبک (دکمه‌های شیشه‌ای)
# ==========================================
@bot.callback_query_handler(func=lambda call: True)
def handle_queries(call):
    uid = str(call.from_user.id)
    is_admin = int(uid) in ADMIN_S

    if not db.data.get("is_on", True) and not is_admin:
        bot.answer_callback_query(call.id, "😴 ربات خاموش است.", show_alert=True)
        return

    if call.data == 'check_sub_status':
        if is_subscribed(uid):
            bot.delete_message(call.message.chat.id, call.message.message_id)
            bot.send_message(call.message.chat.id, "✅ عضویت شما تایید شد!", reply_markup=user_reply_menu(uid))
        else:
            bot.answer_callback_query(call.id, "❌ شما هنوز عضو کانال نشده‌اید!", show_alert=True)

    elif call.data.startswith("del_btn_"):
        btn_name = call.data.replace("del_btn_", "")
        if btn_name in db.data.get("custom_buttons", {}):
            del db.data["custom_buttons"][btn_name]
            db.save()
            bot.edit_message_text(f"🗑 دکمه «{btn_name}» با موفقیت حذف شد.", call.message.chat.id, call.message.message_id)
        else:
            bot.answer_callback_query(call.id, "❌ این دکمه یافت نشد.", show_alert=True)

    elif call.data.startswith("buy_cat_"):
        if not db.data.get("sales_on", True) and not is_admin:
            bot.answer_callback_query(call.id, "⚠️ بخش خرید موقتاً غیرفعال است.", show_alert=True)
            return
        cat = call.data.split("_")[2]
        bot.edit_message_text(f"🚀 پلن مورد نظر خود را انتخاب کنید (صفحه 1):", call.message.chat.id, call.message.message_id, reply_markup=build_plans_keyboard(page=1, cat=cat))

    elif call.data.startswith("start_renew_"):
        idx = int(call.data.split("_")[2])
        user_orders = db.data.get("orders", {}).get(uid, [])
        if idx >= len(user_orders): return
        order = user_orders[idx]

        cat = 'unl' if "نامحدود" in order['name'] else 'vol'

        bot.edit_message_text("🔄 لطفا پلن مورد نظر برای تمدید را انتخاب کنید:", call.message.chat.id, call.message.message_id, reply_markup=build_plans_keyboard(page=1, cat=cat, is_renew=True, renew_idx=idx))

    elif call.data.startswith("user_page_"):
        if not db.data.get("sales_on", True) and not is_admin:
            bot.answer_callback_query(call.id, "⚠️ بخش خرید موقتاً غیرفعال است.", show_alert=True)
            return
        parts = call.data.split("_")
        page = int(parts[2])
        cat = parts[3] if len(parts) > 3 else 'vol'
        bot.edit_message_text(f"🚀 پلن مورد نظر خود را انتخاب کنید (صفحه {page}):", call.message.chat.id, call.message.message_id, reply_markup=build_plans_keyboard(page, cat))

    elif call.data.startswith("admin_plpage_"):
        page = int(call.data.split("_")[2])
        bot.edit_message_text(f"⚙️ منوی مدیریت پلن‌ها (صفحه {page}):", call.message.chat.id, call.message.message_id, reply_markup=build_admin_plans_keyboard(page))

    elif call.data == 'deposit_account':
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(
            types.InlineKeyboardButton("💳 کارت به کارت / ولت (تون)", callback_data='deposit_via_ton'),
            types.InlineKeyboardButton("🌟 پرداخت با تلگرام استارز (Stars)", callback_data='deposit_via_stars')
        )
        bot.edit_message_text("👇 نحوه افزایش موجودی حساب خود را انتخاب کنید:", call.message.chat.id, call.message.message_id, reply_markup=markup)

    elif call.data == 'deposit_via_ton':
        msg = bot.send_message(call.message.chat.id, "💰 <b>مقدار معادل TON برای شارژ را وارد کنید:</b>\n\n❌ برای لغو، دکمه لغو را بزنید.", reply_markup=cancel_reply_menu())
        bot.register_next_step_handler(msg, process_deposit_amount_step)

    elif call.data == 'deposit_via_stars':
        if not db.data.get("deposit_on", True) and not is_admin:
            bot.answer_callback_query(call.id, "⚠️ افزایش موجودی غیرفعال است.", show_alert=True)
            return
        if not db.data.get("stars_on", True) and not is_admin:
            bot.answer_callback_query(call.id, "⚠️ پرداخت با استارز در حال حاضر غیرفعال است.", show_alert=True)
            return
        msg = bot.send_message(call.message.chat.id, f"⭐ <b>تعداد استارز (Stars) مورد نظر خود را برای شارژ وارد کنید:</b>\n\nنکته: هر ۱ استارز معادل <code>{STARS_TO_TON_RATE}</code> حساب کاربری شما را شارژ می‌کند.\n\n❌ برای لغو، دکمه لغو را بزنید.", reply_markup=cancel_reply_menu())
        bot.register_next_step_handler(msg, process_stars_deposit_step)

    elif call.data == 'wallet_history':
        user_orders = db.data.get("orders", {}).get(uid, [])
        if not user_orders:
            bot.answer_callback_query(call.id, "📜 تراکنش یا خریدی یافت نشد.", show_alert=True)
            return
        txt = "📜 <b>تاریخچه تراکنش‌ها:</b>\n\n"
        for i, order in enumerate(user_orders, 1):
            cname = order.get('custom_name', order['name'])
            txt += f"{i}. 📦 سرویس: {cname}\n📅 تاریخ: {order['date']}\n\n"
        bot.send_message(call.message.chat.id, txt)

    elif call.data.startswith("view_service_"):
        idx = int(call.data.split("_")[2])
        user_orders = db.data.get("orders", {}).get(uid, [])
        if idx < len(user_orders):
            order = user_orders[idx]
            cname = order.get('custom_name', order['name'])
            order_detail = f"🚀 <b>اطلاعات سرویس خریداری شده</b>\n━━━━━━━━━━━━━━\n🎁 نام کانفیگ: <code>{cname}</code>\n📦 پلن اصلی: <code>{order['name']}</code>\n📅 تاریخ: <code>{order['date']}</code>\n🔗 <b>لینک اتصال:</b>\n<code>{safe_html(order['link'])}</code>\n━━━━━━━━━━━━━━"
            bot.send_message(call.message.chat.id, order_detail)

    elif call.data.startswith("admin_view_order_"):
        parts = call.data.split("_")
        target_uid = parts[3]
        idx = int(parts[4])
        user_orders = db.data.get("orders", {}).get(target_uid, [])
        if idx < len(user_orders):
            order = user_orders[idx]
            cname = order.get('custom_name', order['name'])
            bot.send_message(call.message.chat.id, f"💎 <b>جزئیات کانفیگ کاربر {target_uid}</b>\n━━━━━━━━━━━━━━\n📦 نام: {cname}\nنوع پلن: {order['name']}\n📅 تاریخ: {order['date']}\n🔗 لینک کانفیگ:\n<code>{safe_html(order['link'])}</code>")

    elif call.data.startswith("select_pay_"):
        if not db.data.get("sales_on", True) and not is_admin:
            bot.answer_callback_query(call.id, "⚠️ این بخش موقتاً غیرفعال است.", show_alert=True)
            return
        p_id = call.data.replace("select_pay_", "")
        msg = bot.send_message(call.message.chat.id, "✍️ <b>لطفاً یک نام دلخواه برای کانفیگ خود انتخاب کنید:</b>", reply_markup=cancel_reply_menu())
        bot.register_next_step_handler(msg, process_config_name_step, p_id)

    elif call.data.startswith("renew_pay_"):
        rest = call.data.replace("renew_pay_", "")
        parts = rest.rsplit("_", 1)
        p_id = parts[0]
        renew_idx = int(parts[1])

        user_orders = db.data.get("orders", {}).get(uid, [])
        old_cname = user_orders[renew_idx].get('custom_name', 'بدون نام') if renew_idx < len(user_orders) else 'بدون نام'

        if uid not in temp_orders: temp_orders[uid] = {}
        temp_orders[uid] = {"custom_name": old_cname, "is_renew": True, "renew_idx": renew_idx}

        ask_pay_method(call.message.chat.id, p_id, uid, is_admin)

    elif call.data.startswith("back_to_plans_"):
        cat = call.data.split("_")[3] if len(call.data.split("_")) > 3 else 'vol'
        bot.edit_message_text("🚀 پلن مورد نظر خود را انتخاب کنید:", call.message.chat.id, call.message.message_id, reply_markup=build_plans_keyboard(page=1, cat=cat))

    elif call.data.startswith("order_stars_"):
        if not db.data.get("stars_on", True) and not is_admin:
            bot.answer_callback_query(call.id, "⚠️ پرداخت با استارز غیرفعال است.", show_alert=True)
            return

        p_id = call.data.replace("order_stars_", "")
        v = PRICES_CONFIG[p_id]
        stars_needed = max(1, int(round(v['price_ton'] / STARS_TO_TON_RATE)))
        prices = [types.LabeledPrice(label=f"خرید {v['name']}", amount=stars_needed)]

        c_name = temp_orders.get(uid, {}).get("custom_name", "بدون نام")
        is_renew = temp_orders.get(uid, {}).get("is_renew", False)
        r_idx = temp_orders.get(uid, {}).get("renew_idx", None)

        tx_id = f"s_{random.randint(10000, 99999)}"
        with tx_db.lock:
            tx_db.data[tx_id] = {'uid': uid, 'vol': p_id, 'type': 'stars_direct', 'c_name': c_name, 'is_renew': is_renew, 'r_idx': r_idx}
            tx_db.save()

        bot.send_invoice(chat_id=call.message.chat.id, title=f"🚀 خرید {v['name']}", description=f"پرداخت {stars_needed} استارز برای خرید {v['name']}.", invoice_payload=f"stardir_{tx_id}", provider_token="", currency="XTR", prices=prices)

    elif call.data.startswith("order_card_"):
        p_id = call.data.replace("order_card_", "")
        v = PRICES_CONFIG[p_id]
        
        rial_price = db.data.get("rial_prices", {}).get(str(p_id), "قیمت تنظیم نشده (از ادمین بپرسید)")
        card_number = db.data.get("card_number", "شماره کارت هنوز توسط مدیریت ثبت نشده است")

        txt = (f"💳 <b>تکمیل فرایند خرید ریالی (کارت به کارت)</b>\n"
               f"━━━━━━━━━━━━━━━━━━━━\n"
               f"📦 <b>پلن انتخابی:</b> <code>{v['name']}</code>\n"
               f"💰 <b>مبلغ پرداخت:</b> <code>{rial_price} تومان</code>\n"
               f"━━━━━━━━━━━━━━━━━━━━\n"
               f"👇 <b>شماره کارت جهت واریز:</b>\n"
               f"<code>{card_number}</code>\n\n"
               f"⚠️ <b>موضوع مهم ؛\n"
               f"در توضیحات پرداخت موضوع خرید فیلتر شکن یا VPN و .... به هیچ عنوان نوشته نشود\n"
               f"و درصورت استفاده پول برگشت داده نمیشه</b>\n"
               f"━━━━━━━━━━━━━━━━━━━━\n"
               f"📸 پس از پرداخت، عکس رسید واریز خود را ارسال کنید:")
        
        msg = bot.send_message(call.message.chat.id, txt, reply_markup=cancel_reply_menu())
        bot.register_next_step_handler(msg, get_config_receipt, p_id)

    elif call.data.startswith("order_receipt_"):
        p_id = call.data.replace("order_receipt_", "")
        v = PRICES_CONFIG[p_id]
        txt = f"💎 <b>تکمیل فرایند پرداخت رمز ارز</b>\n━━━━━━━━━━━━━━━━━━━━\n📦 <b>پلن انتخابی:</b> <code>{v['name']}</code>\n💰 <b>مبلغ پرداخت:</b> <code>{v['price_ton']} TON</code>\n━━━━━━━━━━━━━━━━━━━━\n👇 <b>اطلاعات واریز ولت:</b>\n\n┌ 🏦 <b>آدرس کیف پول ربات:</b>\n└ <code>{MY_WALLET}</code>\n\n┌ ⚠️ <b>کد ممو الزامی (Memo):</b>\n└ <code>{uid}</code>\n━━━━━━━━━━━━━━━━━━━━\n📸 پس از پرداخت، عکس رسید خود را ارسال کنید:"
        msg = bot.send_message(call.message.chat.id, txt, reply_markup=cancel_reply_menu())
        bot.register_next_step_handler(msg, get_config_receipt, p_id)

    elif call.data.startswith("buy_wallet_"):
        p_id = call.data.replace("buy_wallet_", "")
        p_ton = PRICES_CONFIG[p_id]['price_ton']
        with db.lock:
            user_bal = float(db.data["users"].get(uid, {}).get("balance", 0.0))
            if user_bal < p_ton:
                bot.answer_callback_query(call.id, "❌ موجودی حساب شما کافی نیست!", show_alert=True)
                return
            db.data["users"][uid]["balance"] = round(user_bal - p_ton, 4)
            db.save()

        c_name = temp_orders.get(uid, {}).get("custom_name", "بدون نام")
        is_renew = temp_orders.get(uid, {}).get("is_renew", False)
        r_idx = temp_orders.get(uid, {}).get("renew_idx", None)

        tx_id = f"w_{random.randint(1000, 9999)}"
        tx_db.data[tx_id] = {'uid': str(uid), 'vol': p_id, 'type': 'wallet', 'c_name': c_name, 'is_renew': is_renew, 'r_idx': r_idx}
        tx_db.save()

        bot.send_message(call.message.chat.id, "✅ هزینه از موجودی کسر شد. در حال ارسال برای تایید ادمین...")
        u_name = safe_html(call.from_user.username) if call.from_user.username else "بدون آیدی"
        markup = types.InlineKeyboardMarkup().add(
            types.InlineKeyboardButton("✅ تایید و ارسال/ثبت", callback_data=f"verify:{tx_id}"),
            types.InlineKeyboardButton("❌ رد و برگشت وجه", callback_data=f"reject_wallet:{tx_id}")
        )
        type_text = "🔄 درخواست تمدید" if is_renew else "خرید جدید"
        for admin in ADMIN_S:
            try: bot.send_message(admin, f"📥 <b>{type_text} با موجودی</b>\n👤 کاربر: @{u_name}\n🆔: <code>{uid}</code>\n📝 نام کانفیگ: {c_name}\n📦 پلن: {p_id}", reply_markup=markup)
            except: pass

    elif call.data.startswith("reject_wallet:"):
        tx_id = call.data.split(":")[1]
        if tx_id in tx_db.data:
            target = str(tx_db.data[tx_id]['uid'])
            vol = tx_db.data[tx_id]['vol']
            p_ton = PRICES_CONFIG[vol]['price_ton']
            with db.lock:
                if target in db.data["users"]:
                    current_b = float(db.data["users"][target].get("balance", 0.0))
                    db.data["users"][target]["balance"] = round(current_b + p_ton, 4)
                    db.save()
                try: bot.send_message(int(target), f"❌ درخواست شما رد شد و {p_ton} TON به ولت شما عودت داده شد.")
                except: pass
            with tx_db.lock:
                del tx_db.data[tx_id]
                tx_db.save()
            bot.edit_message_text("✅ تراکنش لغو و وجه برگشت داده شد.", call.message.chat.id, call.message.message_id)

    elif call.data.startswith("toggle_p_") and is_admin:
        rest = call.data.replace("toggle_p_", "")
        parts = rest.rsplit("_", 1)
        p_id = parts[0]
        page = int(parts[1])

        with db.lock:
            if p_id in db.data["disabled_plans"]:
                db.data["disabled_plans"].remove(p_id)
                bot.answer_callback_query(call.id, f"✅ پلن فعال شد.")
            else:
                db.data["disabled_plans"].append(p_id)
                bot.answer_callback_query(call.id, f"❌ پلن غيرفعال شد.")
            db.save()
        bot.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=build_admin_plans_keyboard(page))

    elif call.data.startswith("verify:"):
        tx_id = call.data.split(":")[1]
        if tx_id in tx_db.data:
            target = str(tx_db.data[tx_id]['uid'])
            t_type = tx_db.data[tx_id].get('type')

            if t_type == 'deposit':
                amount = tx_db.data[tx_id]['amount']
                with db.lock:
                    old_b = float(db.data["users"].get(target, {}).get("balance", 0.0))
                    db.data["users"][target]["balance"] = round(old_b + amount, 4)
                    db.save()
                try: bot.send_message(int(target), f"✅ حساب شما به مبلغ {amount} TON شارژ شد.")
                except: pass
                with tx_db.lock:
                    del tx_db.data[tx_id]
                    tx_db.save()
                bot.edit_message_text("✅ افزایش موجودی تایید شد.", call.message.chat.id, call.message.message_id)

            else:
                give_ref_reward(target)
                is_renew = tx_db.data[tx_id].get('is_renew', False)

                if is_renew:
                    try: bot.send_message(int(target), "✅ درخواست تایید شد! سرویس شما با موفقیت تمدید شد.")
                    except: pass
                    idx = tx_db.data[tx_id].get('r_idx')
                    if idx is not None and idx < len(db.data["orders"].get(target, [])):
                        db.data["orders"][target][idx]["date"] = datetime.now().strftime("%Y-%m-%d %H:%M (تمدید شده)")
                        v_plan = PRICES_CONFIG.get(str(tx_db.data[tx_id]['vol']), {"name": f"پلن {tx_db.data[tx_id]['vol']}"})
                        db.data["orders"][target][idx]["name"] = v_plan['name']
                        db.save()
                    bot.edit_message_text("✅ درخواست تمدید کاربر تایید و در دیتابیس ثبت شد.", call.message.chat.id, call.message.message_id)
                    with tx_db.lock:
                        del tx_db.data[tx_id]
                        tx_db.save()
                else:
                    try: bot.send_message(int(target), "✅ رسید تایید شد! بزونی کانفیگ ارسال می‌شود.")
                    except: pass
                    msg = bot.send_message(call.message.chat.id, "لینک کانفیگ یا عکس QR را بفرستید:")
                    bot.register_next_step_handler(msg, send_final_step, target, tx_db.data[tx_id]['vol'], tx_db.data[tx_id].get('c_name', 'بدون نام'))
                    with tx_db.lock:
                        del tx_db.data[tx_id]
                        tx_db.save()

    elif call.data.startswith("reject:"):
        tx_id = call.data.split(":")[1]
        if tx_id in tx_db.data:
            msg = bot.send_message(call.message.chat.id, "❌ دلیل رد کردن رسید:")
            bot.register_next_step_handler(msg, send_reject_reason, tx_id)

# ==========================================
# ⚙️ توابع مدیریت ادمین (مراحل جدید)
# ==========================================
def admin_change_card_step(message):
    if check_cancel(message): return
    db.data["card_number"] = message.text.strip()
    db.save()
    bot.send_message(message.chat.id, f"✅ شماره کارت جدید با موفقیت ثبت شد:\n<code>{db.data['card_number']}</code>", reply_markup=admin_reply_menu())

def admin_change_rial_price_step1(message):
    if check_cancel(message): return
    p_id = message.text.strip().lower()
    msg = bot.send_message(message.chat.id, f"💵 مبلغ ریالی (به تومان) برای پلن <b>{p_id}</b> را وارد کنید:", reply_markup=cancel_reply_menu())
    bot.register_next_step_handler(msg, admin_change_rial_price_step2, p_id)

def admin_change_rial_price_step2(message, p_id):
    if check_cancel(message): return
    if "rial_prices" not in db.data: db.data["rial_prices"] = {}
    db.data["rial_prices"][p_id] = message.text.strip()
    db.save()
    bot.send_message(message.chat.id, f"✅ قیمت ریالی پلن <b>{p_id}</b> با موفقیت به <b>{db.data['rial_prices'][p_id]} تومان</b> ثبت شد.", reply_markup=admin_reply_menu())

def admin_manage_balance_step1(message):
    if check_cancel(message): return
    target_uid = message.text.strip()
    if target_uid not in db.data.get("users", {}):
        bot.send_message(message.chat.id, "❌ کاربر در دیتابیس یافت نشد.", reply_markup=admin_reply_menu())
        return
    
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    markup.add(types.KeyboardButton("➕ افزایش موجودی"), types.KeyboardButton("➖ کسر موجودی"), types.KeyboardButton("❌ لغو عملیات"))
    current_bal = float(db.data['users'][target_uid].get('balance', 0.0))
    msg = bot.send_message(message.chat.id, f"👤 کاربر پیدا شد.\n💰 موجودی فعلی: <code>{current_bal:.4f} TON</code>\n\nچه عملیاتی انجام می‌دهید؟", reply_markup=markup)
    bot.register_next_step_handler(msg, admin_manage_balance_step2, target_uid)

def admin_manage_balance_step2(message, target_uid):
    if check_cancel(message): return
    action = message.text
    if action not in ["➕ افزایش موجودی", "➖ کسر موجودی"]:
        bot.send_message(message.chat.id, "❌ عملیات نامعتبر است.", reply_markup=admin_reply_menu())
        return
        
    msg = bot.send_message(message.chat.id, "✍️ مقدار مورد نظر (به TON) را وارد کنید:", reply_markup=cancel_reply_menu())
    bot.register_next_step_handler(msg, admin_manage_balance_step3, target_uid, action)

def admin_manage_balance_step3(message, target_uid, action):
    if check_cancel(message): return
    try:
        amount = float(message.text.strip())
        if amount < 0: raise ValueError
    except:
        bot.send_message(message.chat.id, "❌ مقدار وارد شده نامعتبر است.", reply_markup=admin_reply_menu())
        return
    
    with db.lock:
        current_bal = float(db.data["users"][target_uid].get("balance", 0.0))
        if action == "➕ افزایش موجودی":
            db.data["users"][target_uid]["balance"] = round(current_bal + amount, 4)
        else:
            db.data["users"][target_uid]["balance"] = round(max(0.0, current_bal - amount), 4)
        db.save()
        
    new_bal = db.data["users"][target_uid]["balance"]
    bot.send_message(message.chat.id, f"✅ موجودی کاربر با موفقیت بروزرسانی شد.\n💰 موجودی جدید کاربر: <code>{new_bal:.4f} TON</code>", reply_markup=admin_reply_menu())

# ==========================================
# ⚖️ مراحل پرداخت و رسید
# ==========================================
def process_deposit_amount_step(message):
    if check_cancel(message): return
    try:
        amount = float(message.text.strip())
        if amount <= 0: raise ValueError
    except:
        msg = bot.send_message(message.chat.id, "❌ مقدار وارد شده نامعتبر است. یک عدد بزرگتر از صفر وارد کنید:")
        bot.register_next_step_handler(msg, process_deposit_amount_step)
        return

    uid = str(message.from_user.id)
    tx_id = f"d_{random.randint(1000, 9999)}"
    with tx_db.lock:
        tx_db.data[tx_id] = {'uid': uid, 'amount': amount, 'type': 'deposit'}
        tx_db.save()

    txt = f"💳 <b>درخواست شارژ حساب</b>\n━━━━━━━━━━━━━━\n💰 مقدار شارژ: <code>{amount} TON</code>\n\n🏦 ولت واریز:\n<code>{MY_WALLET}</code>\n\n⚠️ کد ممو (Memo):\n<code>{uid}</code>\n━━━━━━━━━━━━━━\n📸 عکس رسید را ارسال کنید:"
    msg = bot.send_message(message.chat.id, txt, reply_markup=cancel_reply_menu())
    bot.register_next_step_handler(msg, get_deposit_receipt, tx_id)

def get_deposit_receipt(message, tx_id):
    if check_cancel(message):
        with tx_db.lock:
            if tx_id in tx_db.data: del tx_db.data[tx_id]
            tx_db.save()
        return
    if not message.photo:
        msg = bot.send_message(message.chat.id, "❌ لطفاً فقط عکس رسید را ارسال کنید:")
        bot.register_next_step_handler(msg, get_deposit_receipt, tx_id)
        return

    file_id = message.photo[-1].file_id
    u_name = safe_html(message.from_user.username) if message.from_user.username else "بدون آیدی"
    markup = types.InlineKeyboardMarkup().add(
        types.InlineKeyboardButton("✅ تایید شارژ", callback_data=f"verify:{tx_id}"),
        types.InlineKeyboardButton("❌ رد رسید", callback_data=f"reject:{tx_id}")
    )
    for admin in ADMIN_S:
        try:
            bot.send_message(admin, f"💵 <b>رسید جدید افزایش موجودی</b>\n👤 کاربر: @{u_name}\n🆔: <code>{message.from_user.id}</code>\n💰 مقدار: {tx_db.data[tx_id]['amount']} TON")
            bot.send_photo(admin, file_id, reply_markup=markup)
        except Exception as e:
            logging.error(e)
    bot.send_message(message.chat.id, "⏳ رسید شما برای ادمین ارسال شد.", reply_markup=user_reply_menu(message.from_user.id))

def process_stars_deposit_step(message):
    if check_cancel(message): return
    try:
        stars_count = int(message.text.strip())
        if stars_count <= 0: raise ValueError
    except:
        msg = bot.send_message(message.chat.id, "❌ تعداد استارز نامعتبر است. یک عدد صحیح وارد کنید:")
        bot.register_next_step_handler(msg, process_stars_deposit_step)
        return

    prices = [types.LabeledPrice(label="افزایش موجودی با استارز", amount=stars_count)]
    bot.send_invoice(chat_id=message.chat.id, title="🌟 شارژ حساب", description=f"شارژ برای {stars_count} استارز.", invoice_payload=f"st_{stars_count}", provider_token="", currency="XTR", prices=prices)

def get_config_receipt(message, p_id):
    if check_cancel(message): return
    if not message.photo:
        msg = bot.send_message(message.chat.id, "❌ لطفاً فقط عکس رسید را بفرستید:")
        bot.register_next_step_handler(msg, get_config_receipt, p_id)
        return

    uid = str(message.from_user.id)
    tx_id = f"r_{random.randint(1000, 9999)}"

    c_name = temp_orders.get(uid, {}).get("custom_name", "بدون نام")
    is_renew = temp_orders.get(uid, {}).get("is_renew", False)
    r_idx = temp_orders.get(uid, {}).get("renew_idx", None)

    with tx_db.lock:
        tx_db.data[tx_id] = {'uid': uid, 'vol': p_id, 'type': 'receipt', 'c_name': c_name, 'is_renew': is_renew, 'r_idx': r_idx}
        tx_db.save()

    file_id = message.photo[-1].file_id
    u_name = safe_html(message.from_user.username) if message.from_user.username else "بدون آیدی"
    markup = types.InlineKeyboardMarkup().add(
        types.InlineKeyboardButton("✅ تایید و ارسال/ثبت", callback_data=f"verify:{tx_id}"),
        types.InlineKeyboardButton("❌ رد رسید", callback_data=f"reject:{tx_id}")
    )
    type_text = "🔄 درخواست تمدید" if is_renew else "خرید جدید"
    for admin in ADMIN_S:
        try:
            bot.send_message(admin, f"📥 <b>رسید {type_text} کانفیگ</b>\n👤 کاربر: @{u_name}\n🆔: <code>{uid}</code>\n📝 نام کانفیگ: {c_name}\n📦 پلن: {p_id}")
            bot.send_photo(admin, file_id, reply_markup=markup)
        except: pass
    bot.send_message(message.chat.id, "⏳ رسید خرید شما برای ادمین ارسال شد.", reply_markup=user_reply_menu(uid))

def send_final_step(message, target_uid, vol_gb, custom_name="بدون نام"):
    v = PRICES_CONFIG.get(str(vol_gb), {"name": f"پلن {vol_gb}"})
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

    with db.lock:
        if target_uid not in db.data["orders"]: db.data["orders"][target_uid] = []
        if message.photo:
            db.data["orders"][target_uid].append({"name": v['name'], "date": now_str, "link": "ارسال شده به صورت عکس", "custom_name": custom_name})
            file_id = message.photo[-1].file_id
            try:
                bot.send_message(int(target_uid), f"🚀 <b>سرویس شما آماده شد!</b>\n📝 نام: {custom_name}\n📦 پلن: {v['name']}\n📅 تاریخ: {now_str}")
                bot.send_photo(int(target_uid), file_id)
            except: pass
        else:
            config_link = message.text.strip()
            db.data["orders"][target_uid].append({"name": v['name'], "date": now_str, "link": config_link, "custom_name": custom_name})
            try:
                bot.send_message(int(target_uid), f"🚀 <b>سرویس آماده شد!</b>\n📝 نام: {custom_name}\n📦 پلن: {v['name']}\n📅 تاریخ: {now_str}\n\n🔗 لینک اتصال:\n<code>{safe_html(config_link)}</code>")
            except: pass
        db.save()
    bot.send_message(message.chat.id, "✅ کانفیگ برای کاربر ارسال شد.", reply_markup=admin_reply_menu())

def send_reject_reason(message, tx_id):
    if check_cancel(message): return
    with tx_db.lock:
        if tx_id in tx_db.data:
            target = tx_db.data[tx_id]['uid']
            reason = safe_html(message.text.strip())
            try: bot.send_message(int(target), f"❌ رسید شما رد شد.\n📝 دلیل: {reason}")
            except: pass
            del tx_db.data[tx_id]
            tx_db.save()
    bot.send_message(message.chat.id, "✅ رسید رد شد.", reply_markup=admin_reply_menu())

def give_ref_reward(uid):
    with db.lock:
        user_info = db.data["users"].get(str(uid))
        if user_info and user_info.get("referred_by"):
            inviter = str(user_info["referred_by"])
            if inviter in db.data["users"]:
                old_bal = float(db.data["users"][inviter].get("balance", 0.0))
                db.data["users"][inviter]["balance"] = round(old_bal + 0.07, 4)
                db.save()
                try: bot.send_message(int(inviter), "💰 تبریک! زیرمجموعه شما اولین خرید را انجام داد و <b>0.07 TON</b> دریافت کردید.")
                except: pass

# ==========================================
# ⚙️ توابع مدیریت ادمین (گزارش‌ها و غیره)
# ==========================================
def check_user_orders_step(message):
    if check_cancel(message): return
    target_uid = message.text.strip()
    user_orders = db.data.get("orders", {}).get(target_uid, [])
    if not user_orders:
        bot.send_message(message.chat.id, "❌ خریدی یافت نشد.", reply_markup=admin_reply_menu())
        return
    markup = types.InlineKeyboardMarkup(row_width=1)
    for i, order in enumerate(user_orders):
        cname = order.get('custom_name', order['name'])
        markup.add(types.InlineKeyboardButton(f"📦 {cname} | {order['date']}", callback_data=f"admin_view_order_{target_uid}_{i}"))
    bot.send_message(message.chat.id, f"📂 خریدهای <code>{target_uid}</code>:", reply_markup=markup)

def broadcast_step(message):
    if check_cancel(message): return
    text = safe_html(message.text)
    users = db.data.get("users", {})
    success = 0
    bot.send_message(message.chat.id, f"📢 ارسال به {len(users)} کاربر آغاز شد...")
    for u_id in users.keys():
        try:
            bot.send_message(int(u_id), text)
            success += 1
        except: pass
    bot.send_message(message.chat.id, f"✅ ارسال پایان یافت.\n📬 موفق: {success}", reply_markup=admin_reply_menu())

def process_admin_action(message, action):
    if check_cancel(message): return
    target = str(message.text).strip()
    with db.lock:
        if action == "ban" and target not in db.data["banned"]: db.data["banned"].append(target)
        elif action == "unban" and target in db.data["banned"]: db.data["banned"].remove(target)
        db.save()
    bot.send_message(message.chat.id, f"✅ انجام شد: {target}", reply_markup=admin_reply_menu())

def admin_msg_step1(message):
    if check_cancel(message): return
    target = str(message.text).strip()
    msg = bot.send_message(message.chat.id, f"پیام خود را برای <code>{target}</code> بنویسید:", reply_markup=cancel_reply_menu())
    bot.register_next_step_handler(msg, admin_msg_final, target)

def admin_msg_final(message, target):
    if check_cancel(message): return
    try:
        bot.send_message(int(target), f"📩 <b>پیام از مدیریت:</b>\n\n{safe_html(message.text)}")
        bot.send_message(message.chat.id, "✅ پیام ارسال شد.", reply_markup=admin_reply_menu())
    except:
        bot.send_message(message.chat.id, "❌ ربات توسط کاربر بلاک شده است.", reply_markup=admin_reply_menu())

# ==========================================
# 🌟 هندلرهای پرداخت استارز
# ==========================================
@bot.shipping_query_handler(func=lambda query: True)
def shipping_payment(shipping_query):
    bot.answer_shipping_query(shipping_query.id, ok=True)

@bot.pre_checkout_query_handler(func=lambda query: True)
def checkout_payment(pre_checkout_query):
    bot.answer_pre_checkout_query(pre_checkout_query.id, ok=True)

@bot.message_handler(content_types=['successful_payment'])
def successful_payment_handler(message):
    uid = str(message.from_user.id)
    payload = message.successful_payment.invoice_payload

    if payload.startswith("st_"):
        stars_count = int(payload.split("_")[1])
        ton_added = round(stars_count * STARS_TO_TON_RATE, 4)

        with db.lock:
            if uid not in db.data["users"]:
                db.data["users"][uid] = {"name": message.from_user.first_name, "username": message.from_user.username, "balance": 0.0, "referred_by": None}
            old_bal = float(db.data["users"][uid].get("balance", 0.0))
            db.data["users"][uid]["balance"] = round(old_bal + ton_added, 4)
            db.save()

        bot.send_message(message.chat.id, f"✅ پرداخت موفق!\n🌟 حساب شما به مقدار <code>{ton_added:.4f} TON</code> شارژ شد.", reply_markup=user_reply_menu(uid))

        for admin in ADMIN_S:
            try: bot.send_message(admin, f"🌟 <b>شارژ با استارز</b>\n👤 کاربر: {safe_html(message.from_user.first_name)}\n🆔: <code>{uid}</code>\n⭐ مقدار: {stars_count} Stars")
            except: pass

    elif payload.startswith("stardir_"):
        tx_id = payload.replace("stardir_", "")

        tx_data = tx_db.data.get(tx_id, {})
        p_id = tx_data.get('vol', '1')
        c_name = tx_data.get('c_name', 'بدون نام')
        is_renew = tx_data.get('is_renew', False)
        v = PRICES_CONFIG.get(p_id, {'name': 'نامشخص'})

        bot.send_message(message.chat.id, "✅ پرداخت استارز تایید شد. در حال ارسال برای ادمین...")
        u_name = safe_html(message.from_user.username) if message.from_user.username else "بدون آیدی"
        markup = types.InlineKeyboardMarkup().add(
            types.InlineKeyboardButton("✅ تایید و ارسال/ثبت", callback_data=f"verify:{tx_id}")
        )
        type_text = "🔄 درخواست تمدید" if is_renew else "خرید جدید"
        for admin in ADMIN_S:
            try: bot.send_message(admin, f"⭐️ <b>{type_text} با استارز</b>\n👤 کاربر: @{u_name}\n🆔: <code>{uid}</code>\n📝 نام کانفیگ: {c_name}\n📦 پلن: {v['name']}", reply_markup=markup)
            except: pass

# ==========================================
# 🚀 اجرای ربات
# ==========================================
if __name__ == "__main__":
    logging.info("ربات با موفقیت روشن شد و آماده به کار است...")
    try:
        bot.infinity_polling(timeout=10, long_polling_timeout=5)
    except Exception as e:
        logging.error(f"خطای بحرانی در اجرای ربات: {e}")
