import base64
import hashlib
import hmac
import html
import io
import os
import re
import secrets
import threading
import time
from datetime import date, datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo

import altair as alt
import gspread
import pandas as pd
import streamlit as st
from google.oauth2.service_account import Credentials
from gspread.utils import rowcol_to_a1
from streamlit_cookies_controller import CookieController

INSTITUTE = "AIM IIT MEDICAL"
APP_VERSION = "2026-12-15 · v9 (password+cookie+pwa)"
SHEET_NAME = "Student_CRM_DB"
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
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
}
MAX_TRIES = 5
LOCK_SECONDS = 15 * 60
HELP_WHATSAPP = "918446209780"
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
cookies = CookieController()

st.markdown(
    '<link rel="manifest" href="/app/static/manifest.json">',
    unsafe_allow_html=True,
)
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
📍 <b>Branch 2:</b> Vaishali Nagar Main Road, Nagpur<br>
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


try:
    students = load_sheet("Students")
except Exception as e:
    st.error(f"Could not connect right now. Please try again later.\n\n{e}")
    st.stop()
students = students.assign(PP=norm_phone(students["Parent_Phone"]))


# ---------------------------------------------------------------- login & password helpers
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


def hash_pin(secret_text):
    salt = secrets.token_hex(8)
    dk = hashlib.pbkdf2_hmac("sha256", secret_text.encode(), salt.encode(), 120_000).hex()
    return f"pbkdf2${salt}${dk}"


def verify_pin(pin, stored):
    """PINs / passwords are stored as salted hashes (old plain-text PINs still work)."""
    stored = stored.strip()
    if not stored or not pin:
        return False
    if stored.startswith("pbkdf2$"):
        try:
            _, salt, want = stored.split("$", 2)
        except ValueError:
            return False
        got = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), 120_000).hex()
        return hmac.compare_digest(got, want)
    return hmac.compare_digest(stored, pin)


def update_parent_password(parent_digits, new_secret):
    """Update Parent_PIN for all rows matching this parent's 10-digit mobile number."""
    ws = get_spreadsheet().worksheet("Students")
    values = ws.get_all_values()
    if len(values) <= 1:
        return False
    head = values[0]
    phone_col = head.index("Parent_Phone") + 1
    pin_col = head.index("Parent_PIN") + 1
    hashed = hash_pin(new_secret)
    updates = []
    for row_idx, row in enumerate(values[1:], start=2):
        raw_phone = row[phone_col - 1] if len(row) >= phone_col else ""
        digits = re.sub(r"\D", "", raw_phone)[-10:]
        if digits == parent_digits:
            updates.append({"range": rowcol_to_a1(row_idx, pin_col), "values": [[hashed]]})
    if not updates:
        return False
    ws.batch_update(updates)
    st.cache_data.clear()
    return True


def _cookie_secret():
    raw = _secret("cookie_secret") or str(
        dict(st.secrets.get("gcp_service_account", {})).get("private_key_id", "aim-parent-fallback")
    )
    return raw.encode()


def make_parent_token(kid_ids):
    payload = ",".join(kid_ids)
    sig = hmac.new(_cookie_secret(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}|{sig}"


def read_parent_token(token):
    if not token or "|" not in str(token):
        return None
    payload, sig = str(token).rsplit("|", 1)
    want = hmac.new(_cookie_secret(), payload.encode(), hashlib.sha256).hexdigest()
    if hmac.compare_digest(sig, want) and payload:
        return [x for x in payload.split(",") if x]
    return None


def login_screen():
    header("Parent Portal")
    st.caption("Track your child's attendance, fees and study progress.")
    with st.form("login"):
        phone = st.text_input("Parent mobile number (10 digits)", max_chars=14, placeholder="9876543210")
        pin = st.text_input("PIN or Password", type="password", max_chars=32, placeholder="6-digit PIN or your password")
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
                st.error(f"Wrong mobile number or PIN/password. Attempts left: {left}")
        else:
            clear_fails(digits)
            st.session_state["kids"] = good  # only THIS parent's children
            cookies.set("aim_parent_auth", make_parent_token(good), max_age=30 * 86400)
            time.sleep(0.5)
            st.rerun()
    ask_teacher()


if "kids" not in st.session_state:
    saved_kids = read_parent_token(cookies.get("aim_parent_auth"))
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
    cookies.remove("aim_parent_auth")
    st.session_state.clear()
    time.sleep(0.5)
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
Branch 2: Vaishali Nagar Main Road, Nagpur (7721002907)<br>This is a computer generated receipt.</div>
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


# ---------------------------------------------------------------- page
top, out = st.columns([3, 1])
with top:
    header("Parent Portal")
if out.button("Logout"):
    cookies.remove("aim_parent_auth")
    st.session_state.clear()
    time.sleep(0.5)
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

t_att, t_fee, t_prog, t_not = st.tabs(["📅 Attendance", "💰 Fees", "📈 Progress", "📢 Notices"])
with t_att:
    attendance_view(sid)
with t_fee:
    fees_view(kid)
with t_prog:
    progress_view(kid)
with t_not:
    notices_view(kid)

with st.expander("🔑 Set / Change Password"):
    st.caption("Apni pasand ka password set karein (kam se kam 4 characters).")
    with st.form("change_pw_form", clear_on_submit=True):
        cur_pw = st.text_input("Current PIN or Password", type="password", max_chars=32)
        new_pw = st.text_input("New Password (min 4 characters)", type="password", max_chars=32)
        cnf_pw = st.text_input("Confirm New Password", type="password", max_chars=32)
        save_pw = st.form_submit_button("Update Password")
    if save_pw:
        cur_pw_s, new_pw_s, cnf_pw_s = cur_pw.strip(), new_pw.strip(), cnf_pw.strip()
        if not verify_pin(cur_pw_s, kid["Parent_PIN"]):
            st.error("Current PIN/password galat hai.")
        elif len(new_pw_s) < 4:
            st.error("New password kam se kam 4 characters ka hona chahiye.")
        elif new_pw_s != cnf_pw_s:
            st.error("New password aur Confirm password match nahi kar rahe.")
        else:
            if update_parent_password(kid["PP"], new_pw_s):
                st.success("✅ Password successfully update ho gaya! Agli baar naye password se login karein.")
            else:
                st.error("Update nahi ho paya. Thodi der baad dubara try karein.")

ask_teacher(kid)
st.caption(f"Data refreshes every minute. · Version {APP_VERSION}")
footer()
