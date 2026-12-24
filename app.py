import base64
import hashlib
import hmac
import html
import io
import json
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
from google import genai
from google.cloud import storage
from google.genai import types
from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseUpload
from gspread.utils import rowcol_to_a1
from PIL import Image
import extra_streamlit_components as stx

# ----------------------------------------------------------------------------
# Config
# ----------------------------------------------------------------------------
INSTITUTE = "AIM IIT MEDICAL"
SCHEMA_VERSION = 10  # bumped for AnswerSheets tab
APP_VERSION = "2026-12-24 · v15 (camera-upload + auto-compress + gcs)"
SHEET_NAME = "Student_CRM_DB"
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/devstorage.read_write",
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
    "Enquiries": [
        "Enquiry_ID", "Date", "Name", "Phone", "Class_Interested", "Source",
        "Status", "Follow_Up_Date", "Notes",
    ],
    "Config": ["Key", "Value"],
    "AnswerSheets": [
        "Sheet_ID", "Date", "Student_ID", "Student_Name", "Test_Name", "Subject",
        "Marks_Obtained", "Total_Marks", "Feedback", "Question_JSON", "Photo_URLs",
    ],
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
TZ = ZoneInfo("Asia/Kolkata")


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
            return Image.open(LOGO)
        except Exception:
            pass
    return "🎓"


st.set_page_config(page_title=f"{INSTITUTE} - Student CRM", page_icon=_page_icon(), layout="centered")

st.markdown(
    """
<style>
.block-container {padding: 4.2rem 0.8rem 3rem 0.8rem; max-width: 720px;}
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
# Admin login (8-hour cookie session)
# ----------------------------------------------------------------------------
cookie_manager = stx.CookieManager(key="aim_crm_cookies")


def _admin_password():
    try:
        return str(st.secrets.get("admin_password", ""))
    except Exception:
        return ""


def _admin_cookie_token(pw: str) -> str:
    return hmac.new(pw.encode(), b"aim_crm_admin_session", hashlib.sha256).hexdigest()


def admin_gate():
    if st.session_state.get("admin_ok"):
        return

    pw = _admin_password()
    if pw:
        saved_token = cookie_manager.get("aim_admin_session")
        if saved_token and hmac.compare_digest(str(saved_token), _admin_cookie_token(pw)):
            st.session_state["admin_ok"] = True
            return

    header("Admin login")
    if not pw:
        st.error(
            "Admin password is not set. Add this line in Secrets:\n\nadmin_password = \"your-strong-password\""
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
            cookie_manager.set(
                "aim_admin_session",
                _admin_cookie_token(pw),
                expires_at=datetime.now() + timedelta(hours=8),
            )
            st.rerun()
        st.session_state["login_tries"] = st.session_state.get("login_tries", 0) + 1
        time.sleep(1.5)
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
        pass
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
            if title == "Config":
                ws.append_row(["finance_password", "1234"], value_input_option="RAW")
        else:
            ws = ss.worksheet(title)
            if ws.col_count < len(cols):
                ws.add_cols(len(cols) - ws.col_count)
            header_row = ws.row_values(1)
            if not header_row:
                ws.append_row(cols)
            elif len(header_row) < len(cols):
                ws.update(range_name="A1", values=[cols])
    return ss


def get_ws(title):
    return get_spreadsheet(SCHEMA_VERSION).worksheet(title)


@st.cache_data(ttl=300, show_spinner=False)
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
    st.error(f"Could not connect to Google Sheets. Details: {e}")
    st.stop()


# ----------------------------------------------------------------------------
# Finance Password (plain text in Google Sheet -> Config tab)
# ----------------------------------------------------------------------------
def get_finance_password() -> str:
    ws = get_ws("Config")
    vals = ws.get_all_values()
    for r in vals[1:]:
        if len(r) >= 2 and r[0].strip() == "finance_password" and r[1].strip():
            return r[1].strip()
    ws.append_row(["finance_password", "1234"], value_input_option="RAW")
    st.cache_data.clear()
    return "1234"


def set_finance_password(new_pw: str):
    ws = get_ws("Config")
    vals = ws.get_all_values()
    for idx, r in enumerate(vals[1:], start=2):
        if len(r) >= 1 and r[0].strip() == "finance_password":
            ws.update(range_name=f"B{idx}", values=[[new_pw]], value_input_option="RAW")
            st.cache_data.clear()
            return
    ws.append_row(["finance_password", new_pw], value_input_option="RAW")
    st.cache_data.clear()


def finance_gate(section_label: str):
    if st.session_state.get("finance_ok"):
        return
    st.subheader(f"🔒 {section_label} (Locked)")
    st.caption("Is section ko dekhne ke liye Finance Password daalein.")
    with st.form(f"fin_login_{section_label}"):
        entered = st.text_input("Finance password", type="password")
        go = st.form_submit_button("Unlock")
    if go:
        real_pw = get_finance_password()
        if hmac.compare_digest(entered.strip().encode(), real_pw.encode()):
            st.session_state["finance_ok"] = True
            st.rerun()
        time.sleep(1.0)
        st.error("Wrong finance password.")
    st.stop()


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


def new_pin_code():
    return str(secrets.randbelow(900000) + 100000)


def hash_pin(pin):
    salt = secrets.token_hex(8)
    dk = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), 120_000).hex()
    return f"{PIN_PREFIX}{salt}${dk}"


def is_hashed(v):
    return v.strip().startswith(PIN_PREFIX)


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
    if st.session_state.get(key + "_sig") != sig:
        st.session_state[key + "_sig"] = sig
        st.session_state[key] = step
    return st.session_state.get(key, step)


def show_more(key, total, limit, step=20):
    if total > limit and st.button(f"Show more ({total - limit} more)", key=key + "_btn"):
        st.session_state[key] = limit + step
        st.rerun()


def find_rows(title, col_idx, value):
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
    ex = df.loc[(df["Parent_Phone"] == phone) & (df["Parent_PIN"].str.strip() != ""), "Parent_PIN"]
    if len(ex):
        return ex.iloc[0].strip(), None
    pin = new_pin_code()
    return hash_pin(pin), pin


def fee_summary(s, fees_df):
    total = num(s["Total_Fee"])
    rows = fees_df.loc[fees_df["Student_ID"] == s["Student_ID"], "Amount_Paid"]
    paid = float(sum(num(x) for x in rows))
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
# AI Check & Google Cloud Storage (GCS) Upload Helpers
# ----------------------------------------------------------------------------
def _compress_for_ai_and_drive(uploaded_file, max_size=(1280, 1280), quality=75, max_bytes=900_000):
    img = Image.open(uploaded_file).convert("RGB")
    img.thumbnail(max_size)
    q = quality
    while q >= 35:
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=q, optimize=True)
        data = buf.getvalue()
        if len(data) <= max_bytes:
            return data
        q -= 10
    img.thumbnail((960, 960))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=45, optimize=True)
    return buf.getvalue()


def _get_drive_folder_id():
    val = os.environ.get("DRIVE_FOLDER_ID", "").strip()
    if val:
        return val
    try:
        return str(st.secrets.get("drive_folder_id", "")).strip()
    except Exception:
        return ""


def _get_gcs_bucket_name():
    val = os.environ.get("GCS_BUCKET_NAME", "").strip()
    if val:
        return val
    try:
        return str(st.secrets.get("gcs_bucket_name", "")).strip() or "aim-answer-sheets-nagpur"
    except Exception:
        return "aim-answer-sheets-nagpur"


def _get_gemini_api_key():
    val = os.environ.get("GEMINI_API_KEY", "").strip()
    if val:
        return val
    try:
        return str(st.secrets.get("GEMINI_API_KEY", "")).strip()
    except Exception:
        return ""


def upload_sheet_photos_to_drive(student_id, test_name, photo_bytes_list):
    bucket_name = _get_gcs_bucket_name()
    client = storage.Client(credentials=_credentials(), project="aim-crm-and-parents")
    bucket = client.bucket(bucket_name)
    urls = []
    safe_test = re.sub(r"[^a-zA-Z0-9_-]", "_", test_name)[:30]
    for i, b in enumerate(photo_bytes_list, start=1):
        blob_name = f"{student_id}/{safe_test}_p{i}.jpg"
        blob = bucket.blob(blob_name)
        blob.upload_from_string(b, content_type="image/jpeg")
        urls.append(f"https://storage.googleapis.com/{bucket_name}/{blob_name}")
    return urls


def ai_evaluate_pages(photo_bytes_list, model_answer_key_text, max_marks, key_file_bytes=None, key_mime=None):
    api_key = _get_gemini_api_key()
    if not api_key:
        raise ValueError("GEMINI_API_KEY set nahi hai.")
    client = genai.Client(api_key=api_key)
    contents = []

    if key_file_bytes and key_mime:
        contents.append("MODEL ANSWER KEY (attached file):")
        contents.append(types.Part.from_bytes(data=key_file_bytes, mime_type=key_mime))

    if model_answer_key_text:
        contents.append(f"MODEL ANSWER KEY (text notes):\n{model_answer_key_text}")

    contents.append("STUDENT ANSWER SHEET PAGES:")
    for b in photo_bytes_list:
        contents.append(types.Part.from_bytes(data=b, mime_type="image/jpeg"))

    prompt = f"""
    You are an exam evaluator for CBSE/State Board/JEE/NEET coaching.
    Evaluate the handwritten student answer sheet pages against the provided Model Answer Key.

    Maximum Marks: {max_marks}

    Return strictly valid JSON:
    {{
        "total_marks": number,
        "question_wise": [
            {{"q_no": "Q1", "marks_given": number, "max_q_marks": number, "remark": "short reason"}}
        ],
        "overall_feedback": "1-2 lines summary for parents",
        "needs_manual_review": boolean
    }}
    """
    contents.append(prompt)
    resp = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=contents,
        config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.1),
    )
    return json.loads(resp.text)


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
                for r in find_rows("Students", 5, s["Parent_Phone"]):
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


def page_ai_check():
    st.subheader("🤖 Batch AI Answer Sheet Checker")
    active = students[is_active(students)]
    if active.empty:
        st.info("Add a student first.")
        return

    with st.container(border=True):
        st.markdown("**Step 1: Batch aur Test Details (ek hi baar set karein)**")
        placeholder = "— Select batch —"
        pick = st.selectbox("📚 Select Batch", [placeholder] + batch_list(active), key="aib_batch")
        c1, c2, c3 = st.columns([2, 2, 1])
        t_name = c1.text_input("Test Name", placeholder="Weekly Test 1", key="aib_test")
        t_subj = c2.text_input("Subject", placeholder="Physics", key="aib_subj")
        t_max = c3.number_input("Max Marks", min_value=1.0, value=25.0, step=1.0, key="aib_max")

        key_file = st.file_uploader(
            "📄 Upload Model Answer Key (PDF ya Photo)",
            type=["pdf", "jpg", "jpeg", "png"],
            key="aib_key_file",
        )
        t_key = st.text_area(
            "Ya Answer Key text mein likhein (optional agar PDF upload ki hai)",
            height=90,
            placeholder="Q1: Ohm's law... (2M)\nQ2: ...",
            key="aib_key",
        )

    if pick == placeholder:
        st.info("Upar se batch select karein, phir neeche har bacche ki photos upload karein.")
        return

    if not t_name.strip() or not t_subj.strip() or (not key_file and not t_key.strip()):
        st.warning("Test Name, Subject aur Model Answer Key (PDF/Photo ya Text) daal dein taaki niche check buttons chalu hon.")
        return

    key_bytes = key_file.getvalue() if key_file else None
    key_mime = None
    if key_file:
        fname = key_file.name.lower()
        key_mime = "application/pdf" if fname.endswith(".pdf") else ("image/png" if fname.endswith(".png") else "image/jpeg")

    bs = active[active["Batch"].str.strip() == pick]
    st.markdown(f"**Step 2: {pick} ({len(bs)} students) — Har bacche ki photos upload karein**")

    for i, (_, s) in enumerate(bs.iterrows(), start=1):
        sid, name = s["Student_ID"], s["Name"]
        saved_flag = st.session_state.get(f"aisaved_{t_name.strip()}_{sid}", False)
        label = f"{i}. {name} ({sid})" + ("  ✅ Saved" if saved_flag else "")

        with st.expander(label):
            cam_pic = st.camera_input(f"📸 {name} ki sheet ki photo khinchein (optional)", key=f"aibcam_{sid}")
            if cam_pic:
                cam_list = st.session_state.setdefault(f"aib_cam_list_{sid}", [])
                h = hashlib.md5(cam_pic.getvalue()).hexdigest()
                if h not in [x[0] for x in cam_list]:
                    cam_list.append((h, cam_pic.getvalue()))
                    st.success(f"Camera se Page {len(cam_list)} add ho gaya!")

            saved_cam_pages = st.session_state.get(f"aib_cam_list_{sid}", [])
            if saved_cam_pages:
                st.caption(f"Camera se jude pages: {len(saved_cam_pages)}")
                if st.button("🗑️ Camera pages clear karein", key=f"aibcamclr_{sid}"):
                    st.session_state[f"aib_cam_list_{sid}"] = []
                    st.rerun()

            t_files = st.file_uploader(
                f"Ya gallery se {name} ki photos chunein (5–10 photos)",
                type=["jpg", "jpeg", "png"],
                accept_multiple_files=True,
                key=f"aibf_{sid}",
            )
            if st.button("🤖 Check with AI", key=f"aibbtn_{sid}"):
                total_inputs = len(t_files or []) + len(saved_cam_pages)
                if total_inputs == 0:
                    st.error("Kam se kam 1 photo camera se khinchein ya gallery se upload karein.")
                else:
                    try:
                        with st.spinner(f"{name} ke {total_inputs} pages check ho rahe hain..."):
                            p_bytes = []
                            for _, raw_b in saved_cam_pages:
                                p_bytes.append(_compress_for_ai_and_drive(io.BytesIO(raw_b)))
                            for f in (t_files or []):
                                p_bytes.append(_compress_for_ai_and_drive(f))
                            res = ai_evaluate_pages(p_bytes, t_key.strip(), t_max, key_bytes, key_mime)
                            st.session_state[f"aibres_{sid}"] = {
                                "photos": p_bytes,
                                "res": res,
                            }
                    except Exception as e:
                        st.error(f"AI check failed: {e}")

            data = st.session_state.get(f"aibres_{sid}")
            if data:
                res = data["res"]
                if res.get("needs_manual_review"):
                    st.warning("Kuch handwriting/diagram unclear tha—please double-check karein.")
                st.json(res.get("question_wise", []))

                f_marks = st.number_input(
                    "Final Marks (edit if needed)",
                    min_value=0.0,
                    max_value=float(t_max),
                    value=min(float(res.get("total_marks", 0)), float(t_max)),
                    step=0.5,
                    key=f"aibfm_{sid}",
                )
                f_fb = st.text_area(
                    "Feedback for Parents",
                    value=res.get("overall_feedback", ""),
                    key=f"aibfb_{sid}",
                )

                if st.button("✅ Approve & Save (Parents ko dikhao)", key=f"aibsave_{sid}"):
                    try:
                        with st.spinner("Cloud Storage par photos upload aur marks save ho rahe hain..."):
                            urls = upload_sheet_photos_to_drive(sid, t_name.strip(), data["photos"])
                            as_df = load_sheet("AnswerSheets")
                            sh_id = next_id(as_df, "Sheet_ID", "SH")
                            d_iso = today_iso()

                            get_ws("Marks").append_row(
                                [d_iso, sid, name, t_name.strip(), t_subj.strip(), f_marks, t_max],
                                value_input_option="RAW",
                            )
                            get_ws("AnswerSheets").append_row(
                                [
                                    sh_id, d_iso, sid, name, t_name.strip(), t_subj.strip(),
                                    f_marks, t_max, f_fb.strip(),
                                    json.dumps(res.get("question_wise", []), ensure_ascii=False),
                                    json.dumps(urls),
                                ],
                                value_input_option="RAW",
                            )
                            st.cache_data.clear()
                            del st.session_state[f"aibres_{sid}"]
                            if f"aib_cam_list_{sid}" in st.session_state:
                                del st.session_state[f"aib_cam_list_{sid}"]
                            st.session_state[f"aisaved_{t_name.strip()}_{sid}"] = True
                            flash(f"{name} ke marks ({f_marks}/{t_max}) aur answer sheet save ho gayi!")
                            st.rerun()
                    except Exception as e:
                        st.error(f"Save failed: {e}")


def page_fees():
    finance_gate("Fees")
    st.subheader("Fees")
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


def parse_questions(text):
    ok, bad = [], []
    for ln, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) not in (6, 7):
            bad.append(f"Line {ln}: need  Question | A | B | C | D | Correct")
            continue
        q, a, b, c, d, corr = parts[:6]
        marks = parts[6] if len(parts) == 7 else ""
        opts = {"A": a, "B": b, "C": c, "D": d}
        corr = corr.upper()
        if not q:
            bad.append(f"Line {ln}: question is empty")
        elif corr not in opts or not opts[corr]:
            bad.append(f"Line {ln}: Correct must be A, B, C or D and that option must not be empty")
        elif sum(1 for v in opts.values() if v) < 2:
            bad.append(f"Line {ln}: at least 2 options are needed")
        elif marks and num(marks) <= 0:
            bad.append(f"Line {ln}: marks must be a number")
        else:
            ok.append([q, a, b, c, d, corr, marks])
    return ok, bad


def _exam_label(e):
    return f"{e['Exam_ID']} · {e['Title']} · {e['Batch'] or 'All batches'} · {e['Status']}"


def page_exams():
    st.subheader("Online exams")
    exams = load_sheet("Exams")

    with st.expander("➕ Create a new exam", expanded=exams.empty):
        with st.form("exam_form", clear_on_submit=True):
            title = st.text_input("Exam title", placeholder="Physics Unit Test 1")
            subject = st.text_input("Subject", placeholder="Physics")
            batch = st.selectbox("For batch", ["All batches"] + BATCHES)
            d1, t1 = st.columns(2)
            start_d = d1.date_input("Opens on", value=now().date())
            start_t = t1.time_input("Opens at", value=now().replace(second=0, microsecond=0).time())
            d2, t2 = st.columns(2)
            end_d = d2.date_input("Closes on", value=(now() + timedelta(hours=3)).date())
            end_t = t2.time_input("Closes at", value=(now() + timedelta(hours=3)).replace(second=0, microsecond=0).time())
            dur = st.number_input("Time allowed (minutes)", min_value=1, value=60, step=5)
            c1, c2 = st.columns(2)
            per_q = c1.number_input("Marks per question", min_value=0.5, value=4.0, step=0.5)
            neg = c2.number_input("Negative marks per wrong answer", min_value=0.0, value=0.0, step=0.25)
            show = st.selectbox("Show correct answers after submit?", ["Yes", "No"])
            maxv = st.number_input("Warnings allowed before auto-submit (0 = never auto-submit)", min_value=0, value=3, step=1)
            selfie = st.selectbox("Take a photo of the student at the start?", ["No", "Yes"])
            ok = st.form_submit_button("Create exam (as draft)")
        if ok:
            start_dt = datetime.combine(start_d, start_t)
            end_dt = datetime.combine(end_d, end_t)
            if not title.strip() or not subject.strip():
                st.error("Title and subject are required.")
            elif end_dt <= start_dt:
                st.error("Closing time must be after opening time.")
            else:
                get_ws("Exams").append_row(
                    [next_id(exams, "Exam_ID", "EXM"), title.strip(), subject.strip(),
                     "" if batch == "All batches" else batch,
                     start_dt.strftime("%Y-%m-%d %H:%M"), end_dt.strftime("%Y-%m-%d %H:%M"), int(dur), "Draft",
                     per_q, neg, show, int(maxv), selfie, today_iso()],
                    value_input_option="RAW",
                )
                st.cache_data.clear()
                flash("Exam created as Draft. Ab questions add karo, phir Publish karo.")
                st.rerun()

    if exams.empty:
        st.info("No exams yet.")
        return
    exams = exams.iloc[::-1]
    labels = {_exam_label(e): e["Exam_ID"] for _, e in exams.iterrows()}
    pick = st.selectbox("Select exam", list(labels), key="exam_pick")
    ex = exams[exams["Exam_ID"] == labels[pick]].iloc[0]
    eid = ex["Exam_ID"]
    questions = load_sheet("Questions")
    qs = questions[questions["Exam_ID"] == eid]
    mode = st.radio("Section", ["Questions", "Results", "Settings"], horizontal=True, key="exam_mode")

    if mode == "Questions":
        st.caption(f"{len(qs)} questions · {ex['Status']}")
        with st.form("q_form", clear_on_submit=True):
            txt = st.text_area(
                "Add questions (one per line)", height=160,
                placeholder="Unit of force? | Newton | Joule | Watt | Pascal | A\n2 + 2 = ? | 3 | 4 | 5 | 6 | B | 2",
            )
            st.caption("Format:  Question | A | B | C | D | Correct (A-D) | marks (optional)")
            add = st.form_submit_button("Add questions")
        if add:
            good, bad = parse_questions(txt)
            if bad:
                st.error("\n".join(bad))
            elif not good:
                st.error("Nothing to add.")
            else:
                base = next_id(questions, "Question_ID", "Q")
                n0 = int(base[1:])
                get_ws("Questions").append_rows(
                    [[f"Q{n0 + i:03d}", eid] + row for i, row in enumerate(good)], value_input_option="RAW"
                )
                st.cache_data.clear()
                flash(f"{len(good)} question(s) added.")
                st.rerun()
        for i, (_, q) in enumerate(qs.head(60).iterrows(), start=1):
            with st.container(border=True):
                st.markdown(f"**{i}. {html.escape(q['Question'])}**", unsafe_allow_html=True)
                for l in "ABCD":
                    if q[l].strip():
                        mark = " ✅" if q["Correct"].strip().upper() == l else ""
                        st.caption(f"{l}. {q[l]}{mark}")
                if st.button("🗑️ Delete question", key=f"qdel_{q['Question_ID']}"):
                    rows = find_rows("Questions", 1, q["Question_ID"])
                    if rows:
                        get_ws("Questions").delete_rows(rows[0])
                        st.cache_data.clear()
                        st.rerun()

    elif mode == "Settings":
        published = ex["Status"].strip().lower() == "published"
        st.write(f"**Status:** {ex['Status']}  \n**Opens:** {ex['Start_At']}  \n**Closes:** {ex['End_At']}  \n"
                 f"**Time allowed:** {ex['Duration_Min']} min · **Warnings allowed:** {ex['Max_Violations']} · "
                 f"**Photo at start:** {ex['Require_Selfie']} · **Show answers:** {ex['Show_Answers']}")
        if not published:
            if st.button("🚀 Publish exam (students can see it)"):
                if len(qs) == 0:
                    st.error("Add at least one question first.")
                else:
                    update_cells("Exams", find_rows("Exams", 1, eid)[0], {"Status": "Published"})
                    st.cache_data.clear()
                    flash("Exam published.")
                    st.rerun()
        else:
            if st.button("⏸️ Unpublish (hide from students)"):
                update_cells("Exams", find_rows("Exams", 1, eid)[0], {"Status": "Draft"})
                st.cache_data.clear()
                flash("Exam moved back to Draft.")
                st.rerun()
        with st.expander("Change time window / duration"):
            sdt = datetime.strptime(ex["Start_At"], "%Y-%m-%d %H:%M") if ex["Start_At"] else now().replace(tzinfo=None)
            edt = datetime.strptime(ex["End_At"], "%Y-%m-%d %H:%M") if ex["End_At"] else sdt + timedelta(hours=3)
            n1, n2 = st.columns(2)
            nsd = n1.date_input("Opens on", value=sdt.date(), key=f"nsd_{eid}")
            nst = n2.time_input("Opens at", value=sdt.time(), key=f"nst_{eid}")
            n3, n4 = st.columns(2)
            ned = n3.date_input("Closes on", value=edt.date(), key=f"ned_{eid}")
            net = n4.time_input("Closes at", value=edt.time(), key=f"net_{eid}")
            ndur = st.number_input("Time allowed (minutes)", min_value=1, value=int(num(ex["Duration_Min"]) or 60), key=f"ndur_{eid}")
            if st.button("Save schedule"):
                a, b = datetime.combine(nsd, nst), datetime.combine(ned, net)
                if b <= a:
                    st.error("Closing time must be after opening time.")
                else:
                    update_cells("Exams", find_rows("Exams", 1, eid)[0],
                                 {"Start_At": a.strftime("%Y-%m-%d %H:%M"), "End_At": b.strftime("%Y-%m-%d %H:%M"), "Duration_Min": int(ndur)})
                    st.cache_data.clear()
                    flash("Schedule updated.")
                    st.rerun()

    else:
        att = load_sheet("Attempts")
        att = att[att["Exam_ID"] == eid]
        target = students[is_active(students)]
        if ex["Batch"].strip():
            target = target[target["Batch"].str.strip() == ex["Batch"].strip()]
        done = att[att["Status"].isin(["Submitted", "Auto-submitted"])]
        c1, c2, c3 = st.columns(3)
        c1.metric("Attempted", f"{len(att)}/{len(target)}")
        scores = [num(r["Score"]) / num(r["Total"]) * 100 for _, r in done.iterrows() if num(r["Total"]) > 0]
        c2.metric("Average", f"{sum(scores) / len(scores):.0f}%" if scores else "—")
        c3.metric("Highest", f"{max(scores):.0f}%" if scores else "—")
        missing = target[~target["Student_ID"].isin(att["Student_ID"])]
        if len(missing):
            st.caption("Not attempted: " + ", ".join(missing["Name"].head(40)))
        if att.empty:
            st.info("No attempts yet.")
        for _, a in att.sort_values("Started_At").iterrows():
            tot = num(a["Total"])
            pct = f"{num(a['Score']) / tot * 100:.0f}%" if tot else "—"
            flag = "🚩" if int(num(a["Violations"])) > 0 else ""
            with st.container(border=True):
                st.markdown(
                    f"**{html.escape(a['Student_Name'])}** {flag} &nbsp; <span class='badge b-grey'>{html.escape(a['Status'])}</span><br>"
                    f"<span class='sub'>Score {a['Score'] or '—'}/{a['Total'] or '—'} ({pct}) · Violations {int(num(a['Violations']))} · "
                    f"Started {html.escape(a['Started_At'])}</span>",
                    unsafe_allow_html=True,
                )
                if a["Violation_Log"].strip():
                    st.caption("Log: " + a["Violation_Log"])
                if a["Selfie_Start"].strip():
                    try:
                        st.image(base64.b64decode(a["Selfie_Start"]), caption="Photo at start", width=120)
                    except Exception:
                        pass
                if st.button("↩️ Allow re-attempt (deletes this attempt and its mark)", key=f"reat_{a['Attempt_ID']}"):
                    rows = find_rows("Attempts", 1, a["Attempt_ID"])
                    if rows:
                        get_ws("Attempts").delete_rows(rows[0])
                    mk = get_ws("Marks").get_all_values()
                    for i in range(len(mk), 1, -1):
                        r = mk[i - 1] + [""] * 7
                        if r[1] == a["Student_ID"] and r[3] == ex["Title"] and r[4] == ex["Subject"]:
                            get_ws("Marks").delete_rows(i)
                    st.cache_data.clear()
                    flash(f"{a['Student_Name']} can attempt this exam again.")
                    st.rerun()


def page_reports():
    finance_gate("Reports")
    st.subheader("Reports")
    fees_df, att = load_sheet("Fees"), load_sheet("Attendance")
    if students.empty:
        st.info("No students yet.")
        return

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

    st.markdown("**🔐 Change Finance Password**")
    st.caption("Fees aur Reports section kholne ka password yahan se badlein. Naya password seedha Google Sheet me update hoga.")
    with st.form("change_fin_pw", clear_on_submit=True):
        cur_pw = st.text_input("Current finance password", type="password")
        new_pw = st.text_input("New finance password", type="password")
        confirm_pw = st.text_input("Confirm new finance password", type="password")
        save_pw = st.form_submit_button("Update finance password")
        if save_pw:
            if cur_pw.strip() != get_finance_password():
                st.error("Current finance password galat hai.")
            elif not new_pw.strip():
                st.error("Password khali nahi ho sakta.")
            elif new_pw.strip() != confirm_pw.strip():
                st.error("Dono password match nahi kar rahe hain.")
            else:
                set_finance_password(new_pw.strip())
                st.session_state["finance_ok"] = False
                flash("Finance password updated in Google Sheet!")
                st.rerun()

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
    st.caption("Data is cached for 5 minutes. Use this if you edited the Google Sheet by hand.")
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
    try:
        cookie_manager.delete("aim_admin_session")
    except Exception:
        pass
    st.session_state.clear()
    st.rerun()


if "flash" in st.session_state:
    st.success(st.session_state.pop("flash"))

students = load_sheet("Students")
students = students.sort_values("Name", key=lambda c: c.str.lower(), kind="stable")

PAGES = [
    "👥 Students", "✅ Attendance", "📝 Marks", "🤖 AI Check", "💰 Fees", "📞 Enquiries",
    "📢 Notices", "🧪 Exams", "📊 Reports", "➕ Add", "⚙️ Settings",
]
page = st.radio("Menu", PAGES, horizontal=True, key="page", label_visibility="collapsed")

{
    PAGES[0]: page_students,
    PAGES[1]: page_attendance,
    PAGES[2]: page_marks,
    PAGES[3]: page_ai_check,
    PAGES[4]: page_fees,
    PAGES[5]: page_enquiries,
    PAGES[6]: page_notices,
    PAGES[7]: page_exams,
    PAGES[8]: page_reports,
    PAGES[9]: page_add,
    PAGES[10]: page_settings,
}[page]()

st.caption(f"App version: {APP_VERSION}")
