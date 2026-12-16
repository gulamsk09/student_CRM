import base64
import hashlib
import hmac
import html
import os
import re
import secrets
import time
from datetime import date, datetime, timedelta
from urllib.parse import quote
from zoneinfo import ZoneInfo

import gspread
import pandas as pd
import streamlit as st
from google.oauth2.service_account import Credentials
from gspread.utils import rowcol_to_a1
from streamlit_cookies_controller import CookieController

# ----------------------------------------------------------------------------
# Config
# ----------------------------------------------------------------------------
INSTITUTE = "AIM IIT MEDICAL"
SCHEMA_VERSION = 8  # Config worksheet included
APP_VERSION = "2026-12-15 · v14 (plain-sheet-pw)"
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
    "Enquiries": [
        "Enquiry_ID", "Date", "Name", "Phone", "Class_Interested", "Source",
        "Status", "Follow_Up_Date", "Notes",
    ],
    "Config": ["Key", "Value", "Updated_At"],
}
BATCHES = [
    "11th State CET Morning",
    "11th State CET Evening",
    "12th State CET Morning",
    "12th State CET Evening",
    "9th State",
    "10th State",
    "9th CBSE",
    "10th CBSE",
    "HOSTELER",
    "11th Entrance Batch 1",
    "11th Entrance Batch 2",
    "12th Entrance Batch 1",
    "12th Entrance Batch 2",
]
BRANCHES = ["Branch 1: Nandanvan, Nagpur", "Branch 2: Vaishali Nagar, Nagpur"]
SESSIONS = ["2026-2028", "2025-2027", "2027-2029", "2026-2027", "2025-2026"]
SOURCES = ["Walk-in", "Phone call", "Reference", "Social media", "Other"]
ENQ_STATUS = ["New", "Follow-up", "Demo done", "Joined", "Not interested"]
ENQ_OPEN = ["New", "Follow-up", "Demo done"]
NOTICE_TYPES = ["Notice", "Exam / Test", "Holiday", "PTM"]
PIN_PREFIX = "pbkdf2$"
TZ = ZoneInfo("Asia/Kolkata")  # Streamlit Cloud runs in UTC, so pin the timezone


def now():
    return datetime.now(TZ)


def today_iso():
    return now().strftime("%Y-%m-%d")


def today_display():
    return now().strftime("%d-%m-%Y")


# ----------------------------------------------------------------------------
# Page + mobile-friendly styling
# ----------------------------------------------------------------------------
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


st.set_page_config(page_title=f"{INSTITUTE} - Student CRM", page_icon=_page_icon(), layout="centered")
cookies = CookieController()

st.markdown(
    '<link rel="manifest" href="/app/static/manifest.json">',
    unsafe_allow_html=True,
)

st.markdown(
    """
<style>
.block-container {padding: 4.2rem 0.8rem 3rem 0.8rem; max-width: 720px;}
/* keep columns side-by-side on phones (SMS / WhatsApp, metrics) */
div[data-testid="stHorizontalBlock"] {flex-wrap: nowrap !important; gap: 0.5rem;}
div[data-testid="stHorizontalBlock"] > div,
div[data-testid="stColumn"] {min-width: 0 !important;}
.stButton > button, .stFormSubmitButton > button {width: 100%; border-radius: 0.6rem; font-weight: 600;}
.crm-btn {display:block; text-align:center; padding:0.55rem 0.3rem; border-radius:0.6rem;
          font-weight:600; text-decoration:none !important; color:#fff !important; margin:0.15rem 0;}
.crm-call {background:#2563eb;} .crm-sms {background:#7c3aed;} .crm-wa {background:#16a34a;}
.crm-big {font-size:1.05rem; padding:0.75rem 0.3rem;}
.badge {display:inline-block; padding:0.15rem 0.6rem; border-radius:999px; font-size:0.8rem;
        font-weight:700; color:#fff;}
.b-green {background:#16a34a;} .b-red {background:#dc2626;} .b-grey {background:#6b7280;}
.b-amber {background:#d97706;}
.sub {color:#6b7280; font-size:0.85rem;}
div[role="radiogroup"] {gap:0.4rem; flex-wrap:wrap;}
.alert-box {border:1px solid #dc2626; background:rgba(220,38,38,0.08); border-radius:0.7rem;
            padding:0.6rem; margin-top:0.4rem;}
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


# ----------------------------------------------------------------------------
# Admin login (nothing below runs until the admin password is entered)
# ----------------------------------------------------------------------------
def _admin_password():
    try:
        return str(st.secrets.get("admin_password", ""))
    except Exception:
        return ""


def _admin_token(pw):
    return hmac.new(pw.encode(), b"aim-admin-session", hashlib.sha256).hexdigest()


def admin_gate():
    pw = _admin_password()
    if pw and not st.session_state.get("admin_ok"):
        saved = cookies.get("aim_admin_auth")
        if saved and hmac.compare_digest(str(saved), _admin_token(pw)):
            st.session_state["admin_ok"] = True

    if st.session_state.get("admin_ok"):
        return
    header("Admin login")
    if not pw:
        st.error(
            "Admin password is not set. Add this line in Streamlit Cloud → Settings → Secrets "
            '(at the very top) and reload:\n\nadmin_password = "your-strong-password"'
        )
        st.stop()
    if st.session_state.get("login_tries", 0) >= 5:
        st.error("Too many wrong attempts. Close this tab and try again later.")
        st.stop()
    with st.form("admin_login"):
        entered = st.text_input("Admin password", type="password")
        go = st.form_submit_button("Login")
    if go:
        if hmac.compare_digest(entered.encode(), pw.encode()):
            st.session_state["admin_ok"] = True
            st.session_state["login_tries"] = 0
            cookies.set("aim_admin_auth", _admin_token(pw), max_age=30 * 86400)
            time.sleep(0.5)
            st.rerun()
        st.session_state["login_tries"] = st.session_state.get("login_tries", 0) + 1
        time.sleep(1.5)  # slows down guessing
        st.error("Wrong password.")
    st.stop()


admin_gate()


# ----------------------------------------------------------------------------
# Google Sheets connection
# ----------------------------------------------------------------------------
def _credentials():
    try:
        if "gcp_service_account" in st.secrets:
            return Credentials.from_service_account_info(
                dict(st.secrets["gcp_service_account"]), scopes=SCOPES
            )
    except Exception:
        pass  # no secrets file locally -> fall back to credentials.json
    return Credentials.from_service_account_file("credentials.json", scopes=SCOPES)


@st.cache_resource(show_spinner=False)
def get_spreadsheet(schema_version):
    client = gspread.authorize(_credentials())
    ss = client.open(SHEET_NAME)
    existing = {ws.title for ws in ss.worksheets()}
    for title, cols in COLUMNS.items():
        if title not in existing:
            ws = ss.add_worksheet(title=title, rows=1000, cols=len(cols))
            ws.append_row(cols)
        else:
            ws = ss.worksheet(title)
            if ws.col_count < len(cols):
                ws.add_cols(len(cols) - ws.col_count)
            header_row = ws.row_values(1)
            if not header_row:
                ws.append_row(cols)
            elif len(header_row) < len(cols):
                ws.update(range_name="A1", values=[cols])  # older sheet: add the new columns
    return ss


def get_ws(title):
    return get_spreadsheet(SCHEMA_VERSION).worksheet(title)


@st.cache_data(ttl=60, show_spinner=False)
def load_sheet(title: str) -> pd.DataFrame:
    values = get_ws(title).get_all_values()
    cols = COLUMNS[title]
    if len(values) <= 1:
        return pd.DataFrame(columns=cols)
    rows = [r + [""] * (len(cols) - len(r)) for r in values[1:]]
    df = pd.DataFrame([r[: len(cols)] for r in rows], columns=cols)
    return df[df.iloc[:, 0].str.strip() != ""].reset_index(drop=True)


try:
    get_spreadsheet(SCHEMA_VERSION)
except Exception as e:
    st.error(
        "Could not connect to Google Sheets. Check credentials / sheet sharing.\n\n"
        f"Details: {e}"
    )
    st.stop()


# ----------------------------------------------------------------------------
# Dynamic Finance Password (stored in plain text in Google Sheet -> Config)
# ----------------------------------------------------------------------------
def _default_finance_password() -> str:
    try:
        return str(st.secrets.get("finance_password", "")).strip()
    except Exception:
        return ""


def get_finance_password() -> str:
    """Checks Google Sheet 'Config' tab first, falls back to Streamlit Secrets."""
    cfg = load_sheet("Config")
    match = cfg[cfg["Key"].str.strip() == "finance_password"]
    if not match.empty and match.iloc[0]["Value"].strip():
        return match.iloc[0]["Value"].strip()
    return _default_finance_password()


def save_finance_password_to_sheet(new_pw: str):
    """Saves plain password directly into Google Sheet 'Config' worksheet."""
    clean_pw = new_pw.strip()
    ts = now().strftime("%Y-%m-%d %H:%M:%S")
    ws = get_ws("Config")
    vals = ws.col_values(1)
    target_row = next((i + 1 for i, v in enumerate(vals) if i > 0 and v.strip() == "finance_password"), None)
    if target_row:
        ws.update(range_name=f"B{target_row}:C{target_row}", values=[[clean_pw, ts]])
    else:
        ws.append_row(["finance_password", clean_pw, ts], value_input_option="RAW")
    st.cache_data.clear()


def finance_gate(section_name):
    pw = get_finance_password()
    if not pw:
        st.warning("Abhi tak Fees & Reports ka password set nahi hai. Neeche naya password set karein:")
        with st.form("init_fin_pw"):
            p1 = st.text_input("New Fees & Reports Password", type="password")
            p2 = st.text_input("Confirm Password", type="password")
            if st.form_submit_button("Set Password"):
                if len(p1.strip()) < 4:
                    st.error("Password kam se kam 4 characters ka hona chahiye.")
                elif p1 != p2:
                    st.error("Dono passwords match nahi kar rahe.")
                else:
                    save_finance_password_to_sheet(p1.strip())
                    st.session_state["finance_ok"] = True
                    flash("Fees & Reports password Google Sheet me save ho gaya!")
                    st.rerun()
        return False

    if st.session_state.get("finance_ok"):
        c1, c2 = st.columns([3, 1])
        c1.subheader(section_name)
        if c2.button("🔒 Lock", key=f"lock_fin_{section_name}"):
            st.session_state["finance_ok"] = False
            st.rerun()
        return True

    if st.session_state.get("fin_tries", 0) >= 5:
        st.error("Too many wrong attempts. Close this tab and try again later.")
        return False

    st.subheader(f"🔒 {section_name} - Restricted Access")
    st.caption("Is section ko dekhne ke liye Fees & Reports password dalein.")
    with st.form(f"fin_login_{section_name}"):
        entered = st.text_input("Fees & Reports Password", type="password")
        go = st.form_submit_button("Unlock")
    if go:
        if hmac.compare_digest(entered.encode(), pw.encode()):
            st.session_state["finance_ok"] = True
            st.session_state["fin_tries"] = 0
            st.rerun()
        else:
            st.session_state["fin_tries"] = st.session_state.get("fin_tries", 0) + 1
            time.sleep(1.5)
            st.error("Galat password.")
    return False


# ----------------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------------
def next_id(df, col, prefix):
    nums = [int(m.group(1)) for v in df[col] if (m := re.fullmatch(rf"{prefix}(\d+)", v.strip()))]
    return f"{prefix}{(max(nums) + 1 if nums else 1):03d}"


def valid_phone(p: str) -> bool:
    return bool(re.fullmatch(r"\d{10}", p))


def link_btn(label, href, cls, big=False):
    extra = " crm-big" if big else ""
    return (
        f'<a class="crm-btn {cls}{extra}" href="{html.escape(href, quote=True)}" '
        f'target="_blank" rel="noopener">{label}</a>'
    )


def sign(msg):
    return f"{msg}\n- {INSTITUTE}"


def tel(phone):
    return f"tel:+91{phone}"


def sms(phone, msg):
    return f"sms:+91{phone}?body={quote(sign(msg), safe='')}"


def wa(phone, msg):
    return f"https://wa.me/91{phone}?text={quote(sign(msg), safe='')}"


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


def flash(msg):
    st.session_state["flash"] = msg


def badge(status):
    if status == "Present":
        return '<span class="badge b-green">Present</span>'
    if status == "Absent":
        return '<span class="badge b-red">Absent</span>'
    return '<span class="badge b-grey">Not marked</span>'


# ---- PINs are stored as salted hashes, never as readable text ----------------
def new_pin_code():
    return str(secrets.randbelow(900000) + 100000)  # 6 digits, never starts with 0


def hash_pin(pin):
    salt = secrets.token_hex(8)
    dk = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), 120_000).hex()
    return f"{PIN_PREFIX}{salt}${dk}"


def is_hashed(v):
    return v.strip().startswith(PIN_PREFIX)


# ---- students -------------------------------------------------------------------
def is_active(df):
    return df["Status"].str.strip().str.lower() != "left"


def batch_list(df):
    in_data = {b.strip() for b in df["Batch"] if b.strip()}
    return [b for b in BATCHES if b in in_data] + sorted(in_data - set(BATCHES), key=str.lower)


def filter_batch(df, pick):
    return df if pick == "All batches" else df[df["Batch"].str.strip() == pick]


def filter_students(df, q):
    if not q.strip():
        return df
    q = q.strip().lower()
    mask = False
    for col in ("Name", "Batch", "Session", "Branch", "Student_ID", "Parent_Phone", "Student_Phone"):
        mask = mask | df[col].str.lower().str.contains(q, regex=False)
    return df[mask]


def sess(s):
    out = ""
    if s["Session"].strip():
        out += f" · Session: {html.escape(s['Session'].strip())}"
    if s["Branch"].strip():
        out += f" · {html.escape(s['Branch'].strip())}"
    return out


def page_limit(key, sig, step=20):
    """How many cards to draw (long lists make phones slow). Resets when filters change."""
    if st.session_state.get(key + "_sig") != sig:
        st.session_state[key + "_sig"] = sig
        st.session_state[key] = step
    return st.session_state.get(key, step)


def show_more(key, total, limit, step=20):
    if total > limit and st.button(f"Show more ({total - limit} more)", key=key + "_btn"):
        st.session_state[key] = limit + step
        st.rerun()


# ---- sheet writes: always find the row by ID, never by position ------------------
def find_rows(title, col_idx, value):
    """1-based sheet rows whose column `col_idx` equals `value`, searched live in the sheet."""
    vals = get_ws(title).col_values(col_idx)
    return [i + 1 for i, v in enumerate(vals) if i > 0 and v.strip() == str(value).strip()]


def update_cells(title, row, updates):
    cols = COLUMNS[title]
    get_ws(title).batch_update(
        [{"range": rowcol_to_a1(row, cols.index(k) + 1), "values": [[v]]} for k, v in updates.items()]
    )


def ensure_students_schema():
    ws = get_ws("Students")
    cols = COLUMNS["Students"]
    if ws.col_count < len(cols):
        ws.add_cols(len(cols) - ws.col_count)
    if len(ws.row_values(1)) < len(cols):
        ws.update(range_name="A1", values=[cols])


def update_student(sid, updates):
    ensure_students_schema()
    rows = find_rows("Students", 1, sid)
    if not rows:
        st.error("Student not found in the sheet. Refresh and try again.")
        return False
    update_cells("Students", rows[0], updates)
    st.cache_data.clear()
    return True


def pin_hash_for_phone(df, phone):
    """Siblings share one login: reuse the existing PIN of this parent phone if there is one."""
    ex = df.loc[(df["Parent_Phone"] == phone) & (df["Parent_PIN"].str.strip() != ""), "Parent_PIN"]
    if len(ex):
        return ex.iloc[0].strip(), None
    pin = new_pin_code()
    return hash_pin(pin), pin


# ---- fees -----------------------------------------------------------------------
def fee_summary(s, fees_df):
    total = num(s["Total_Fee"])
    rows = fees_df.loc[fees_df["Student_ID"] == s["Student_ID"], "Amount_Paid"]
    paid = float(sum(num(x) for x in rows))  # plain Python sum: safe even when there are no rows
    return total, paid, total - paid


def fee_message(name, total, paid, remaining, received=None, receipt=None):
    if received:
        rc = f" (Receipt No. {receipt})" if receipt else ""
        head = f"Hello, we received {money(received)} fee for your ward {name}{rc}. "
    else:
        head = f"Hello, fee update for your ward {name}. "
    if remaining > 0:
        tail = (
            f"Total fee: {money(total)}, Paid: {money(paid)}, Remaining: {money(remaining)}. "
            "Kindly pay the remaining amount at the earliest. Thank you."
        )
    else:
        tail = f"Total fee {money(total)} is fully paid. Thank you."
    return head + tail


# ---- marks / messages -------------------------------------------------------------
def marks_for(marks_df, sid):
    m = marks_df[marks_df["Student_ID"] == sid].copy()
    m["Marks_Obtained"] = pd.to_numeric(m["Marks_Obtained"], errors="coerce")
    m["Total_Marks"] = pd.to_numeric(m["Total_Marks"], errors="coerce")
    m = m.dropna(subset=["Marks_Obtained", "Total_Marks"])
    m = m[m["Total_Marks"] > 0]
    m["Percent"] = (m["Marks_Obtained"] / m["Total_Marks"] * 100).round(1)
    return m


def progress_message(name, m):
    if m.empty:
        return f"Hello, this is a progress update for {name}. No test has been recorded yet. Thank you."
    last = m.iloc[-1]
    return (
        f"Hello, this is a progress update for your ward {name}. "
        f"Latest test: {last['Test_Name']} ({last['Subject']}) - "
        f"{last['Marks_Obtained']:g}/{last['Total_Marks']:g} ({last['Percent']:g}%). "
        "Thank you for your support."
    )


def absent_message(name):
    return f"Hello, your ward {name} is ABSENT from class today ({today_display()})."


def parent_app_url():
    try:
        return str(st.secrets.get("parent_app_url", ""))
    except Exception:
        return ""


# ----------------------------------------------------------------------------
# Pages
# ----------------------------------------------------------------------------
def student_card(s, marks_df, today_status):
    sid, name = s["Student_ID"], s["Name"]
    left = s["Status"].strip().lower() == "left"
    m = marks_for(marks_df, sid)
    with st.container(border=True):
        tag = '<span class="badge b-amber">Left</span>' if left else badge(today_status.get(sid))
        st.markdown(
            f"**{html.escape(name)}** &nbsp; {tag}<br>"
            f"<span class='sub'>{sid} · Batch: {html.escape(s['Batch'])}{sess(s)}</span>",
            unsafe_allow_html=True,
        )
        if not m.empty:
            c1, c2 = st.columns(2)
            c1.metric("Overall %", f"{m['Marks_Obtained'].sum() / m['Total_Marks'].sum() * 100:.1f}%")
            c2.metric("Latest test", f"{m.iloc[-1]['Percent']:g}%")

        msg = progress_message(name, m)
        b1, b2 = st.columns(2)
        b1.markdown(link_btn("💬 SMS", sms(s["Parent_Phone"], msg), "crm-sms"), unsafe_allow_html=True)
        b2.markdown(link_btn("🟢 WhatsApp", wa(s["Parent_Phone"], msg), "crm-wa"), unsafe_allow_html=True)

        with st.expander("📞 Call"):
            st.markdown(
                link_btn("Call Parent", tel(s["Parent_Phone"]), "crm-call")
                + link_btn("Call Student", tel(s["Student_Phone"]), "crm-call"),
                unsafe_allow_html=True,
            )
        with st.expander("📊 Test history"):
            if m.empty:
                st.write("No tests recorded yet.")
            else:
                st.dataframe(
                    m[["Date", "Test_Name", "Subject", "Marks_Obtained", "Total_Marks", "Percent"]],
                    hide_index=True,
                )

        with st.expander("🔑 Parent app login"):
            stored = s["Parent_PIN"].strip()
            fresh = st.session_state.get("fresh_pins", {}).get(s["Parent_Phone"])
            shown_pin = fresh or (stored if stored and not is_hashed(stored) else None)
            if shown_pin:
                st.markdown(f"Mobile: **{s['Parent_Phone']}** · PIN: **{shown_pin}**")
                if fresh:
                    st.caption("This PIN is shown only now. It is stored securely and cannot be viewed later.")
                else:
                    st.caption("Old unsecured PIN. Open ⚙️ Settings → 'Secure old PINs' to protect it.")
            elif stored:
                st.write("PIN is set and stored securely. Reset it to send a new one.")
            else:
                st.write("PIN not set yet.")
            if st.button("Generate / reset PIN", key=f"pin_{sid}"):
                new_pin = new_pin_code()
                ensure_students_schema()
                for r in find_rows("Students", 5, s["Parent_Phone"]):  # same phone -> same PIN for siblings
                    update_cells("Students", r, {"Parent_PIN": hash_pin(new_pin)})
                st.session_state.setdefault("fresh_pins", {})[s["Parent_Phone"]] = new_pin
                st.cache_data.clear()
                flash(f"New PIN for {s['Parent_Phone']}: {new_pin}  (shown only now)")
                st.rerun()
            if shown_pin:
                url = parent_app_url()
                pmsg = (
                    f"Hello, you can now track {name}'s attendance, fees and progress in our parent app. "
                    + (f"Link: {url} " if url else "")
                    + f"Login with mobile number {s['Parent_Phone']} and PIN {shown_pin}."
                )
                st.markdown(
                    link_btn("🟢 Send login on WhatsApp", wa(s["Parent_Phone"], pmsg), "crm-wa"),
                    unsafe_allow_html=True,
                )

        with st.expander("✏️ Edit batch / session / branch / status"):
            cur_b = s["Batch"].strip()
            opts = BATCHES + ([cur_b] if cur_b and cur_b not in BATCHES else [])
            new_b = st.selectbox("Batch", opts, index=opts.index(cur_b) if cur_b in opts else 0, key=f"eb_{sid}")
            new_s = st.text_input("Session", value=s["Session"].strip(), placeholder="2026-2028", key=f"es_{sid}")
            cur_br = s["Branch"].strip()
            br_opts = ["Not set"] + BRANCHES + ([cur_br] if cur_br and cur_br not in BRANCHES else [])
            new_br = st.selectbox("Branch", br_opts, index=br_opts.index(cur_br) if cur_br in br_opts else 0, key=f"ebr_{sid}")
            st_opts = ["Active", "Left"]
            new_st = st.selectbox("Status", st_opts, index=1 if left else 0, key=f"est_{sid}")
            if st.button("Save changes", key=f"sv_{sid}"):
                if update_student(
                    sid,
                    {"Batch": new_b, "Session": new_s.strip(), "Status": new_st,
                     "Branch": "" if new_br == "Not set" else new_br},
                ):
                    flash(f"Updated {name}.")
                    st.rerun()


def page_students():
    marks_df, att = load_sheet("Marks"), load_sheet("Attendance")
    today_status = dict(zip(att.loc[att["Date"] == today_iso(), "Student_ID"], att.loc[att["Date"] == today_iso(), "Status"]))
    bsel = st.selectbox("📚 Batch", ["All batches"] + batch_list(students), key="stu_batch")
    brsel = st.selectbox("🏢 Branch", ["All branches"] + BRANCHES, key="stu_branch")
    q = st.text_input("🔍 Search name / phone / session", key="search_students", placeholder="e.g. Rahul, 98765, 2026-2028")
    show_left = st.toggle("Show students who left", key="stu_left")
    base = filter_batch(students, bsel)
    if brsel != "All branches":
        base = base[base["Branch"].str.strip() == brsel]
    if not show_left:
        base = base[is_active(base)]
    shown = filter_students(base, q)
    st.caption(f"{len(shown)} students")
    if students.empty:
        st.info("No students yet. Add one from the ➕ Add page.")
    limit = page_limit("stu_limit", (bsel, brsel, q, show_left))
    for _, s in shown.head(limit).iterrows():
        student_card(s, marks_df, today_status)
    show_more("stu_limit", len(shown), limit)


def save_attendance(rows):
    """rows: [(student_id, name, status)] -> one read + at most two writes for the whole batch."""
    ws = get_ws("Attendance")
    today = today_iso()
    existing = {}
    for i, r in enumerate(ws.get_all_values()[1:], start=2):
        if len(r) >= 2 and r[0] == today:
            existing[r[1]] = i
    updates, new = [], []
    for sid, name, status in rows:
        if sid in existing:
            updates.append({"range": f"D{existing[sid]}", "values": [[status]]})
        else:
            new.append([today, sid, name, status])
    if updates:
        ws.batch_update(updates)
    if new:
        ws.append_rows(new, value_input_option="RAW")
    st.cache_data.clear()


def page_attendance():
    st.subheader(f"Attendance · {today_display()}")
    active = students[is_active(students)]
    if active.empty:
        st.info("No students yet.")
        return
    placeholder = "— Select batch —"
    pick = st.selectbox("📚 Select batch", [placeholder] + batch_list(active), key="att_batch")
    if pick == placeholder:
        st.info("Batch chuno, phir poori class ki attendance ek saath save karo.")
        return
    bs = active[active["Batch"].str.strip() == pick]
    att = load_sheet("Attendance")
    today_status = dict(zip(att.loc[att["Date"] == today_iso(), "Student_ID"], att.loc[att["Date"] == today_iso(), "Status"]))

    st.caption("Sab bacche Present se shuru hote hain. Sirf Absent walon ko Absent karo, phir Save dabao.")
    with st.form(f"att_form_{pick}_{today_iso()}"):
        choices = {}
        for i, (_, s) in enumerate(bs.iterrows(), start=1):
            sid = s["Student_ID"]
            default = 1 if today_status.get(sid) == "Absent" else 0
            choices[sid] = (
                s["Name"],
                st.radio(f"{i}. {s['Name']}", ["Present", "Absent"], index=default, horizontal=True,
                         key=f"att_{today_iso()}_{sid}"),
            )
        save = st.form_submit_button("💾 Save attendance")
    if save:
        save_attendance([(sid, n, status) for sid, (n, status) in choices.items()])
        p = sum(1 for _, (_, st_) in choices.items() if st_ == "Present")
        flash(f"Attendance saved for {pick}: {p} present, {len(choices) - p} absent.")
        st.rerun()

    n_p = sum(today_status.get(i) == "Present" for i in bs["Student_ID"])
    n_a = sum(today_status.get(i) == "Absent" for i in bs["Student_ID"])
    st.caption(f"Saved today: ✅ {n_p} Present · ❌ {n_a} Absent · ⏳ {len(bs) - n_p - n_a} Not saved yet")

    absent = bs[[today_status.get(i) == "Absent" for i in bs["Student_ID"]]]
    if not absent.empty:
        st.markdown('<div class="alert-box"><b>🚨 Absent today: parents ko batao</b></div>', unsafe_allow_html=True)
        for _, s in absent.iterrows():
            msg = absent_message(s["Name"])
            st.markdown(f"**{html.escape(s['Name'])}**")
            w, sm = st.columns(2)
            w.markdown(link_btn("🟢 WhatsApp", wa(s["Parent_Phone"], msg), "crm-wa"), unsafe_allow_html=True)
            sm.markdown(link_btn("💬 SMS", sms(s["Parent_Phone"], msg), "crm-sms"), unsafe_allow_html=True)


def page_marks():
    st.subheader("Test marks (poori batch ek saath)")
    active = students[is_active(students)]
    if active.empty:
        st.info("Add a student first.")
        return
    placeholder = "— Select batch —"
    pick = st.selectbox("📚 Select batch", [placeholder] + batch_list(active), key="marks_batch")
    if pick == placeholder:
        st.info("Batch chuno, phir us batch ke sab bacchon ke marks ek saath daalo.")
        return
    bs = active[active["Batch"].str.strip() == pick]
    with st.form("marks_form", clear_on_submit=True):
        test_name = st.text_input("Test name / Week", placeholder="Week 1 Test")
        subject = st.text_input("Subject", placeholder="Maths")
        c1, c2 = st.columns(2)
        total = c1.number_input("Total marks", min_value=0.0, value=100.0, step=1.0, format="%.1f")
        test_date = c2.date_input("Test date", value=now().date())
        st.caption("Jo bacha absent tha uska box khali chhod do.")
        entries = {}
        for i, (_, s) in enumerate(bs.iterrows(), start=1):
            entries[s["Student_ID"]] = (
                s["Name"],
                st.number_input(f"{i}. {s['Name']}", min_value=0.0, value=None, step=0.5, format="%g",
                                key=f"mk_{s['Student_ID']}"),
            )
        submitted = st.form_submit_button("💾 Save all marks")
    if submitted:
        given = {sid: (n, v) for sid, (n, v) in entries.items() if v is not None}
        if not test_name.strip() or not subject.strip():
            st.error("Test name and subject are required.")
        elif total <= 0:
            st.error("Total marks must be greater than 0.")
        elif not given:
            st.error("Kisi bacche ke marks nahi daale.")
        elif any(v > total for _, v in given.values()):
            bad = ", ".join(n for n, v in given.values() if v > total)
            st.error(f"Marks total se zyada hain: {bad}")
        else:
            old = load_sheet("Marks")
            done = set(
                zip(
                    old["Student_ID"],
                    old["Test_Name"].str.strip().str.lower(),
                    old["Subject"].str.strip().str.lower(),
                )
            )
            tn, sb = test_name.strip(), subject.strip()
            rows, skipped = [], []
            for sid, (n, v) in given.items():
                if (sid, tn.lower(), sb.lower()) in done:
                    skipped.append(n)
                else:
                    rows.append([test_date.strftime("%Y-%m-%d"), sid, n, tn, sb, v, total])
            if rows:
                get_ws("Marks").append_rows(rows, value_input_option="RAW")
                st.cache_data.clear()
            msg = f"Saved marks for {len(rows)} students ({tn} · {sb})."
            if skipped:
                msg += f" Already entered, skipped: {', '.join(skipped)}."
            flash(msg)
            st.rerun()


def page_fees():
    if not finance_gate("Fees"):
        return
    if students.empty:
        st.info("Add a student first.")
        return
    fees_df = load_sheet("Fees")
    active = students[is_active(students)]
    by_id = students.set_index("Student_ID", drop=False)

    bp = st.selectbox("📚 Select batch", ["All batches"] + batch_list(active), key="fees_batch")
    qp = st.text_input("🔍 Search name (optional)", key="search_pay")
    base_f = filter_batch(active, bp)
    pool = filter_students(base_f, qp)
    if pool.empty:
        st.warning("No match found, showing this batch's students.")
        pool = base_f
    lookup_f = {f"{r.Name} ({r.Student_ID})": r.Student_ID for r in pool.itertuples()}
    if not lookup_f:
        st.info("No students in this batch.")
        return

    with st.form("fee_form", clear_on_submit=True):
        choice = st.selectbox("Student", list(lookup_f.keys()))
        amount = st.number_input("Amount paid now (₹)", min_value=0.0, value=0.0, step=100.0, format="%.0f")
        receipt = st.text_input("Receipt number", placeholder="e.g. 1042")
        collected_by = st.text_input(
            "Collected by (staff name)", value=st.session_state.get("collector", ""), placeholder="Staff name"
        )
        note = st.text_input("Note (optional)", placeholder="Cash / UPI / Installment 1")
        pay_btn = st.form_submit_button("Add payment")
    if pay_btn:
        sid = lookup_f[choice]
        row = by_id.loc[sid]
        total, paid, rem = fee_summary(row, fees_df)
        if amount <= 0:
            st.error("Enter an amount greater than 0.")
        elif total <= 0:
            st.error("Set this student's total fee first (see below).")
        elif amount > rem:
            st.error(f"Amount is more than the remaining {money(rem)}.")
        elif receipt.strip() and (fees_df["Receipt_No"].str.strip().str.lower() == receipt.strip().lower()).any():
            st.error(f"Receipt number {receipt.strip()} is already used. Please check.")
        else:
            get_ws("Fees").append_row(
                [today_iso(), sid, row["Name"], amount, note.strip(), receipt.strip(), collected_by.strip()],
                value_input_option="RAW",
            )
            st.cache_data.clear()
            st.session_state["collector"] = collected_by.strip()
            st.session_state["last_fee"] = {
                "sid": sid, "amount": amount, "receipt": receipt.strip(), "by": collected_by.strip()
            }
            st.rerun()

    last = st.session_state.get("last_fee")
    if last and last["sid"] in by_id.index:
        row = by_id.loc[last["sid"]]
        total, paid, rem = fee_summary(row, fees_df)
        msg = fee_message(row["Name"], total, paid, rem, received=last["amount"], receipt=last.get("receipt"))
        extra = (f" · Receipt {last['receipt']}" if last.get("receipt") else "") + (
            f" · Collected by {last['by']}" if last.get("by") else ""
        )
        st.success(f"{money(last['amount'])} added for {row['Name']}. Remaining: {money(rem)}{extra}")
        c1, c2 = st.columns(2)
        c1.markdown(link_btn("💬 Send SMS", sms(row["Parent_Phone"], msg), "crm-sms", big=True), unsafe_allow_html=True)
        c2.markdown(link_btn("🟢 WhatsApp", wa(row["Parent_Phone"], msg), "crm-wa", big=True), unsafe_allow_html=True)

    with st.expander("✏️ Set / update total fee"):
        pick = st.selectbox("Student", list(lookup_f.keys()), key="tf_pick")
        new_total = st.number_input("Total fee (₹)", min_value=0.0, value=0.0, step=500.0, format="%.0f", key="tf_val")
        if st.button("Save total fee"):
            if update_student(lookup_f[pick], {"Total_Fee": float(new_total)}):
                flash("Total fee updated.")
                st.rerun()

    st.markdown("#### Fee status")
    qf = st.text_input("🔍 Search by name or batch", key="search_fees")
    status_pool = filter_students(filter_batch(students, bp), qf)
    limit = page_limit("fee_limit", (bp, qf))
    for _, s in status_pool.head(limit).iterrows():
        total, paid, rem = fee_summary(s, fees_df)
        with st.container(border=True):
            left = s["Status"].strip().lower() == "left"
            if total <= 0:
                st.markdown(f"**{html.escape(s['Name'])}** · <span class='sub'>fee not set</span>", unsafe_allow_html=True)
                continue
            tag = '<span class="badge b-green">Paid</span>' if rem <= 0 else '<span class="badge b-red">Due</span>'
            if left:
                tag += ' <span class="badge b-amber">Left</span>'
            st.markdown(
                f"**{html.escape(s['Name'])}** &nbsp; {tag}<br>"
                f"<span class='sub'>Total {money(total)} · Paid {money(paid)} · Remaining {money(max(rem, 0))}</span>",
                unsafe_allow_html=True,
            )
            fmsg = fee_message(s["Name"], total, paid, rem)
            a, b = st.columns(2)
            a.markdown(link_btn("💬 Remaining SMS", sms(s["Parent_Phone"], fmsg), "crm-sms"), unsafe_allow_html=True)
            b.markdown(link_btn("🟢 WhatsApp", wa(s["Parent_Phone"], fmsg), "crm-wa"), unsafe_allow_html=True)
            with st.expander("🧾 Payments"):
                ph = fees_df[fees_df["Student_ID"] == s["Student_ID"]][
                    ["Date", "Amount_Paid", "Receipt_No", "Collected_By", "Note"]
                ]
                if ph.empty:
                    st.write("No payments yet.")
                else:
                    st.dataframe(ph, hide_index=True)
    show_more("fee_limit", len(status_pool), limit)


def _parse_date(v, default=None):
    try:
        return date.fromisoformat(str(v).strip())
    except ValueError:
        return default


def page_enquiries():
    st.subheader("Enquiries (naye leads)")
    enq = load_sheet("Enquiries")
    today = now().date()

    with st.expander("➕ New enquiry", expanded=enq.empty):
        with st.form("enq_form", clear_on_submit=True):
            n = st.text_input("Name")
            ph = st.text_input("Phone (10 digits)", max_chars=10)
            cls = st.selectbox("Interested in", BATCHES)
            src = st.selectbox("Source", SOURCES)
            fu = st.date_input("Follow-up date", value=today + timedelta(days=2))
            notes = st.text_area("Notes", height=80, placeholder="Demo class, fees discussed, etc.")
            ok = st.form_submit_button("Save enquiry")
        if ok:
            if not n.strip():
                st.error("Name is required.")
            elif not valid_phone(ph.strip()):
                st.error("Phone must be exactly 10 digits.")
            elif ((enq["Phone"].str.strip() == ph.strip()) & enq["Status"].isin(ENQ_OPEN)).any():
                st.error("This phone number already has an open enquiry.")
            else:
                fresh = load_sheet("Enquiries")
                get_ws("Enquiries").append_row(
                    [next_id(fresh, "Enquiry_ID", "ENQ"), today_iso(), n.strip(), ph.strip(), cls, src,
                     "New", fu.strftime("%Y-%m-%d"), notes.strip()],
                    value_input_option="RAW",
                )
                st.cache_data.clear()
                flash(f"Enquiry saved for {n.strip()}.")
                st.rerun()

    if enq.empty:
        st.info("No enquiries yet.")
        return
    fdate = enq["Follow_Up_Date"].map(lambda v: _parse_date(v, date.max))
    due = enq[enq["Status"].isin(ENQ_OPEN) & (fdate <= today)]
    st.metric("⏰ Follow-ups due (today / overdue)", len(due))

    pick = st.selectbox("Show", ["Open"] + ENQ_STATUS + ["All"], key="enq_pick")
    q = st.text_input("🔍 Search name / phone", key="enq_search")
    view = enq.copy()
    view["_fu"] = fdate
    if pick == "Open":
        view = view[view["Status"].isin(ENQ_OPEN)]
    elif pick != "All":
        view = view[view["Status"] == pick]
    if q.strip():
        ql = q.strip().lower()
        view = view[view["Name"].str.lower().str.contains(ql, regex=False) | view["Phone"].str.contains(ql, regex=False)]
    view = view.sort_values("_fu", kind="stable")
    st.caption(f"{len(view)} enquiries")
    limit = page_limit("enq_limit", (pick, q))
    for _, e in view.head(limit).iterrows():
        eid = e["Enquiry_ID"]
        overdue = e["Status"] in ENQ_OPEN and e["_fu"] <= today
        with st.container(border=True):
            tag = '<span class="badge b-red">Follow-up due</span>' if overdue else f'<span class="badge b-grey">{html.escape(e["Status"])}</span>'
            st.markdown(
                f"**{html.escape(e['Name'])}** &nbsp; {tag}<br>"
                f"<span class='sub'>{eid} · {html.escape(e['Class_Interested'])} · {html.escape(e['Source'])} · "
                f"Follow-up: {html.escape(e['Follow_Up_Date'])}</span>",
                unsafe_allow_html=True,
            )
            if e["Notes"].strip():
                st.caption(e["Notes"])
            greet = (
                f"Hello {e['Name']}, thank you for your interest in {INSTITUTE} ({e['Class_Interested']}). "
                "Please let us know a convenient time to visit or for a demo class."
            )
            c1, c2, c3 = st.columns(3)
            c1.markdown(link_btn("📞 Call", tel(e["Phone"]), "crm-call"), unsafe_allow_html=True)
            c2.markdown(link_btn("🟢 WA", wa(e["Phone"], greet), "crm-wa"), unsafe_allow_html=True)
            c3.markdown(link_btn("💬 SMS", sms(e["Phone"], greet), "crm-sms"), unsafe_allow_html=True)
            with st.expander("Update status / follow-up"):
                st_i = ENQ_STATUS.index(e["Status"]) if e["Status"] in ENQ_STATUS else 0
                new_status = st.selectbox("Status", ENQ_STATUS, index=st_i, key=f"es_{eid}")
                new_fu = st.date_input("Next follow-up", value=_parse_date(e["Follow_Up_Date"], today), key=f"ef_{eid}")
                new_notes = st.text_area("Notes", value=e["Notes"], height=80, key=f"en_{eid}")
                if st.button("Save", key=f"esv_{eid}"):
                    rows = find_rows("Enquiries", 1, eid)
                    if rows:
                        update_cells(
                            "Enquiries", rows[0],
                            {"Status": new_status, "Follow_Up_Date": new_fu.strftime("%Y-%m-%d"), "Notes": new_notes.strip()},
                        )
                        st.cache_data.clear()
                        flash(f"Updated enquiry for {e['Name']}." + (" Ab ➕ Add page se admission kar do." if new_status == "Joined" else ""))
                        st.rerun()
    show_more("enq_limit", len(view), limit)


def page_notices():
    st.subheader("Notices & Schedule (parents ko dikhenge)")
    notices = load_sheet("Notices")
    with st.form("notice_form", clear_on_submit=True):
        ntype = st.selectbox("Type", NOTICE_TYPES)
        title = st.text_input("Title", placeholder="e.g. Week 5 Test - Physics Ch 1-3")
        msg = st.text_area("Message", height=100, placeholder="Syllabus, date, time, instructions...")
        target = st.selectbox("For", ["All batches"] + BATCHES)
        valid = st.date_input("Show until (optional)", value=None)
        ok = st.form_submit_button("Publish notice")
    if ok:
        if not title.strip():
            st.error("Title is required.")
        else:
            get_ws("Notices").append_row(
                [next_id(notices, "Notice_ID", "NTC"), today_iso(), title.strip(), msg.strip(), target, ntype,
                 valid.strftime("%Y-%m-%d") if valid else ""],
                value_input_option="RAW",
            )
            st.cache_data.clear()
            flash(f"Notice published for {target}.")
            st.rerun()

    if notices.empty:
        st.info("No notices yet.")
        return
    view = notices.iloc[::-1]
    st.caption(f"{len(view)} notices (newest first)")
    limit = page_limit("ntc_limit", len(view))
    for _, n in view.head(limit).iterrows():
        nid = n["Notice_ID"]
        with st.container(border=True):
            until = f" · until {html.escape(n['Valid_Till'])}" if n["Valid_Till"].strip() else ""
            st.markdown(
                f"**{html.escape(n['Title'])}**<br><span class='sub'>{html.escape(n['Type'])} · "
                f"{html.escape(n['Batch'])} · {html.escape(n['Date'])}{until}</span>",
                unsafe_allow_html=True,
            )
            if n["Message"].strip():
                st.write(n["Message"])
            if st.button("🗑️ Remove", key=f"ntc_rm_{nid}"):
                rows = find_rows("Notices", 1, nid)
                if rows:
                    get_ws("Notices").delete_rows(rows[0])
                    st.cache_data.clear()
                    flash("Notice removed.")
                    st.rerun()
    show_more("ntc_limit", len(view), limit)


def page_reports():
    if not finance_gate("Reports"):
        return
    fees_df, att = load_sheet("Fees"), load_sheet("Attendance")
    if students.empty:
        st.info("No students yet.")
        return

    # ---------------- fees ----------------
    st.markdown("### 💰 Fees")
    paid_map = fees_df.assign(_a=numcol(fees_df["Amount_Paid"])).groupby("Student_ID")["_a"].sum()
    f = students.copy()
    f["Total"] = numcol(f["Total_Fee"])
    f["Paid"] = f["Student_ID"].map(paid_map).fillna(0.0)
    f["Pending"] = (f["Total"] - f["Paid"]).clip(lower=0)
    act = f[is_active(f)]
    left = f[~is_active(f)]
    c1, c2, c3 = st.columns(3)
    c1.metric("Total fee", money(act["Total"].sum()))
    c2.metric("Collected", money(act["Paid"].sum()))
    c3.metric("Pending", money(act["Pending"].sum()))
    if left["Pending"].sum() > 0:
        st.caption(f"Pending from students who left: {money(left['Pending'].sum())}")

    pay = fees_df.copy()
    pay["_d"] = pd.to_datetime(pay["Date"], errors="coerce")
    pay["_a"] = numcol(pay["Amount_Paid"])
    today_ts = pd.Timestamp(now().date())
    c1, c2 = st.columns(2)
    c1.metric("Collected today", money(pay.loc[pay["_d"] == today_ts, "_a"].sum()))
    c2.metric("Collected this month", money(pay.loc[(pay["_d"].dt.year == today_ts.year) & (pay["_d"].dt.month == today_ts.month), "_a"].sum()))

    by_batch = (
        act.assign(Batch=act["Batch"].str.strip())
        .groupby("Batch")
        .agg(Students=("Student_ID", "count"), Total=("Total", "sum"), Collected=("Paid", "sum"), Pending=("Pending", "sum"))
        .reset_index()
    )
    st.markdown("**Batch-wise**")
    st.dataframe(by_batch, hide_index=True)
    if not by_batch.empty:
        st.bar_chart(by_batch.set_index("Batch")["Pending"], height=220)

    month_pay = pay[(pay["_d"].dt.year == today_ts.year) & (pay["_d"].dt.month == today_ts.month)]
    if not month_pay.empty:
        st.markdown("**Collected by staff (this month)**")
        who = month_pay.assign(Staff=month_pay["Collected_By"].str.strip().replace("", "(not entered)")).groupby("Staff")["_a"].agg(["count", "sum"]).reset_index()
        who.columns = ["Staff", "Payments", "Amount"]
        st.dataframe(who, hide_index=True)

    pend = act[act["Pending"] > 0].sort_values("Pending", ascending=False)[["Name", "Batch", "Parent_Phone", "Total", "Paid", "Pending"]]
    st.markdown(f"**Pending fee list ({len(pend)})**")
    st.dataframe(pend.head(50), hide_index=True)
    if not pend.empty:
        st.download_button("⬇️ Download pending list (CSV)", pend.to_csv(index=False).encode("utf-8"),
                           file_name=f"pending_fees_{today_iso()}.csv", mime="text/csv")

    # ---------------- attendance ----------------
    st.markdown("### 📅 Attendance")
    period = st.selectbox("Period", ["Last 7 days", "Last 30 days", "All time"], index=1, key="rep_period")
    a = att.copy()
    a["_d"] = pd.to_datetime(a["Date"], errors="coerce")
    a = a.dropna(subset=["_d"])
    if period != "All time":
        days = 7 if period == "Last 7 days" else 30
        a = a[a["_d"] >= today_ts - pd.Timedelta(days=days)]
    small = act[["Student_ID", "Name", "Batch"]].assign(Batch=lambda d: d["Batch"].str.strip())
    a = a.drop(columns=["Student_Name"]).merge(small, on="Student_ID", how="inner")
    if a.empty:
        st.info("No attendance in this period.")
    else:
        a["_p"] = (a["Status"] == "Present").astype(int)
        per_batch = a.groupby("Batch").agg(Records=("_p", "count"), Present=("_p", "sum")).reset_index()
        per_batch["Attendance %"] = (per_batch["Present"] / per_batch["Records"] * 100).round(1)
        st.markdown("**Average attendance by batch**")
        st.dataframe(per_batch, hide_index=True)
        st.bar_chart(per_batch.set_index("Batch")["Attendance %"], height=220)
        per_stu = a.groupby(["Name", "Batch"]).agg(Records=("_p", "count"), Present=("_p", "sum")).reset_index()
        per_stu["Attendance %"] = (per_stu["Present"] / per_stu["Records"] * 100).round(1)
        low = per_stu[(per_stu["Records"] >= 3) & (per_stu["Attendance %"] < 75)].sort_values("Attendance %")
        st.markdown(f"**Low attendance (below 75%): {len(low)}**")
        st.dataframe(low, hide_index=True)

    td = att[att["Date"] == today_iso()].merge(small, on="Student_ID", how="inner")
    if not td.empty:
        snap = td.groupby("Batch")["Status"].value_counts().unstack(fill_value=0).reset_index()
        st.markdown("**Today so far**")
        st.dataframe(snap, hide_index=True)


def page_add():
    st.subheader("New student")
    with st.form("student_form", clear_on_submit=True):
        name = st.text_input("Name")
        batch = st.selectbox("Batch", BATCHES)
        branch = st.selectbox("Branch", BRANCHES)
        session_pick = st.selectbox("Session", SESSIONS)
        session_custom = st.text_input("Other session (optional)", placeholder="e.g. 2028-2030")
        sp = st.text_input("Student phone (10 digits)", max_chars=10)
        pp = st.text_input("Parent phone (10 digits)", max_chars=10)
        tf = st.number_input("Total fee (₹)", min_value=0.0, value=0.0, step=500.0, format="%.0f")
        paid_now = st.number_input("Fee paid at admission (₹, optional)", min_value=0.0, value=0.0, step=100.0, format="%.0f")
        adm_receipt = st.text_input("Receipt number (if fee paid)", placeholder="e.g. 1042")
        adm_by = st.text_input(
            "Collected by (staff name)", value=st.session_state.get("collector", ""), placeholder="Staff name"
        )
        ok = st.form_submit_button("Add student")
    if not ok:
        return
    fresh = load_sheet("Students")
    fees_df = load_sheet("Fees")
    dup = fresh[
        (fresh["Name"].str.strip().str.lower() == name.strip().lower()) & (fresh["Parent_Phone"].str.strip() == pp.strip())
    ]
    if not name.strip():
        st.error("Name is required.")
    elif not dup.empty:
        st.error(f"{name.strip()} with this parent phone already exists ({dup.iloc[0]['Student_ID']}).")
    elif paid_now > tf:
        st.error("Paid amount cannot be more than the total fee.")
    elif paid_now > 0 and adm_receipt.strip() and (
        fees_df["Receipt_No"].str.strip().str.lower() == adm_receipt.strip().lower()
    ).any():
        st.error(f"Receipt number {adm_receipt.strip()} is already used. Please check.")
    elif not valid_phone(sp.strip()) or not valid_phone(pp.strip()):
        st.error("Both phone numbers must be exactly 10 digits.")
    else:
        new_id = next_id(fresh, "Student_ID", "STU")
        pin_stored, pin_plain = pin_hash_for_phone(fresh, pp.strip())
        session = session_custom.strip() or session_pick
        ensure_students_schema()
        get_ws("Students").append_row(
            [new_id, name.strip(), batch.strip(), sp.strip(), pp.strip(),
             now().strftime("%Y-%m-%d %H:%M:%S"), tf, pin_stored, session, "Active", branch],
            value_input_option="RAW",
        )
        if paid_now > 0:
            get_ws("Fees").append_row(
                [today_iso(), new_id, name.strip(), paid_now, "At admission", adm_receipt.strip(), adm_by.strip()],
                value_input_option="RAW",
            )
        st.session_state["collector"] = adm_by.strip()
        if pin_plain:
            st.session_state.setdefault("fresh_pins", {})[pp.strip()] = pin_plain
        st.cache_data.clear()
        flash(
            f"Added {name.strip()} as {new_id}. "
            + (f"Parent PIN: {pin_plain} (shown only now)" if pin_plain else "Parent already has a login (same PIN as sibling).")
        )
        st.rerun()


def page_settings():
    st.subheader("Settings")

    st.markdown("**🔑 Change Fees & Reports Password**")
    cur_saved = get_finance_password()
    with st.form("change_fin_pw_form", clear_on_submit=True):
        cur_pw = st.text_input("Current password", type="password") if cur_saved else ""
        new_pw = st.text_input("New password", type="password")
        cnf_pw = st.text_input("Confirm new password", type="password")
        save_pw = st.form_submit_button("Update Password")
    if save_pw:
        if cur_saved and not hmac.compare_digest(cur_pw.encode(), cur_saved.encode()):
            st.error("Current password galat hai.")
        elif len(new_pw.strip()) < 4:
            st.error("Naya password kam se kam 4 characters ka rakhein.")
        elif new_pw != cnf_pw:
            st.error("Naya password aur confirm password match nahi kar rahe.")
        else:
            save_finance_password_to_sheet(new_pw.strip())
            st.session_state["finance_ok"] = False
            flash("Password update ho gaya! Ab naye password se Fees & Reports unlock karein.")
            st.rerun()

    st.markdown("---")
    st.markdown("**🔒 Secure old PINs**")
    plain = students[(students["Parent_PIN"].str.strip() != "") & (~students["Parent_PIN"].map(is_hashed))]
    phones = sorted(set(plain["Parent_Phone"]))
    st.write(f"{len(phones)} parent PIN(s) are still stored as readable text.")
    if phones and st.button("Secure old PINs now"):
        ensure_students_schema()
        for ph in phones:
            pin = plain.loc[plain["Parent_Phone"] == ph, "Parent_PIN"].iloc[0].strip()
            h = hash_pin(pin)
            for r in find_rows("Students", 5, ph):
                update_cells("Students", r, {"Parent_PIN": h})
        st.cache_data.clear()
        flash("Old PINs are now stored securely. Parents can keep using the same PIN.")
        st.rerun()

    st.markdown("**🔄 Refresh data**")
    st.caption("Data is cached for 60 seconds. Use this if you edited the Google Sheet by hand.")
    if st.button("Refresh now"):
        st.cache_data.clear()
        st.rerun()
    st.caption(f"App version: {APP_VERSION}")


# ----------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------
top, out = st.columns([4, 1])
with top:
    header("Student & Parent CRM")
if out.button("Logout"):
    cookies.remove("aim_admin_auth")
    st.session_state.clear()
    time.sleep(0.5)
    st.rerun()

if "flash" in st.session_state:
    st.success(st.session_state.pop("flash"))

students = load_sheet("Students")
students = students.sort_values("Name", key=lambda c: c.str.lower(), kind="stable")

PAGES = [
    "👥 Students", "✅ Attendance", "📝 Marks", "💰 Fees", "📞 Enquiries",
    "📢 Notices", "📊 Reports", "➕ Add", "⚙️ Settings",
]
page = st.radio("Menu", PAGES, horizontal=True, key="page", label_visibility="collapsed")

{
    PAGES[0]: page_students,
    PAGES[1]: page_attendance,
    PAGES[2]: page_marks,
    PAGES[3]: page_fees,
    PAGES[4]: page_enquiries,
    PAGES[5]: page_notices,
    PAGES[6]: page_reports,
    PAGES[7]: page_add,
    PAGES[8]: page_settings,
}[page]()

st.caption(f"App version: {APP_VERSION}")
