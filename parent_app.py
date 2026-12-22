import base64
import hashlib
import hmac
import html
import io
import json
import os
import random
import re
import secrets
import threading
import time
from datetime import date, datetime, timedelta
from urllib.parse import quote
from zoneinfo import ZoneInfo

import altair as alt
import extra_streamlit_components as stx
import gspread
import pandas as pd
import streamlit as st
from google.oauth2.service_account import Credentials

INSTITUTE = "AIM IIT MEDICAL"
APP_VERSION = "2026-12-22 · v11 (settings-pin)"
SHEET_NAME = "Student_CRM_DB"
# This app now WRITES exam attempts, exam results, and updated parent PINs.
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.readonly",
]
COLUMNS = {
    "Students": [
        "Student_ID", "Name", "Batch", "Student_Phone", "Parent_Phone", "Created_At",
        "Total_Fee", "Parent_PIN", "Session", "Status", "Branch",
    ],
    "Marks": ["Date", "Student_ID", "Student_Name", "Test_Name", "Subject", "Marks_Obtained", "Total_Marks"],
    "Attendance": ["Date", "Student_ID", "Student_Name", "Status"],
    "Fees": ["Date", "Student_ID", "Student_Name", "Amount_Paid", "Note", "Receipt_No", "Collected_By"],
    "Notices": ["Notice_ID", "Date", "Title", "Message", "Batch", "Type", "Valid_Till"],
    "Exams": [
        "Exam_ID", "Title", "Subject", "Batch", "Start_At", "End_At", "Duration_Min", "Status",
        "Marks_Per_Q", "Negative", "Show_Answers", "Max_Violations", "Require_Selfie", "Created_At",
    ],
    "Questions": ["Question_ID", "Exam_ID", "Question", "A", "B", "C", "D", "Correct", "Marks"],
    "Attempts": [
        "Attempt_ID", "Exam_ID", "Student_ID", "Student_Name", "Started_At", "Submitted_At", "Status",
        "Score", "Total", "Violations", "Violation_Log", "Answers", "Selfie_Start",
    ],
    "AnswerSheets": [
        "Sheet_ID", "Date", "Student_ID", "Student_Name", "Test_Name", "Subject",
        "Marks_Obtained", "Total_Marks", "Feedback", "Question_JSON", "Photo_URLs",
    ],
}
MAX_TRIES = 5
LOCK_SECONDS = 15 * 60
HELP_WHATSAPP = "918446209780"
PIN_PREFIX = "pbkdf2$"
TZ = ZoneInfo("Asia/Kolkata")
_HERE = os.path.dirname(os.path.abspath(__file__))
LOGO = next(
    (os.path.join(_HERE, f) for f in ("logo.png", "logo.jpg", "logo.jpeg") if os.path.exists(os.path.join(_HERE, f))),
    None,
)


def _page_icon():
    if LOGO:
        try:
            from PIL import Image

            return Image.open(LOGO)
        except Exception:
            pass
    return "🎓"


st.set_page_config(page_title=f"{INSTITUTE} - Parent Portal", page_icon=_page_icon(), layout="centered")
st.markdown(
    """
<style>
.block-container {padding: 4.2rem 0.8rem 3rem 0.8rem; max-width: 720px;}
.stButton > button, .stFormSubmitButton > button, .stDownloadButton > button {width: 100%; border-radius: 0.6rem; font-weight: 600;}
.badge {display:inline-block; padding:0.15rem 0.6rem; border-radius:999px; font-size:0.8rem;
        font-weight:700; color:#fff;}
div[data-testid="stHorizontalBlock"] {flex-wrap: nowrap !important; gap: 0.5rem;}
div[data-testid="stHorizontalBlock"] > div, div[data-testid="stColumn"] {min-width: 0 !important;}
.b-green {background:#16a34a;} .b-red {background:#dc2626;} .b-grey {background:#6b7280;} .b-blue {background:#2563eb;}
.b-amber {background:#d97706;}
.pbtn {display:block; text-align:center; padding:0.6rem 0.4rem; border-radius:0.6rem; font-weight:600;
       text-decoration:none !important; color:#fff !important; margin:0.3rem 0;}
.p-wa {background:#16a34a;} .p-upi {background:#7c3aed;}
.sub {color:#6b7280; font-size:0.85rem;}
</style>
""",
    unsafe_allow_html=True,
)


def header(subtitle):
    """Logo (if logo.png is in the repo) + institute name + page subtitle."""
    img = "<span style='font-size:2.2rem;'>🎓</span>"
    if LOGO:
        mime = "image/png" if LOGO.lower().endswith(".png") else "image/jpeg"
        with open(LOGO, "rb") as f:
            b64 = base64.b64encode(f.read()).decode()
        img = (
            f'<img src="data:{mime};base64,{b64}" '
            'style="height:64px; width:auto; object-fit:contain; border-radius:8px;">'
        )
    st.markdown(
        '<div style="display:flex; align-items:center; gap:0.8rem; margin-bottom:0.6rem;">'
        f'{img}<div><div style="font-size:1.6rem; font-weight:800; line-height:1.15;">{INSTITUTE}</div>'
        f'<div style="opacity:0.8;">{subtitle}</div></div></div>',
        unsafe_allow_html=True,
    )


def footer():
    st.markdown(
        f"""
<div style="margin-top:2rem; padding-top:0.8rem; border-top:1px solid rgba(128,128,128,0.4);
            font-size:0.85rem; line-height:1.6; text-align:center; opacity:0.9;">
<b>{INSTITUTE}</b><br>
📍 <b>Branch 1:</b> 2nd Floor, Shakambari Stationery, Nandanvan Cement Road, Nagpur<br>
📞 <a href="tel:+918446209780">8446209780</a><br>
📍 <b>Branch 2:</b> Pl. No. 95, Vaishali Nagar Main Road, Opp. OLIVE Hospital, Nagpur<br>
📞 <a href="tel:+917721002907">7721002907</a>
</div>
""",
        unsafe_allow_html=True,
    )


def _secret(name, default=""):
    try:
        return str(st.secrets.get(name, default))
    except Exception:
        return default


def pbtn(label, href, cls):
    return f'<a class="pbtn {cls}" href="{html.escape(href, quote=True)}" target="_blank" rel="noopener">{label}</a>'


def help_number():
    return re.sub(r"\D", "", _secret("help_whatsapp", HELP_WHATSAPP)) or HELP_WHATSAPP


def ask_teacher(kid=None):
    if kid is not None:
        msg = f"Hello, I am the parent of {kid['Name']} ({kid['Batch']}). I have a query: "
    else:
        msg = "Hello, I need help with the Parent Portal login. "
    url = f"https://wa.me/{help_number()}?text={quote(msg, safe='')}"
    st.markdown(pbtn("💬 Ask Teacher on WhatsApp", url, "p-wa"), unsafe_allow_html=True)


# ---------------------------------------------------------------- data
def _credentials():
    try:
        if "gcp_service_account" in st.secrets:
            return Credentials.from_service_account_info(
                dict(st.secrets["gcp_service_account"]), scopes=SCOPES
            )
    except Exception:
        pass
    return Credentials.from_service_account_file("credentials.json", scopes=SCOPES)


@st.cache_resource(show_spinner=False)
def get_spreadsheet():
    return gspread.authorize(_credentials()).open(SHEET_NAME)


@st.cache_data(ttl=60, show_spinner=False)
def load_sheet(title: str) -> pd.DataFrame:
    cols = COLUMNS[title]
    try:
        values = get_spreadsheet().worksheet(title).get_all_values()
    except gspread.WorksheetNotFound:
        return pd.DataFrame(columns=cols)
    if len(values) <= 1:
        return pd.DataFrame(columns=cols)
    head = values[0]
    rows = [r + [""] * (len(head) - len(r)) for r in values[1:]]
    df = pd.DataFrame([r[: len(head)] for r in rows], columns=head)
    for c in cols:
        if c not in df.columns:
            df[c] = ""
    return df[cols]


def get_ws(title):
    return get_spreadsheet().worksheet(title)


def find_rows(title, col_idx, value):
    """1-based sheet rows whose column `col_idx` equals `value`, searched live in the sheet."""
    vals = get_ws(title).col_values(col_idx)
    return [i + 1 for i, v in enumerate(vals) if i > 0 and v.strip() == str(value).strip()]


def update_cells(title, row, updates):
    from gspread.utils import rowcol_to_a1

    cols = COLUMNS[title]
    get_ws(title).batch_update(
        [{"range": rowcol_to_a1(row, cols.index(k) + 1), "values": [[v]]} for k, v in updates.items()]
    )


def num(x):
    try:
        return float(str(x).replace(",", "").strip() or 0)
    except ValueError:
        return 0.0


def numcol(series):
    """Numbers from a text column. Always float, even when the column is empty."""
    return pd.Series([num(x) for x in series], index=series.index, dtype="float64")


def money(x):
    return f"₹{x:,.0f}" if float(x).is_integer() else f"₹{x:,.2f}"


def norm_phone(series):
    """Keep only digits and the last 10 (so '+91 98765 43210' matches '9876543210')."""
    return series.str.replace(r"\D", "", regex=True).str[-10:]


def hash_pin(pin):
    salt = secrets.token_hex(8)
    dk = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), 120_000).hex()
    return f"{PIN_PREFIX}{salt}${dk}"


try:
    students = load_sheet("Students")
except Exception as e:
    st.error(f"Could not connect right now. Please try again later.\n\n{e}")
    st.stop()
students = students.assign(PP=norm_phone(students["Parent_Phone"]))


# ---------------------------------------------------------------- login (global lock + 8-hour cookie)
cookie_manager = stx.CookieManager(key="aim_parent_cookies")


def _session_key():
    return _secret("admin_password", "aim-parent-portal-salt")


def _make_parent_token(kid_ids):
    payload = ",".join(sorted(kid_ids))
    sig = hmac.new(_session_key().encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}|{sig}"


def _read_parent_token(token):
    if not token or "|" not in str(token):
        return None
    payload, sig = str(token).rsplit("|", 1)
    want = hmac.new(_session_key().encode(), payload.encode(), hashlib.sha256).hexdigest()
    if hmac.compare_digest(sig, want):
        return [x for x in payload.split(",") if x]
    return None


@st.cache_resource
def _guard():
    return {"lock": threading.Lock(), "fails": {}}


def lock_left(key):
    g = _guard()
    with g["lock"]:
        rec = g["fails"].get(key)
        if rec and rec["until"] > time.time():
            return int(rec["until"] - time.time())
    return 0


def note_fail(key):
    """Record a wrong attempt for this mobile number. Returns attempts left (0 = locked now)."""
    g = _guard()
    with g["lock"]:
        t = time.time()
        rec = g["fails"].get(key, {"n": 0, "until": 0.0, "last": t})
        if t - rec["last"] > LOCK_SECONDS:
            rec["n"] = 0  # old mistakes expire
        rec["n"] += 1
        rec["last"] = t
        left = MAX_TRIES - rec["n"]
        if left <= 0:
            rec["until"] = t + LOCK_SECONDS
            rec["n"] = 0
            left = 0
        g["fails"][key] = rec
        return left


def clear_fails(key):
    g = _guard()
    with g["lock"]:
        g["fails"].pop(key, None)


def verify_pin(pin, stored):
    """PINs are stored as salted hashes (old plain-text PINs still work until secured)."""
    stored = stored.strip()
    if not stored or not pin:
        return False
    if stored.startswith(PIN_PREFIX):
        try:
            _, salt, want = stored.split("$", 2)
        except ValueError:
            return False
        got = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), 120_000).hex()
        return hmac.compare_digest(got, want)
    return hmac.compare_digest(stored, pin)


def login_screen():
    header("Parent Portal")
    st.caption("Track your child's attendance, fees and study progress.")
    with st.form("login"):
        phone = st.text_input("Parent mobile number (10 digits)", max_chars=14, placeholder="9876543210")
        pin = st.text_input("PIN", type="password", max_chars=6, placeholder="6-digit PIN")
        go = st.form_submit_button("Login")
    if go:
        digits = re.sub(r"\D", "", phone)[-10:]
        pin = pin.strip()
        wait = lock_left(digits)
        if wait > 0:
            st.error(f"Too many wrong attempts. Please try again after {wait // 60 + 1} minute(s), or ask the teacher.")
            return
        cand = students[(students["PP"] == digits) & (students["Status"].str.strip().str.lower() != "left")]
        checked, good = {}, []
        for r in cand.itertuples():
            if r.Parent_PIN not in checked:
                checked[r.Parent_PIN] = verify_pin(pin, r.Parent_PIN)
            if checked[r.Parent_PIN]:
                good.append(r.Student_ID)
        if len(digits) != 10 or not pin or not good:
            left = note_fail(digits or "none")
            time.sleep(1.5)  # slows down guessing
            if left == 0:
                st.error("Too many wrong attempts. This number is locked for 15 minutes.")
            else:
                st.error(f"Wrong mobile number or PIN. Attempts left: {left}")
        else:
            clear_fails(digits)
            st.session_state["kids"] = good  # only THIS parent's children
            cookie_manager.set(
                "aim_parent_session",
                _make_parent_token(good),
                expires_at=datetime.now() + timedelta(hours=8),
            )
            st.rerun()
    ask_teacher()


if "kids" not in st.session_state:
    saved_kids = _read_parent_token(cookie_manager.get("aim_parent_session"))
    if saved_kids:
        st.session_state["kids"] = saved_kids

if "kids" not in st.session_state:
    login_screen()
    footer()
    st.stop()

# only the logged-in parent's children are ever loaded below
kids = students[
    students["Student_ID"].isin(st.session_state["kids"]) & (students["Status"].str.strip().str.lower() != "left")
]
if kids.empty:
    cookie_manager.delete("aim_parent_session")
    st.session_state.clear()
    st.rerun()

marks_all = load_sheet("Marks")
att_all = load_sheet("Attendance")
fees_all = load_sheet("Fees")
notices_all = load_sheet("Notices")


# ---------------------------------------------------------------- views
def trend_text(p):
    if len(p) < 2:
        return "➡️ Not enough tests yet"
    prev = p[max(0, len(p) - 4) : -1]
    d = p[-1] - sum(prev) / len(prev)
    if d >= 5:
        return f"📈 Improving (+{d:.0f}%)"
    if d <= -5:
        return f"📉 Going down ({d:.0f}%)"
    return "➡️ Steady"


def attendance_view(sid):
    a = att_all[att_all["Student_ID"] == sid].copy()
    a["Status"] = a["Status"].str.strip().str.title()  # 'present ' / 'PRESENT' also count
    a["D"] = pd.to_datetime(a["Date"], errors="coerce")
    a = a.dropna(subset=["D"]).sort_values("D", ascending=False)
    if a.empty:
        st.info("No attendance recorded yet.")
        return

    today = datetime.now(TZ).strftime("%Y-%m-%d")
    t = a[a["D"].dt.strftime("%Y-%m-%d") == today]
    if not t.empty:
        s = t.iloc[0]["Status"]
        cls = "b-green" if s == "Present" else "b-red"
        st.markdown(f"Today: <span class='badge {cls}'>{s}</span>", unsafe_allow_html=True)

    months = {}
    for ym in a["D"].dt.strftime("%Y-%m").unique():
        months[pd.Timestamp(ym + "-01").strftime("%B %Y")] = ym
    choice = st.selectbox("Show", ["Last 30 days"] + list(months) + ["All time"], key=f"att_period_{sid}")
    if choice == "Last 30 days":
        view = a[a["D"] >= pd.Timestamp(datetime.now(TZ).date()) - pd.Timedelta(days=30)]
    elif choice == "All time":
        view = a
    else:
        view = a[a["D"].dt.strftime("%Y-%m") == months[choice]]
    if view.empty:
        st.info("No attendance in this period.")
        return

    total = len(view)
    present = int((view["Status"] == "Present").sum())
    absent = int((view["Status"] == "Absent").sum())
    pct = present / total * 100
    c1, c2, c3 = st.columns(3)
    c1.metric("Attendance", f"{pct:.0f}%")
    c2.metric("Present", present)
    c3.metric("Absent", absent)
    st.progress(min(pct / 100, 1.0))

    st.markdown(f"**Days ({choice})**")
    show = view.copy()
    show["Date"] = show["D"].dt.strftime("%d-%m-%Y")
    show["Status"] = show["Status"].map({"Present": "✅ Present", "Absent": "❌ Absent"}).fillna(show["Status"])
    st.dataframe(show[["Date", "Status"]], hide_index=True)


def receipt_html(kid, row, total):
    e = html.escape
    rec = e(row["Receipt_No"].strip() or "—")
    return f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Fee Receipt {rec}</title>
<style>body{{font-family:Arial,sans-serif;margin:0;background:#f3f4f6}}
.box{{max-width:520px;margin:16px auto;background:#fff;border:1px solid #d1d5db;border-radius:10px;padding:20px}}
h2{{margin:0;text-align:center}} .c{{text-align:center;color:#555;margin:2px 0 14px}}
table{{width:100%;border-collapse:collapse}} td{{padding:8px 4px;border-bottom:1px solid #eee}}
td:first-child{{color:#555}} td:last-child{{text-align:right;font-weight:bold}}
.f{{font-size:12px;color:#666;text-align:center;margin-top:14px}}
button{{display:block;margin:14px auto 0;padding:10px 18px;border:0;border-radius:8px;background:#2563eb;color:#fff;font-size:15px}}
@media print{{button{{display:none}} body{{background:#fff}} .box{{border:0}}}}</style></head><body><div class="box">
<h2>{e(INSTITUTE)}</h2><div class="c">Fee Receipt</div>
<table>
<tr><td>Receipt No.</td><td>{rec}</td></tr>
<tr><td>Date</td><td>{e(row['D'].strftime('%d-%m-%Y'))}</td></tr>
<tr><td>Student</td><td>{e(kid['Name'])}</td></tr>
<tr><td>Batch</td><td>{e(kid['Batch'])}</td></tr>
<tr><td>Amount received</td><td>{e(money(row['Amt']))}</td></tr>
<tr><td>Total fee</td><td>{e(money(total))}</td></tr>
<tr><td>Total paid till this receipt</td><td>{e(money(row['Cum']))}</td></tr>
<tr><td>Balance after this receipt</td><td>{e(money(row['Bal']))}</td></tr>
</table>
<div class="f">Branch 1: 2nd Floor, Shakambari Stationery, Nandanvan Cement Road, Nagpur (8446209780)<br>
Branch 2: Pl. No. 95, Vaishali Nagar Main Road, Opp. OLIVE Hospital, Nagpur 7721002907<br>This is a computer generated receipt.</div>
<button onclick="window.print()">Print / Save as PDF</button></div></body></html>"""


def qr_png(data):
    try:
        import qrcode

        buf = io.BytesIO()
        qrcode.make(data).save(buf, format="PNG")
        return buf.getvalue()
    except Exception:
        return None


def fees_view(kid):
    sid = kid["Student_ID"]
    total = num(kid["Total_Fee"])
    if total <= 0:
        st.info("Fee details are not set yet. Please contact the teacher.")
        return
    f = fees_all[fees_all["Student_ID"] == sid]
    p = f.copy()
    p["D"] = pd.to_datetime(p["Date"], errors="coerce")
    p["Amt"] = numcol(p["Amount_Paid"])
    p = p.sort_values("D", kind="stable")
    p["Cum"] = p["Amt"].cumsum()
    p["Bal"] = (total - p["Cum"]).clip(lower=0)
    paid = float(p["Amt"].sum())
    rem = max(total - paid, 0)

    tag = "<span class='badge b-green'>Fully paid</span>" if rem <= 0 else "<span class='badge b-red'>Payment due</span>"
    st.markdown(tag, unsafe_allow_html=True)
    c1, c2, c3 = st.columns(3)
    c1.metric("Total fee", money(total))
    c2.metric("Paid", money(paid))
    c3.metric("Remaining", money(rem))
    st.progress(min(paid / total, 1.0))

    if rem > 0:
        upi = _secret("upi_id").strip()
        if upi:
            name = _secret("upi_name", INSTITUTE)
            link = f"upi://pay?pa={quote(upi)}&pn={quote(name)}&am={rem:.2f}&cu=INR&tn={quote('Fee ' + kid['Name'])}"
            st.markdown(pbtn(f"📲 Pay {money(rem)} via UPI", link, "p-upi"), unsafe_allow_html=True)
            png = qr_png(link)
            if png:
                st.image(png, caption="Or scan this QR with any UPI app", width=200)
        shot = (
            f"Hello, I have paid the fee for {kid['Name']} ({kid['Batch']}). "
            "Sending the payment screenshot here."
        )
        st.markdown(
            pbtn("📤 Send payment screenshot on WhatsApp", f"https://wa.me/{help_number()}?text={quote(shot, safe='')}", "p-wa"),
            unsafe_allow_html=True,
        )

    st.markdown("**Payments**")
    if p.empty:
        st.write("No payments recorded yet.")
        return
    for idx, r in p.iloc[::-1].iterrows():
        left, right = st.columns([3, 2])
        d = r["D"].strftime("%d-%m-%Y") if pd.notna(r["D"]) else r["Date"]
        left.markdown(f"**{money(r['Amt'])}**<br><span class='sub'>{d} · Receipt: {r['Receipt_No'].strip() or '—'}</span>", unsafe_allow_html=True)
        if pd.notna(r["D"]):
            right.download_button(
                "⬇️ Receipt",
                data=receipt_html(kid, r, total).encode("utf-8"),
                file_name=f"receipt_{(r['Receipt_No'].strip() or d).replace('/', '-')}.html",
                mime="text/html",
                key=f"rc_{sid}_{idx}",
            )


def prep_marks(df):
    m = df.copy()
    m["Obtained"] = pd.to_numeric(m["Marks_Obtained"], errors="coerce")
    m["Total"] = pd.to_numeric(m["Total_Marks"], errors="coerce")
    m = m.dropna(subset=["Obtained", "Total"])
    m = m[m["Total"] > 0]
    m["Percent"] = (m["Obtained"] / m["Total"] * 100).round(1)
    m["D"] = pd.to_datetime(m["Date"], errors="coerce")
    m["Subject"] = m["Subject"].str.strip().str.title()
    m["Key"] = m["Test_Name"].str.strip().str.lower() + "|" + m["Subject"].str.lower()
    return m


def progress_view(kid):
    sid = kid["Student_ID"]
    batch = kid["Batch"].strip().lower()
    mates = students[
        (students["Batch"].str.strip().str.lower() == batch) & (students["Status"].str.strip().str.lower() != "left")
    ]
    allm = prep_marks(marks_all[marks_all["Student_ID"].isin(mates["Student_ID"])])
    allm = allm.drop_duplicates(subset=["Student_ID", "Key"], keep="last")
    if allm[allm["Student_ID"] == sid].empty:
        st.info("No test results yet.")
        return
    allm["Rank"] = allm.groupby("Key")["Percent"].rank(method="min", ascending=False).astype(int)
    stats = allm.groupby("Key").agg(BatchAvg=("Percent", "mean"), BatchHigh=("Percent", "max"), N=("Percent", "count"))
    m = allm[allm["Student_ID"] == sid].join(stats, on="Key").sort_values("D", kind="stable").reset_index(drop=True)

    overall = m["Percent"].tolist()
    last = m.iloc[-1]
    c1, c2, c3 = st.columns(3)
    c1.metric("Average", f"{sum(overall) / len(overall):.0f}%")
    c2.metric("Tests", len(m))
    c3.metric("Latest rank", f"{int(last['Rank'])}/{int(last['N'])}")
    st.markdown(f"**Overall:** {trend_text(overall)}")
    st.caption(
        f"Latest test: {last['Test_Name']} ({last['Subject']}). "
        "Rank is among students of the same batch who gave that test."
    )

    st.markdown("**All test marks**")
    t = pd.DataFrame(
        {
            "Date": m["D"].dt.strftime("%d-%m-%Y"),
            "Test": m["Test_Name"],
            "Subject": m["Subject"],
            "Marks": m.apply(lambda r: f"{r['Obtained']:g}/{r['Total']:g}", axis=1),
            "%": m["Percent"],
            "Rank": m.apply(lambda r: f"{int(r['Rank'])}/{int(r['N'])}", axis=1),
            "Batch avg %": m["BatchAvg"].round(1),
            "Batch highest %": m["BatchHigh"],
        }
    )
    st.dataframe(t.iloc[::-1], hide_index=True)

    avg = m.groupby("Subject")["Percent"].mean().round(1)
    if len(avg) > 1:
        st.markdown("**Subject-wise average**")
        st.bar_chart(avg, height=200)
        st.caption(f"Needs most attention: {avg.idxmin()} ({avg.min():.0f}%)")

    st.markdown("**Progress by subject** (child vs batch average)")
    for subj in sorted(m["Subject"].unique()):
        d = m[m["Subject"] == subj].reset_index(drop=True)
        d["Label"] = [
            f"{i + 1}. {n} ({dt.strftime('%d %b') if pd.notna(dt) else ''})"
            for i, (n, dt) in enumerate(zip(d["Test_Name"], d["D"]))
        ]  # numbered, so two tests with the same name never merge
        long = pd.concat(
            [
                d[["Label", "Percent"]].assign(Series="Your child"),
                d[["Label", "BatchAvg"]].rename(columns={"BatchAvg": "Percent"}).assign(Series="Batch average"),
            ]
        )
        st.markdown(f"**{subj}** · avg {d['Percent'].mean():.0f}% · {trend_text(d['Percent'].tolist())}")
        chart = (
            alt.Chart(long)
            .mark_line(point=True)
            .encode(
                x=alt.X("Label:N", sort=None, title=None),
                y=alt.Y("Percent:Q", scale=alt.Scale(domain=[0, 100]), title="%"),
                color=alt.Color("Series:N", legend=alt.Legend(orient="bottom", title=None)),
                strokeDash=alt.StrokeDash("Series:N", legend=None),
                tooltip=["Label", "Series", "Percent"],
            )
            .properties(height=200)
        )
        st.altair_chart(chart)

    # Checked Answer Sheets Viewer (AI-checked sheets uploaded from CRM)
    sheets_all = load_sheet("AnswerSheets")
    my_sheets = sheets_all[sheets_all["Student_ID"] == sid].copy()
    if not my_sheets.empty:
        st.markdown("### 📄 Checked Answer Sheets")
        for _, sh in my_sheets.iloc[::-1].iterrows():
            title = f"{sh['Test_Name']} ({sh['Subject']}) — {sh['Marks_Obtained']}/{sh['Total_Marks']} ({sh['Date']})"
            with st.expander(title):
                if sh["Feedback"].strip():
                    st.info(f"**Teacher / AI Feedback:** {sh['Feedback']}")
                try:
                    q_list = json.loads(sh["Question_JSON"] or "[]")
                    if q_list:
                        st.dataframe(pd.DataFrame(q_list), hide_index=True)
                except Exception:
                    pass
                try:
                    urls = json.loads(sh["Photo_URLs"] or "[]")
                    for idx, u in enumerate(urls, start=1):
                        st.image(u, caption=f"Page {idx}", use_container_width=True)
                except Exception:
                    st.caption("Photos load nahi ho payi.")


NOTICE_ICON = {"exam": "📝", "exam / test": "📝", "holiday": "🏖️", "ptm": "👨‍👩‍👧", "notice": "📢"}


def notices_view(kid):
    n = notices_all.copy()
    if n.empty:
        st.info("No notices right now.")
        return
    batch = kid["Batch"].strip().lower()
    target = n["Batch"].str.strip().str.lower()
    n = n[(target == "") | (target == "all batches") | (target == "all") | (target == batch)]
    today = datetime.now(TZ).date()

    def alive(v):
        try:
            return date.fromisoformat(v.strip()) >= today
        except ValueError:
            return True  # no / bad expiry date -> keep showing

    n = n[n["Valid_Till"].map(alive)]
    n = n.assign(_d=pd.to_datetime(n["Date"], errors="coerce")).sort_values("_d", ascending=False, kind="stable")
    if n.empty:
        st.info("No notices right now.")
        return
    for _, r in n.head(30).iterrows():
        icon = NOTICE_ICON.get(r["Type"].strip().lower(), "📢")
        with st.container(border=True):
            when = r["_d"].strftime("%d-%m-%Y") if pd.notna(r["_d"]) else ""
            st.markdown(
                f"{icon} **{html.escape(r['Title'])}**<br><span class='sub'>{html.escape(r['Type'])} · {when}</span>",
                unsafe_allow_html=True,
            )
            if r["Message"].strip():
                st.write(r["Message"])


def settings_view(kid):
    st.markdown("### 🔐 Change Login PIN")
    st.caption(f"Registered Mobile: **{kid['Parent_Phone']}**")
    with st.form("change_pin_form", clear_on_submit=True):
        cur_pin = st.text_input("Current PIN", type="password", max_chars=6, placeholder="Enter current 6-digit PIN")
        new_pin = st.text_input("New PIN (6 digits)", type="password", max_chars=6, placeholder="Enter new 6-digit PIN")
        confirm_pin = st.text_input("Confirm New PIN", type="password", max_chars=6, placeholder="Re-enter new 6-digit PIN")
        save_btn = st.form_submit_button("Update PIN")

    if save_btn:
        cur_pin = cur_pin.strip()
        new_pin = new_pin.strip()
        confirm_pin = confirm_pin.strip()

        if not verify_pin(cur_pin, kid["Parent_PIN"]):
            st.error("Current PIN galat hai. Please dobara check karein.")
        elif not re.fullmatch(r"\d{6}", new_pin):
            st.error("Naya PIN exactly 6 digits ka number hona chahiye.")
        elif new_pin != confirm_pin:
            st.error("New PIN aur Confirm PIN match nahi kar rahe hain.")
        elif new_pin == cur_pin:
            st.warning("Naya PIN purane PIN se alag hona chahiye.")
        else:
            try:
                hashed = hash_pin(new_pin)
                parent_phone = kid["Parent_Phone"].strip()
                target_rows = find_rows("Students", 5, parent_phone)
                if not target_rows:
                    st.error("Student record Google Sheet mein nahi mila.")
                else:
                    for r in target_rows:
                        update_cells("Students", r, {"Parent_PIN": hashed})
                    st.cache_data.clear()
                    st.success("PIN successfully update ho gaya! Agli baar login ke liye naya PIN use karein.")
            except Exception as e:
                st.error(f"PIN update fail ho gaya: {e}")


# ---------------------------------------------------------------- exams (with proctoring)
FINAL_STATES = ("Submitted", "Auto-submitted", "Expired")
exams_all = load_sheet("Exams")
questions_all = load_sheet("Questions")
attempts_all = load_sheet("Attempts")

PROCTOR_HTML = '<div id="aim-pill"></div><button id="aim-fs" type="button">⛶ Fullscreen</button>'
PROCTOR_CSS = """
#aim-pill{position:fixed;top:3.4rem;right:.5rem;z-index:100000;background:#111827;color:#fff;
  padding:6px 12px;border-radius:999px;font:700 14px/1.2 sans-serif;box-shadow:0 2px 8px rgba(0,0,0,.4)}
#aim-pill.warn{background:#b91c1c}
#aim-fs{position:fixed;top:3.4rem;left:.5rem;z-index:100000;background:#2563eb;color:#fff;border:0;
  padding:6px 10px;border-radius:999px;font:600 13px sans-serif}
"""
# Runs in the exam page. Reports tab/app switches, leaving fullscreen, copy/paste/right-click,
# devtools / print shortcuts, and tells Python when the time is over.
PROCTOR_JS = """
export default function(component) {
  const { data, setTriggerValue } = component;
  const pill = document.getElementById('aim-pill');
  const fsBtn = document.getElementById('aim-fs');
  const endAt = Date.now() + data.remaining_ms;
  const S = { q: [], away: null, hidden: false, fs: false, last: {}, up: false, ft: null };

  const fmt = (ms) => {
    const s = Math.max(0, Math.floor(ms / 1000));
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60;
    return (h ? h + ':' : '') + String(m).padStart(2, '0') + ':' + String(r).padStart(2, '0');
  };
  const paint = () => {
    if (!pill) return;
    const left = endAt - Date.now();
    const lim = data.max > 0 ? '/' + data.max : '';
    pill.textContent = '⏱ ' + fmt(left) + '  ⚠ ' + data.viol + lim;
    pill.className = (data.viol > 0 || left < 60000) ? 'warn' : '';
    if (left <= 0 && !S.up) { S.up = true; setTriggerValue('timeup', true); }
  };
  const flush = () => { if (S.q.length) setTriggerValue('violations', S.q.splice(0)); };
  const push = (type, extra) => {
    const now = Date.now();
    if (S.last[type] && now - S.last[type] < 1500) return;
    S.last[type] = now;
    S.q.push(Object.assign({ type: type }, extra || {}));
    clearTimeout(S.ft);
    S.ft = setTimeout(flush, 600);
  };
  const back = () => {
    if (S.away === null) return;
    const secs = Math.round((Date.now() - S.away) / 1000);
    const type = S.hidden ? 'tab_switch' : 'window_blur';
    S.away = null; S.hidden = false;
    if (secs >= 1) push(type, { secs: secs });
  };

  const onVis = () => {
    if (document.hidden) { if (S.away === null) S.away = Date.now(); S.hidden = true; }
    else { back(); }
  };
  const onBlur = () => { setTimeout(() => { if (!document.hasFocus() && S.away === null) { S.away = Date.now(); S.hidden = false; } }, 250); };
  const onFocus = () => { if (!document.hidden) back(); };
  const onFs = () => {
    const on = !!document.fullscreenElement;
    if (S.fs && !on) push('exit_fullscreen');
    S.fs = on;
  };
  const stop = (type) => (e) => { e.preventDefault(); push(type); };
  const onCopy = stop('copy_paste'), onCtx = stop('right_click');
  const onKey = (e) => {
    const k = (e.key || '').toLowerCase();
    const mod = e.ctrlKey || e.metaKey;
    if (k === 'f12' || (mod && e.shiftKey && ['i', 'j', 'c'].includes(k))) { e.preventDefault(); push('devtools_key'); }
    else if (mod && ['c', 'v', 'x', 'a', 'p', 's', 'u'].includes(k)) { e.preventDefault(); push('shortcut_' + k); }
    else if (k === 'printscreen') { push('print_screen'); }
  };

  document.addEventListener('visibilitychange', onVis);
  window.addEventListener('blur', onBlur);
  window.addEventListener('focus', onFocus);
  document.addEventListener('fullscreenchange', onFs);
  ['copy', 'cut', 'paste'].forEach((n) => document.addEventListener(n, onCopy));
  document.addEventListener('contextmenu', onCtx);
  document.addEventListener('keydown', onKey, true);
  if (fsBtn) fsBtn.onclick = () => { const el = document.documentElement; if (el.requestFullscreen) el.requestFullscreen().catch(() => {}); };
  paint();
  const tick = setInterval(paint, 1000);
  window.__aimProctorTest = { push: push, flush: flush };  // used only by automated tests

  return () => {
    clearInterval(tick); clearTimeout(S.ft);
    document.removeEventListener('visibilitychange', onVis);
    window.removeEventListener('blur', onBlur);
    window.removeEventListener('focus', onFocus);
    document.removeEventListener('fullscreenchange', onFs);
    ['copy', 'cut', 'paste'].forEach((n) => document.removeEventListener(n, onCopy));
    document.removeEventListener('contextmenu', onCtx);
    document.removeEventListener('keydown', onKey, true);
  };
}
"""
proctor = (
    st.components.v2.component(
        "aim_proctor", html=PROCTOR_HTML, css=PROCTOR_CSS, js=PROCTOR_JS, isolate_styles=False
    )
    if hasattr(st.components, "v2")
    else None
)


def parse_dt(s):
    s = (s or "").strip()
    for f in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(s, f).replace(tzinfo=TZ)
        except ValueError:
            pass
    return None


def attempt_deadline(ex, started_str):
    """Server-side end time: start + duration, but never later than the exam window's end."""
    started = parse_dt(started_str) or datetime.now(TZ)
    end = started + timedelta(minutes=int(num(ex["Duration_Min"]) or 60))
    win_end = parse_dt(ex["End_At"])
    return min(end, win_end) if win_end else end


def exam_state(ex, att):
    now_dt = datetime.now(TZ)
    if att is not None:
        if att["Status"] in FINAL_STATES:
            return "done"
        return "running" if now_dt < attempt_deadline(ex, att["Started_At"]) else "expired"
    start, end = parse_dt(ex["Start_At"]), parse_dt(ex["End_At"])
    if start and now_dt < start:
        return "upcoming"
    if end and now_dt > end:
        return "missed"
    return "live"


def thumb_b64(img_bytes):
    """Small selfie thumbnail (a few KB) so it fits in one Google Sheet cell."""
    try:
        from PIL import Image

        im = Image.open(io.BytesIO(img_bytes)).convert("RGB")
        im.thumbnail((180, 180))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=45)
        s = base64.b64encode(buf.getvalue()).decode()
        return s if len(s) < 45000 else ""
    except Exception:
        return ""


def log_text(viol):
    parts = []
    for v in viol:
        t = v["type"] + (f"({v['secs']}s)" if v.get("secs") else "")
        parts.append(f"{t}@{v.get('time', '')}")
    return "; ".join(parts)[:3000]


def exam_questions(exam_id):
    q = questions_all[questions_all["Exam_ID"] == exam_id]
    return q.set_index("Question_ID", drop=False)


def shuffled_orders(exam_id, sid, qs):
    """Same student always gets the same order; different students get different orders."""
    rnd = random.Random(f"{exam_id}|{sid}")
    ids = list(qs["Question_ID"])
    rnd.shuffle(ids)
    opts = {}
    for qid in ids:
        letters = [l for l in "ABCD" if str(qs.loc[qid, l]).strip()]
        rnd.shuffle(letters)
        opts[qid] = letters
    return ids, opts


def score_attempt(ex, qs, answers):
    per = num(ex["Marks_Per_Q"]) or 1.0
    neg = num(ex["Negative"])
    score = total = 0.0
    right = wrong = skipped = 0
    for qid, q in qs.iterrows():
        m = num(q["Marks"]) or per
        total += m
        a = answers.get(qid)
        if not a:
            skipped += 1
        elif a == q["Correct"].strip().upper():
            score += m
            right += 1
        else:
            score -= neg
            wrong += 1
    return score, total, right, wrong, skipped


def persist_violations(S):
    rows = find_rows("Attempts", 1, S["aid"])
    if rows:
        update_cells("Attempts", rows[0], {"Violations": len(S["viol"]), "Violation_Log": log_text(S["viol"])})


def start_attempt(kid, ex, selfie_b64):
    aid = f"{ex['Exam_ID']}-{kid['Student_ID']}"
    if find_rows("Attempts", 1, aid):  # one attempt only, checked live in the sheet
        return None
    started = datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S")
    get_ws("Attempts").append_row(
        [aid, ex["Exam_ID"], kid["Student_ID"], kid["Name"], started, "", "Started", "", "", 0, "", "", selfie_b64],
        value_input_option="RAW",
    )
    st.cache_data.clear()
    return aid, started


def begin_run(kid, ex, aid, started_str, resumed=False):
    qs = exam_questions(ex["Exam_ID"])
    ids, opts = shuffled_orders(ex["Exam_ID"], kid["Student_ID"], qs)
    deadline = attempt_deadline(ex, started_str).timestamp()
    S = {
        "aid": aid, "sid": kid["Student_ID"], "exam": ex.to_dict() if hasattr(ex, "to_dict") else dict(ex),
        "order": ids, "opts": opts, "idx": 0, "answers": {}, "viol": [], "deadline": deadline, "confirm": False,
    }
    if resumed:  # the page was reloaded / reopened: answers on screen are gone, and it is recorded
        S["viol"].append({"type": "page_reload", "time": datetime.now(TZ).strftime("%H:%M:%S")})
        st.session_state["exam_run"] = S
        persist_violations(S)
    st.session_state["exam_run"] = S


def finish_exam(S, reason):
    ex = S["exam"]
    qs = exam_questions(ex["Exam_ID"])
    rows = find_rows("Attempts", 1, S["aid"])
    live = get_ws("Attempts").row_values(rows[0]) if rows else []
    if rows and (live + [""] * 7)[6] not in FINAL_STATES:
        score, total, right, wrong, skipped = score_attempt(ex, qs, S["answers"])
        status = "Auto-submitted" if reason else "Submitted"
        log = log_text(S["viol"]) + (f" | {reason}" if reason else "")
        update_cells(
            "Attempts", rows[0],
            {
                "Submitted_At": datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S"), "Status": status,
                "Score": score, "Total": total, "Violations": len(S["viol"]), "Violation_Log": log[:3000],
                "Answers": json.dumps({k: v for k, v in S["answers"].items() if v}),
            },
        )
        kid = students[students["Student_ID"] == S["sid"]].iloc[0]
        get_ws("Marks").append_row(
            [datetime.now(TZ).strftime("%Y-%m-%d"), S["sid"], kid["Name"], ex["Title"], ex["Subject"], max(score, 0), total],
            value_input_option="RAW",
        )
    st.cache_data.clear()
    st.session_state.pop("exam_run", None)
    st.session_state["exam_done"] = {"aid": S["aid"], "exam": ex, "reason": reason}
    st.rerun()


def expire_attempt(att):
    rows = find_rows("Attempts", 1, att["Attempt_ID"])
    if rows:
        update_cells("Attempts", rows[0], {"Status": "Expired", "Score": 0, "Submitted_At": datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S")})
        st.cache_data.clear()


def result_view(att, ex):
    score, total = num(att["Score"]), num(att["Total"])
    pct = (max(score, 0) / total * 100) if total else 0
    c1, c2, c3 = st.columns(3)
    c1.metric("Score", f"{score:g}/{total:g}")
    c2.metric("Percent", f"{pct:.0f}%")
    c3.metric("Violations", int(num(att["Violations"])))
    if att["Status"] == "Auto-submitted":
        st.warning("This exam was submitted automatically (time over or too many violations).")
    if att["Status"] == "Expired":
        st.error("Time ended before the exam was submitted.")
        return
    if str(ex["Show_Answers"]).strip().lower() != "yes":
        st.caption("Correct answers are not shown for this exam.")
        return
    qs = exam_questions(ex["Exam_ID"])
    try:
        given = json.loads(att["Answers"] or "{}")
    except ValueError:
        given = {}
    rows = []
    for i, (qid, q) in enumerate(qs.iterrows(), start=1):
        mine, right = given.get(qid, ""), q["Correct"].strip().upper()
        rows.append(
            {
                "#": i, "Question": q["Question"],
                "Your answer": f"{mine}. {q[mine]}" if mine else "—",
                "Correct answer": f"{right}. {q[right]}" if right in "ABCD" and right else "—",
                "": "✅" if mine and mine == right else ("❌" if mine else "➖"),
            }
        )
    st.dataframe(pd.DataFrame(rows), hide_index=True)


def intro_panel(kid, ex):
    e = ex
    st.markdown(f"### {e['Title']}")
    st.write(f"**Subject:** {e['Subject']}  \n**Time allowed:** {int(num(e['Duration_Min']))} minutes")
    maxv = int(num(e["Max_Violations"]))
    st.markdown(
        "**Rules (please read):**\n"
        "- You get **one attempt**. The timer starts when you press Start and cannot be paused.\n"
        "- Do **not** switch tabs or apps, minimise the browser, or leave full screen. Each time is recorded"
        + (f", and the exam is **submitted automatically after {maxv} warnings**." if maxv > 0 else ".")
        + "\n- Copy, paste, right-click and shortcut keys are blocked and recorded.\n"
        "- Do **not** refresh or close this page. Refreshing loses the answers on screen and is recorded.\n"
        "- Your teacher can see the violation log"
        + (" and the photo taken at the start." if str(e["Require_Selfie"]).strip().lower() == "yes" else ".")
        + "\n- Use the **⛶ Fullscreen** button on the exam screen for best results."
    )
    selfie = None
    need_selfie = str(e["Require_Selfie"]).strip().lower() == "yes"
    if need_selfie:
        selfie = st.camera_input("Take a clear photo of the student to begin")
    ok = st.checkbox(
        "I have read the rules and agree" + (". I (parent/guardian) allow this exam photo to be stored for teachers." if need_selfie else "."),
        key=f"agree_{e['Exam_ID']}",
    )
    c1, c2 = st.columns(2)
    if c2.button("Cancel"):
        st.session_state.pop("exam_intro", None)
        st.rerun()
    if c1.button("▶️ Start exam", disabled=not ok or (need_selfie and selfie is None)):
        started = start_attempt(kid, e, thumb_b64(selfie.getvalue()) if selfie else "")
        if started is None:
            st.error("An attempt for this exam already exists.")
        else:
            st.session_state.pop("exam_intro", None)
            begin_run(kid, e, started[0], started[1])
            st.rerun()


def exams_view(kid):
    if proctor is None:
        st.info("Online exams need a newer version of the app server. Please contact the teacher.")
        return
    sid = kid["Student_ID"]
    batch = kid["Batch"].strip().lower()
    ex = exams_all[exams_all["Status"].str.strip().str.lower() == "published"]
    tgt = ex["Batch"].str.strip().str.lower()
    ex = ex[(tgt == "") | (tgt == "all batches") | (tgt == batch)]
    if ex.empty:
        st.info("No exams scheduled right now.")
        return
    mine = attempts_all[attempts_all["Student_ID"] == sid].set_index("Exam_ID", drop=False)

    intro = st.session_state.get("exam_intro")
    if intro:
        hit = ex[ex["Exam_ID"] == intro]
        if not hit.empty and exam_state(hit.iloc[0], None if intro not in mine.index else mine.loc[intro]) == "live":
            intro_panel(kid, hit.iloc[0])
            return
        st.session_state.pop("exam_intro", None)

    ex = ex.assign(_s=ex["Start_At"]).sort_values("_s", ascending=False)
    for _, e in ex.iterrows():
        att = mine.loc[e["Exam_ID"]] if e["Exam_ID"] in mine.index else None
        state = exam_state(e, att)
        if state == "expired":
            expire_attempt(att)
            att = att.copy()
            att["Status"], att["Score"] = "Expired", 0
            state = "done"
        start, end = parse_dt(e["Start_At"]), parse_dt(e["End_At"])
        window = (
            f"{start.strftime('%d-%m-%Y %H:%M')} to {end.strftime('%d-%m-%Y %H:%M')}" if start and end else ""
        )
        with st.container(border=True):
            tag = {
                "upcoming": ("Upcoming", "b-blue"), "live": ("Live now", "b-green"), "running": ("In progress", "b-amber"),
                "done": ("Completed", "b-grey"), "missed": ("Missed", "b-red"),
            }[state]
            st.markdown(
                f"**{html.escape(e['Title'])}** &nbsp; <span class='badge {tag[1]}'>{tag[0]}</span><br>"
                f"<span class='sub'>{html.escape(e['Subject'])} · {int(num(e['Duration_Min']))} min · {window}</span>",
                unsafe_allow_html=True,
            )
            if state == "live":
                if st.button("Start exam", key=f"ex_start_{e['Exam_ID']}"):
                    st.session_state["exam_intro"] = e["Exam_ID"]
                    st.rerun()
            elif state == "running":
                st.caption("An attempt is already in progress for this exam.")
                if st.button("Resume exam", key=f"ex_resume_{e['Exam_ID']}"):
                    begin_run(kid, e, att["Attempt_ID"], att["Started_At"], resumed=True)
                    st.rerun()
            elif state == "done":
                with st.expander("View result"):
                    result_view(att, e)


def run_exam():
    S = st.session_state["exam_run"]
    ex = S["exam"]
    kid = students[students["Student_ID"] == S["sid"]].iloc[0]
    qs = exam_questions(ex["Exam_ID"])
    max_v = int(num(ex["Max_Violations"]))
    remaining = S["deadline"] - time.time()

    res = proctor(
        key=f"proctor_{S['aid']}_{len(S['viol'])}",  # new key when the count changes -> counter refreshes
        data={"remaining_ms": int(max(remaining, 0) * 1000), "viol": len(S["viol"]), "max": max_v},
        on_violations_change=lambda: None,
        on_timeup_change=lambda: None,
    )
    new = getattr(res, "violations", None)
    if new:
        for v in new:
            S["viol"].append(
                {"type": str(v.get("type", "?"))[:30], "secs": v.get("secs"), "time": datetime.now(TZ).strftime("%H:%M:%S")}
            )
        persist_violations(S)
        S["warn"] = f"⚠️ Warning: {new[-1].get('type', 'violation').replace('_', ' ')} was recorded."
        st.rerun()  # draw again so the counter and the auto-submit check see the new count
    if getattr(res, "timeup", None) or remaining <= 0:
        finish_exam(S, "Time over")
    if max_v > 0 and len(S["viol"]) > max_v:
        finish_exam(S, "Too many violations")

    header("Exam in progress")
    warn = S.pop("warn", None)
    if warn:
        st.warning(warn)
    st.markdown(f"### {ex['Title']} · {ex['Subject']}")
    n = len(S["order"])
    if n == 0:
        st.error("This exam has no questions yet.")
        return
    S["idx"] = min(S["idx"], n - 1)
    qid = S["order"][S["idx"]]
    q = qs.loc[qid]
    letters = S["opts"][qid]
    labels = {f"{chr(65 + i)}. {q[l]}": l for i, l in enumerate(letters)}
    st.progress((S["idx"] + 1) / n, text=f"Question {S['idx'] + 1} of {n}")
    st.markdown(f"**{q['Question']}**")

    key = f"ans_{S['aid']}_{qid}"

    def _save(qid=qid, key=key, labels=labels):
        S["answers"][qid] = labels.get(st.session_state.get(key))

    cur = S["answers"].get(qid)
    idx = letters.index(cur) if cur in letters else None
    st.radio("Choose one answer", list(labels), index=idx, key=key, on_change=_save)

    def _go(i):
        S["idx"] = i
        S["confirm"] = False

    c1, c2 = st.columns(2)
    c1.button("⬅ Previous", disabled=S["idx"] == 0, on_click=_go, args=(S["idx"] - 1,))
    c2.button("Next ➡", disabled=S["idx"] >= n - 1, on_click=_go, args=(S["idx"] + 1,))

    answered = sum(1 for v in S["answers"].values() if v)
    names = [f"{i + 1} {'✅' if S['answers'].get(S['order'][i]) else '⬜'}" for i in range(n)]
    pick = st.selectbox("Jump to question", names, index=S["idx"], key=f"jump_{S['aid']}_{S['idx']}")
    if names.index(pick) != S["idx"]:
        _go(names.index(pick))
        st.rerun()
    st.caption(f"Answered {answered} of {n} · {int(max(remaining, 0) // 60)} min left")

    if not S["confirm"]:
        if st.button("Submit exam"):
            S["confirm"] = True
            st.rerun()
    else:
        st.warning(f"Submit now? {n - answered} question(s) are unanswered. You cannot change answers later.")
        y, c = st.columns(2)
        if y.button("Yes, submit"):
            finish_exam(S, "")
        if c.button("Not yet"):
            S["confirm"] = False
            st.rerun()


# ---------------------------------------------------------------- page
if st.session_state.get("exam_run"):  # exam mode: nothing else is shown
    run_exam()
    st.stop()

done = st.session_state.get("exam_done")
if done:
    header("Exam submitted")
    st.success(f"Your exam '{done['exam']['Title']}' has been submitted." + (f" ({done['reason']})" if done["reason"] else ""))
    fresh = load_sheet("Attempts")
    row = fresh[fresh["Attempt_ID"] == done["aid"]]
    if not row.empty:
        result_view(row.iloc[0], done["exam"])
    if st.button("⬅ Back to portal"):
        st.session_state.pop("exam_done", None)
        st.rerun()
    footer()
    st.stop()

top, out = st.columns([3, 1])
with top:
    header("Parent Portal")
if out.button("Logout"):
    try:
        cookie_manager.delete("aim_parent_session")
    except Exception:
        pass
    st.session_state.clear()
    st.rerun()


names = {f"{r.Name} ({r.Batch})": r.Student_ID for r in kids.itertuples()}
if len(names) > 1:
    pick = st.selectbox("Select child", list(names.keys()))
    sid = names[pick]
else:
    sid = next(iter(names.values()))
kid = kids[kids["Student_ID"] == sid].iloc[0]

st.subheader(kid["Name"])
st.caption(
    f"Batch: {kid['Batch']}"
    + (f" · Session: {kid['Session']}" if kid["Session"].strip() else "")
    + (f" · {kid['Branch']}" if kid["Branch"].strip() else "")
)

t_att, t_fee, t_prog, t_exam, t_not, t_set = st.tabs(
    ["📅 Attendance", "💰 Fees", "📈 Progress", "📝 Exams", "📢 Notices", "⚙️ Settings"]
)
with t_att:
    attendance_view(sid)
with t_fee:
    fees_view(kid)
with t_prog:
    progress_view(kid)
with t_exam:
    exams_view(kid)
with t_not:
    notices_view(kid)
with t_set:
    settings_view(kid)

ask_teacher(kid)
st.caption(f"Data refreshes every minute. · Version {APP_VERSION}")
footer()

# Parent Login Gate (with 24-hour cookie session)
# ----------------------------------------------------------------------------
cookie_manager = stx.CookieManager(key="aim_parent_cookies")


def parent_gate(students_df: pd.DataFrame):
    if st.session_state.get("parent_phone"):
        return st.session_state["parent_phone"]

    # Check saved cookie
    saved_phone = cookie_manager.get("aim_parent_phone")
    saved_tok = cookie_manager.get("aim_parent_token")
    if saved_phone and saved_tok:
        match = students_df[students_df["Parent_Phone"].str.strip() == str(saved_phone).strip()]
        if not match.empty:
            stored_pin = match.iloc[0]["Parent_PIN"].strip()
            if stored_pin and hmac.compare_digest(str(saved_tok), _cookie_token(str(saved_phone).strip(), stored_pin)):
                st.session_state["parent_phone"] = str(saved_phone).strip()
                return st.session_state["parent_phone"]

    header("Parent Portal Login")
    with st.form("parent_login"):
        phone = st.text_input("Registered Parent Mobile Number (10 digits)", max_chars=10)
        pin = st.text_input("Login PIN / Password", type="password", max_chars=10)
        go = st.form_submit_button("Login")

    if go:
        ph = phone.strip()
        pn = pin.strip()
        if not re.fullmatch(r"\d{10}", ph):
            st.error("Please enter a valid 10-digit mobile number.")
        else:
            match = students_df[students_df["Parent_Phone"].str.strip() == ph]
            if match.empty:
                st.error("Is mobile number se koi student registered nahi hai.")
            else:
                stored_pin = match.iloc[0]["Parent_PIN"].strip()
                if not stored_pin:
                    st.error("Aapka PIN abhi set nahi hua hai. Kripya coaching office se sampark karein.")
                elif _verify_pin(pn, stored_pin):
                    st.session_state["parent_phone"] = ph
                    cookie_manager.set("aim_parent_phone", ph, expires_at=datetime.now() + timedelta(hours=24))
                    cookie_manager.set("aim_parent_token", _cookie_token(ph, stored_pin), expires_at=datetime.now() + timedelta(hours=24))
                    st.rerun()
                else:
                    time.sleep(1.0)
                    st.error("Galat PIN. Kripya dobara koshish karein.")
    st.stop()


# ----------------------------------------------------------------------------
# Pages
# ----------------------------------------------------------------------------
def page_overview(student, att_df, marks_df, fees_df):
    sid = student["Student_ID"]
    name = student["Name"]
    st.subheader(f"👋 {name}")
    st.caption(f"ID: {sid} · Batch: {student['Batch']}" + (f" · {student['Branch']}" if student['Branch'].strip() else ""))

    # Attendance summary
    a = att_df[att_df["Student_ID"] == sid]
    total_days = len(a)
    present_days = int((a["Status"] == "Present").sum()) if total_days else 0
    att_pct = f"{present_days / total_days * 100:.1f}%" if total_days else "—"

    # Marks summary
    m = marks_df[marks_df["Student_ID"] == sid].copy()
    m["Marks_Obtained"] = pd.to_numeric(m["Marks_Obtained"], errors="coerce")
    m["Total_Marks"] = pd.to_numeric(m["Total_Marks"], errors="coerce")
    m = m.dropna(subset=["Marks_Obtained", "Total_Marks"])
    m = m[m["Total_Marks"] > 0]
    overall_pct = f"{m['Marks_Obtained'].sum() / m['Total_Marks'].sum() * 100:.1f}%" if not m.empty else "—"

    # Fees summary
    total_fee = num(student["Total_Fee"])
    paid_fee = float(sum(num(x) for x in fees_df.loc[fees_df["Student_ID"] == sid, "Amount_Paid"]))
    rem_fee = max(total_fee - paid_fee, 0.0)

    c1, c2, c3 = st.columns(3)
    c1.metric("Attendance", att_pct)
    c2.metric("Overall Marks", overall_pct)
    c3.metric("Fee Pending", money(rem_fee) if total_fee > 0 else "—")

    # Today's attendance badge
    td = a[a["Date"] == today_iso()]
    if not td.empty:
        status = td.iloc[-1]["Status"]
        cls = "b-green" if status == "Present" else "b-red"
        st.markdown(f"**Aaj ki Attendance:** <span class='badge {cls}'>{html.escape(status)}</span>", unsafe_allow_html=True)
    else:
        st.markdown("**Aaj ki Attendance:** <span class='badge b-grey'>Not marked yet</span>", unsafe_allow_html=True)


def page_attendance(student, att_df):
    st.subheader("📅 Attendance History")
    sid = student["Student_ID"]
    a = att_df[att_df["Student_ID"] == sid].copy()
    if a.empty:
        st.info("Abhi koi attendance record nahi hai.")
        return
    a = a.sort_values("Date", ascending=False)
    total_days = len(a)
    present_days = int((a["Status"] == "Present").sum())
    c1, c2, c3 = st.columns(3)
    c1.metric("Total Days", total_days)
    c2.metric("Present", present_days)
    c3.metric("Absent", total_days - present_days)
    st.dataframe(a[["Date", "Status"]], hide_index=True, use_container_width=True)


def page_marks(student, marks_df):
    st.subheader("📝 Test Marks")
    sid = student["Student_ID"]
    m = marks_df[marks_df["Student_ID"] == sid].copy()
    if m.empty:
        st.info("Abhi koi test marks record nahi hain.")
        return
    m["Marks_Obtained"] = pd.to_numeric(m["Marks_Obtained"], errors="coerce")
    m["Total_Marks"] = pd.to_numeric(m["Total_Marks"], errors="coerce")
    m = m.dropna(subset=["Marks_Obtained", "Total_Marks"])
    m["Percent"] = (m["Marks_Obtained"] / m["Total_Marks"] * 100).round(1)
    m = m.sort_values("Date", ascending=False)
    st.dataframe(
        m[["Date", "Test_Name", "Subject", "Marks_Obtained", "Total_Marks", "Percent"]],
        hide_index=True,
        use_container_width=True,
    )


def page_answer_sheets(student, sheets_df):
    st.subheader("📄 Checked Answer Sheets")
    sid = student["Student_ID"]
    s_df = sheets_df[sheets_df["Student_ID"] == sid].copy()
    if s_df.empty:
        st.info("Abhi koi checked answer sheet upload nahi hui hai.")
        return
    s_df = s_df.sort_values("Date", ascending=False)
    for _, row in s_df.iterrows():
        with st.expander(f"📄 {row['Test_Name']} ({row['Subject']}) · {row['Marks_Obtained']}/{row['Total_Marks']} · {row['Date']}"):
            if row["Feedback"].strip():
                st.info(f"**Teacher Feedback:** {row['Feedback']}")
            # Question-wise breakdown
            try:
                q_list = json.loads(row["Question_JSON"]) if row["Question_JSON"].strip() else []
                if q_list:
                    st.markdown("**Question-wise Marks:**")
                    st.dataframe(pd.DataFrame(q_list), hide_index=True, use_container_width=True)
            except Exception:
                pass
            # Uploaded photos from GCS
            try:
                urls = json.loads(row["Photo_URLs"]) if row["Photo_URLs"].strip() else []
                for idx, u in enumerate(urls, start=1):
                    st.image(u, caption=f"Page {idx}", use_container_width=True)
            except Exception:
                st.caption("Photos load karne mein dikkat aayi.")


def page_fees(student, fees_df):
    st.subheader("💰 Fees Status")
    sid = student["Student_ID"]
    total = num(student["Total_Fee"])
    ph = fees_df[fees_df["Student_ID"] == sid].copy()
    paid = float(sum(num(x) for x in ph["Amount_Paid"]))
    rem = max(total - paid, 0.0)
    c1, c2, c3 = st.columns(3)
    c1.metric("Total Fee", money(total) if total > 0 else "—")
    c2.metric("Paid", money(paid))
    c3.metric("Remaining", money(rem) if total > 0 else "—")
    if ph.empty:
        st.info("Abhi koi fee payment record nahi hai.")
    else:
        st.dataframe(ph[["Date", "Amount_Paid", "Receipt_No", "Note"]], hide_index=True, use_container_width=True)


def page_notices(student, notices_df):
    st.subheader("📢 Notices & Schedule")
    batch = student["Batch"].strip()
    today = today_iso()
    if notices_df.empty:
        st.info("Abhi koi notice nahi hai.")
        return
    n = notices_df[
        (notices_df["Batch"].str.strip().isin(["All batches", batch, ""]))
        & ((notices_df["Valid_Till"].str.strip() == "") | (notices_df["Valid_Till"].str.strip() >= today))
    ].iloc[::-1]
    if n.empty:
        st.info("Aapki batch ke liye abhi koi active notice nahi hai.")
        return
    for _, row in n.iterrows():
        with st.container(border=True):
            st.markdown(
                f"**{html.escape(row['Title'])}**<br>"
                f"<span class='sub'>{html.escape(row['Type'])} · {html.escape(row['Date'])}</span>",
                unsafe_allow_html=True,
            )
            if row["Message"].strip():
                st.write(row["Message"])


def page_settings(parent_phone: str):
    st.subheader("⚙️ Settings")
    st.markdown("**🔑 Change Login PIN**")
    st.caption("Apna current PIN daal kar naya 6-digit PIN set karein. Yeh change aapke sabhi registered bachon (siblings) ke login par apply hoga.")

    with st.form("change_parent_pin", clear_on_submit=True):
        cur_pin = st.text_input("Current PIN", type="password", max_chars=10)
        new_pin = st.text_input("New PIN (6 digits)", type="password", max_chars=6)
        confirm_pin = st.text_input("Confirm New PIN", type="password", max_chars=6)
        ok = st.form_submit_button("Update PIN")

    if ok:
        ws = get_ws("Students")
        all_vals = ws.get_all_values()
        if not all_vals:
            st.error("Sheet khali hai.")
            return
        headers = all_vals[0]
        ph_idx = headers.index("Parent_Phone")
        pin_idx = headers.index("Parent_PIN")

        matched_rows = [
            i + 1
            for i, r in enumerate(all_vals[1:], start=1)
            if len(r) > ph_idx and r[ph_idx].strip() == parent_phone
        ]
        if not matched_rows:
            st.error("Account nahi mila.")
            return

        first_row = all_vals[matched_rows[0] - 1]
        stored_pin = first_row[pin_idx].strip() if len(first_row) > pin_idx else ""

        if not _verify_pin(cur_pin.strip(), stored_pin):
            st.error("Current PIN galat hai.")
        elif not re.fullmatch(r"\d{6}", new_pin.strip()):
            st.error("New PIN exactly 6 digits ka hona chahiye (sirf numbers).")
        elif new_pin.strip() != confirm_pin.strip():
            st.error("New PIN aur Confirm New PIN match nahi kar rahe.")
        else:
            hashed = _hash_pin(new_pin.strip())
            ws.batch_update(
                [{"range": rowcol_to_a1(r, pin_idx + 1), "values": [[hashed]]} for r in matched_rows]
            )
            cookie_manager.set("aim_parent_token", _cookie_token(parent_phone, hashed), expires_at=datetime.now() + timedelta(hours=24))
            st.cache_data.clear()
            st.success("✅ PIN successfully update ho gaya! Agli baar naye PIN se login karein.")

    st.markdown("---")
    if st.button("🔄 Refresh Data"):
        st.cache_data.clear()
        st.rerun()
    st.caption(f"App version: {APP_VERSION}")


# ----------------------------------------------------------------------------
# Main App
# ----------------------------------------------------------------------------
students_df = load_sheet("Students")
parent_phone = parent_gate(students_df)

my_kids = students_df[students_df["Parent_Phone"].str.strip() == parent_phone].reset_index(drop=True)
if my_kids.empty:
    st.error("Is number se koi student record nahi mila.")
    st.stop()

top, out = st.columns([4, 1])
with top:
    header("Parent Portal")
if out.button("Logout"):
    try:
        cookie_manager.delete("aim_parent_phone")
        cookie_manager.delete("aim_parent_token")
    except Exception:
        pass
    st.session_state.clear()
    st.rerun()

if len(my_kids) > 1:
    kid_map = {f"{r['Name']} ({r['Batch']})": idx for idx, r in my_kids.iterrows()}
    pick_kid = st.selectbox("Select Student", list(kid_map.keys()))
    student = my_kids.iloc[kid_map[pick_kid]]
else:
    student = my_kids.iloc[0]

att_df = load_sheet("Attendance")
marks_df = load_sheet("Marks")
fees_df = load_sheet("Fees")
notices_df = load_sheet("Notices")
sheets_df = load_sheet("AnswerSheets")

PAGES = [
    "🏠 Overview",
    "📄 Answer Sheets",
    "📅 Attendance",
    "📝 Marks",
    "💰 Fees",
    "📢 Notices",
    "⚙️ Settings",
]
page = st.radio("Menu", PAGES, horizontal=True, key="parent_page", label_visibility="collapsed")

if page == PAGES[0]:
    page_overview(student, att_df, marks_df, fees_df)
elif page == PAGES[1]:
    page_answer_sheets(student, sheets_df)
elif page == PAGES[2]:
    page_attendance(student, att_df)
elif page == PAGES[3]:
    page_marks(student, marks_df)
elif page == PAGES[4]:
    page_fees(student, fees_df)
elif page == PAGES[5]:
    page_notices(student, notices_df)
elif page == PAGES[6]:
    page_settings(parent_phone)

st.caption(f"App version: {APP_VERSION}")
