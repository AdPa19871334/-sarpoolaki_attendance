import os
import sqlite3
import calendar
import math
from datetime import datetime, date
from zoneinfo import ZoneInfo

from telegram import Update, ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove
from telegram.ext import Application, CommandHandler, MessageHandler, ContextTypes, filters

TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
TZ = ZoneInfo(os.getenv("TIMEZONE", "Asia/Tehran"))
DB = os.getenv("DB_PATH", "attendance.sqlite3")
STANDARD_DAILY_HOURS = 8.0
DEFAULT_OVERTIME_RATE = 100_000  # toman per hour
COMPANY_NAME = "سرپولکی"
CENTER_LAT = os.getenv("WORK_LAT")
CENTER_LON = os.getenv("WORK_LON")
GEOFENCE_RADIUS_M = float(os.getenv("GEOFENCE_RADIUS_M", "100"))

def distance_m(lat1, lon1, lat2, lon2):
    """Great-circle distance in meters."""
    r = 6371000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return 2*r*math.asin(math.sqrt(a))

def now():
    return datetime.now(TZ)

def conn():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c

def init_db():
    with conn() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS employees(
            user_id INTEGER PRIMARY KEY, name TEXT NOT NULL,
            monthly_salary INTEGER NOT NULL DEFAULT 0,
            overtime_rate INTEGER NOT NULL DEFAULT 100000,
            approved INTEGER NOT NULL DEFAULT 0)""")
        c.execute("""CREATE TABLE IF NOT EXISTS attendance(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL, day TEXT NOT NULL,
            event TEXT NOT NULL, timestamp TEXT NOT NULL,
            latitude REAL NOT NULL, longitude REAL NOT NULL)""")

def is_admin(uid):
    return uid == ADMIN_ID and ADMIN_ID != 0

def employee(uid):
    with conn() as c:
        return c.execute("SELECT * FROM employees WHERE user_id=?", (uid,)).fetchone()

def approved(uid):
    e = employee(uid)
    return bool(e and e["approved"])

def main_keyboard():
    return ReplyKeyboardMarkup([
        [KeyboardButton("🟢 ثبت ورود", request_location=True)],
        [KeyboardButton("🔴 ثبت خروج", request_location=True)],
        ["📊 کارکرد این ماه"]
    ], resize_keyboard=True)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    if is_admin(u.id):
        await update.message.reply_text(
            "پنل مدیریت فعال است.\n"
            "/pending — درخواست‌های عضویت\n"
            "/approve USER_ID نام حقوق_ماهانه [نرخ_اضافه‌کاری]\n"
            "/set_salary USER_ID مبلغ\n/set_ot USER_ID مبلغ_ساعتی\n"
            "/report YYYY-MM\n/export YYYY-MM xlsx یا pdf"
        )
        return
    e = employee(u.id)
    if not e:
        name = (u.full_name or u.first_name or "کارمند").replace("|", " ")
        with conn() as c:
            c.execute("INSERT INTO employees(user_id,name,approved) VALUES(?,?,0)", (u.id, name))
        await update.message.reply_text("درخواست عضویتت ثبت شد. بعد از تأیید مدیر می‌تونی ورود و خروج بزنی.")
    elif not e["approved"]:
        await update.message.reply_text("درخواست عضویتت هنوز در انتظار تأیید مدیر است.")
    else:
        await update.message.reply_text("خوش آمدی. برای ثبت ورود یا خروج، دکمه مربوطه را بزن و موقعیت مکانی را ارسال کن.", reply_markup=main_keyboard())

async def pending(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    with conn() as c:
        rows = c.execute("SELECT user_id,name FROM employees WHERE approved=0 ORDER BY name").fetchall()
    msg = "\n".join(f'{r["name"]} — شناسه: {r["user_id"]}' for r in rows) or "درخواستی وجود ندارد."
    await update.message.reply_text(msg)

async def approve(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    try:
        uid = int(context.args[0]); salary = int(context.args[-2])
        rate = int(context.args[-1]) if len(context.args) >= 4 else DEFAULT_OVERTIME_RATE
        name = " ".join(context.args[1:-2])
        if not name: raise ValueError()
        with conn() as c:
            c.execute("""INSERT INTO employees(user_id,name,monthly_salary,overtime_rate,approved)
                VALUES(?,?,?,?,1) ON CONFLICT(user_id) DO UPDATE SET
                name=excluded.name, monthly_salary=excluded.monthly_salary,
                overtime_rate=excluded.overtime_rate, approved=1""", (uid,name,salary,rate))
        await update.message.reply_text(f"کارمند {name} تأیید شد. حقوق ماهانه: {salary:,} تومان؛ اضافه‌کاری: {rate:,} تومان/ساعت.")
    except Exception:
        await update.message.reply_text("فرمت: /approve USER_ID نام_کارمند حقوق_ماهانه [نرخ_اضافه‌کاری]\nمثال: /approve 123456789 علی رضایی 25000000 100000")

async def set_salary(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    try:
        uid, amount = int(context.args[0]), int(context.args[1])
        with conn() as c: c.execute("UPDATE employees SET monthly_salary=? WHERE user_id=?", (amount,uid))
        await update.message.reply_text("حقوق ماهانه به‌روزرسانی شد.")
    except Exception: await update.message.reply_text("فرمت: /set_salary USER_ID مبلغ")

async def set_ot(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    try:
        uid, amount = int(context.args[0]), int(context.args[1])
        with conn() as c: c.execute("UPDATE employees SET overtime_rate=? WHERE user_id=?", (amount,uid))
        await update.message.reply_text("نرخ اضافه‌کاری ساعتی به‌روزرسانی شد.")
    except Exception: await update.message.reply_text("فرمت: /set_ot USER_ID مبلغ_ساعتی")

async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    txt = update.message.text or ""
    uid = update.effective_user.id
    if txt in ("🟢 ثبت ورود", "🔴 ثبت خروج"):
        if not approved(uid):
            await update.message.reply_text("حساب شما هنوز توسط مدیر تأیید نشده است.")
            return
        context.user_data["event"] = "in" if "ورود" in txt else "out"
        await update.message.reply_text("لطفاً موقعیت مکانی فعلی‌ات را با دکمه زیر ارسال کن.", reply_markup=ReplyKeyboardMarkup(
            [[KeyboardButton("📍 ارسال موقعیت فعلی", request_location=True)]], resize_keyboard=True, one_time_keyboard=True))
    elif txt == "📊 کارکرد این ماه":
        await employee_summary(update, context)
    else:
        await update.message.reply_text("از دکمه‌های منو استفاده کن.", reply_markup=main_keyboard())

async def handle_location(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not approved(uid):
        await update.message.reply_text("حساب شما تأیید نشده است.", reply_markup=ReplyKeyboardRemove()); return
    event = context.user_data.pop("event", None)
    if not event:
        await update.message.reply_text("اول دکمه ثبت ورود یا ثبت خروج را بزن.", reply_markup=main_keyboard()); return
    loc = update.message.location
    if CENTER_LAT is None or CENTER_LON is None:
        await update.message.reply_text(
            "محدوده محل کار هنوز توسط مدیر تنظیم نشده است. فعلاً ثبت ورود و خروج غیرفعال است.",
            reply_markup=main_keyboard())
        return
    try:
        work_lat, work_lon = float(CENTER_LAT), float(CENTER_LON)
    except ValueError:
        await update.message.reply_text("مختصات محل کار در تنظیمات ربات معتبر نیست؛ با مدیر تماس بگیرید.", reply_markup=main_keyboard())
        return
    distance = distance_m(work_lat, work_lon, loc.latitude, loc.longitude)
    if distance > GEOFENCE_RADIUS_M:
        await update.message.reply_text(
            f"⛔ ثبت انجام نشد؛ خارج از محدوده مجاز محل کار هستی. فاصله تا محل کار حدود {round(distance)} متر است؛ شعاع مجاز {round(GEOFENCE_RADIUS_M)} متر است.",
            reply_markup=main_keyboard())
        return
    stamp = now()
    day = stamp.strftime("%Y-%m-%d")
    with conn() as c:
        last = c.execute("SELECT event FROM attendance WHERE user_id=? AND day=? ORDER BY id DESC LIMIT 1", (uid,day)).fetchone()
        if event == "in" and last and last["event"] == "in":
            await update.message.reply_text("برای امروز ورود ثبت شده و هنوز خروج ثبت نکرده‌ای.", reply_markup=main_keyboard()); return
        if event == "out" and (not last or last["event"] != "in"):
            await update.message.reply_text("برای امروز ورودِ باز ثبت‌شده‌ای وجود ندارد.", reply_markup=main_keyboard()); return
        c.execute("INSERT INTO attendance(user_id,day,event,timestamp,latitude,longitude) VALUES(?,?,?,?,?,?)",
                  (uid,day,event,stamp.isoformat(),loc.latitude,loc.longitude))
    label = "ورود" if event == "in" else "خروج"
    await update.message.reply_text(f"✅ {label} ثبت شد: {stamp.strftime('%Y/%m/%d %H:%M:%S')}\nموقعیت مکانی هم ذخیره شد.", reply_markup=main_keyboard())

def month_rows(uid, ym):
    with conn() as c:
        return c.execute("""SELECT day,event,timestamp,latitude,longitude FROM attendance
            WHERE user_id=? AND substr(day,1,7)=? ORDER BY day,id""", (uid,ym)).fetchall()

def calc(uid, ym):
    e = employee(uid)
    rows = month_rows(uid,ym)
    days = {}
    for r in rows:
        days.setdefault(r["day"], []).append(r)
    total = overtime = 0.0
    details = []
    for day, events in sorted(days.items()):
        start = end = None
        for ev in events:
            if ev["event"] == "in": start = datetime.fromisoformat(ev["timestamp"])
            elif ev["event"] == "out": end = datetime.fromisoformat(ev["timestamp"])
        hours = max(0, (end-start).total_seconds()/3600) if start and end else 0
        ot = max(0, hours-STANDARD_DAILY_HOURS)
        total += hours; overtime += ot
        details.append((day, start.strftime("%H:%M") if start else "—", end.strftime("%H:%M") if end else "—", round(hours,2), round(ot,2)))
    ot_pay = round(overtime * e["overtime_rate"])
    return e, details, round(total,2), round(overtime,2), ot_pay, e["monthly_salary"] + ot_pay

async def employee_summary(update, context):
    uid = update.effective_user.id
    if not approved(uid):
        await update.message.reply_text("حساب شما تأیید نشده است."); return
    ym = now().strftime("%Y-%m")
    e, details, total, ot, ot_pay, final = calc(uid,ym)
    await update.message.reply_text(
        f"گزارش {ym}\nکارکرد: {total} ساعت\nاضافه‌کاری: {ot} ساعت\n"
        f"مبلغ اضافه‌کاری: {ot_pay:,} تومان\nحقوق ثابت: {e['monthly_salary']:,} تومان\n"
        f"جمع حقوق محاسباتی: {final:,} تومان", reply_markup=main_keyboard())

async def report(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    ym = context.args[0] if context.args else now().strftime("%Y-%m")
    with conn() as c: emps = c.execute("SELECT * FROM employees WHERE approved=1 ORDER BY name").fetchall()
    lines = [f"گزارش حقوق و کارکرد {ym}"]
    for emp in emps:
        e, d, total, ot, ot_pay, final = calc(emp["user_id"],ym)
        lines.append(f"{e['name']}: کارکرد {total} ساعت | اضافه‌کاری {ot} ساعت | حقوق نهایی {final:,} تومان")
    await update.message.reply_text("\n".join(lines)[:4000])

async def export_report(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id): return
    try:
        ym, fmt = context.args[0], context.args[1].lower()
        if fmt not in ("xlsx","pdf"): raise ValueError()
    except Exception:
        await update.message.reply_text("فرمت: /export YYYY-MM xlsx یا /export YYYY-MM pdf"); return
    with conn() as c: emps = c.execute("SELECT * FROM employees WHERE approved=1 ORDER BY name").fetchall()
    data = []
    for emp in emps:
        e, details, total, ot, ot_pay, final = calc(emp["user_id"],ym)
        data.append((e,details,total,ot,ot_pay,final))
    filename = f"attendance_{ym}.{fmt}"
    if fmt == "xlsx":
        from openpyxl import Workbook
        from openpyxl.styles import Font, Alignment
        wb = Workbook(); ws = wb.active; ws.title = "گزارش حقوق"
        ws.append(["نام", "شناسه تلگرام", "حقوق ثابت (تومان)", "کارکرد (ساعت)", "اضافه‌کاری (ساعت)", "نرخ اضافه‌کاری", "مبلغ اضافه‌کاری", "حقوق نهایی"])
        for e,d,total,ot,ot_pay,final in data:
            ws.append([e["name"],e["user_id"],e["monthly_salary"],total,ot,e["overtime_rate"],ot_pay,final])
        ws.freeze_panes = "A3"; ws.auto_filter.ref = f"A2:H{ws.max_row}"
        for cell in ws[2]:
            cell.font = Font(bold=True); cell.alignment = Alignment(horizontal="center")
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = min(28,max(14,max(len(str(x.value or "")) for x in col)+2))
        wb.save(filename)
    else:
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
        from reportlab.lib import colors
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        # English-compatible PDF by default; install a Persian font and set PDF_FONT to improve Persian rendering.
        font_path = os.getenv("PDF_FONT", "")
        font_name = "Helvetica"
        if font_path and os.path.exists(font_path):
            pdfmetrics.registerFont(TTFont("Persian", font_path)); font_name = "Persian"
        doc = SimpleDocTemplate(filename, pagesize=landscape(A4))
        styles = getSampleStyleSheet()
        styles["Title"].fontName = font_name
        story = [Paragraph(f"{COMPANY_NAME} — Attendance and Payroll Report — {ym}", styles["Title"]), Spacer(1,12)]
        table_data = [["Employee","Telegram ID","Base salary","Hours","Overtime","OT rate","OT pay","Total pay"]]
        for e,d,total,ot,ot_pay,final in data:
            table_data.append([e["name"],str(e["user_id"]),f'{e["monthly_salary"]:,}',str(total),str(ot),f'{e["overtime_rate"]:,}',f'{ot_pay:,}',f'{final:,}'])
        t = Table(table_data, repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.lightgrey),("GRID",(0,0),(-1,-1),.4,colors.grey),
                               ("FONTNAME",(0,0),(-1,-1),font_name),("FONTSIZE",(0,0),(-1,-1),8),("PADDING",(0,0),(-1,-1),6)]))
        story.append(t); doc.build(story)
    with open(filename,"rb") as f:
        await update.message.reply_document(f, filename=filename, caption=f"گزارش {ym}")
    os.remove(filename)

def main():
    if not TOKEN or not ADMIN_ID:
        raise RuntimeError("BOT_TOKEN و ADMIN_ID را در فایل .env یا متغیرهای محیطی تنظیم کنید.")
    init_db()
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("pending", pending))
    app.add_handler(CommandHandler("approve", approve))
    app.add_handler(CommandHandler("set_salary", set_salary))
    app.add_handler(CommandHandler("set_ot", set_ot))
    app.add_handler(CommandHandler("report", report))
    app.add_handler(CommandHandler("export", export_report))
    app.add_handler(MessageHandler(filters.LOCATION, handle_location))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    print("Bot is running...")
    app.run_polling()

if __name__ == "__main__":
    main()
