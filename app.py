import base64
import html
import os
import re
import secrets
from datetime import datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo

import gspread
import pandas as pd
import streamlit as st
from google.oauth2.service_account import Credentials

# ----------------------------------------------------------------------------
# Config
# ----------------------------------------------------------------------------
SHEET_NAME = "Student_CRM_DB"
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]
COLUMNS = {
    "Students": ["Student_ID", "Name", "Batch", "Student_Phone", "Parent_Phone", "Created_At", "Total_Fee", "Parent_PIN", "Session"],
    "Marks": ["Date", "Student_ID", "Student_Name", "Test_Name", "Subject", "Marks_Obtained", "Total_Marks"],
    "Attendance": ["Date", "Student_ID", "Student_Name", "Status"],
    "Fees": ["Date", "Student_ID", "Student_Name", "Amount_Paid", "Note", "Receipt_No", "Collected_By"],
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
INSTITUTE = "AIM IIT MEDICAL"
SCHEMA_VERSION = 4  # bump when sheet columns change so the sheet is re-checked
SESSIONS = ["2026-2028", "2025-2027", "2027-2029", "2026-2027", "2025-2026"]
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

st.markdown(
    """
<style>
.block-container {padding: 4.2rem 0.8rem 3rem 0.8rem; max-width: 720px;}
/* keep columns side-by-side on phones (Present / Absent, SMS / WhatsApp) */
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
        # fixed height, auto width, object-fit: contain -> the whole logo is always visible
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
            header = ws.row_values(1)
            if not header:
                ws.append_row(cols)
            elif len(header) < len(cols):
                # older sheet: add newly introduced columns (e.g. Total_Fee)
                ws.update(range_name="A1", values=[cols])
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
# Helpers
# ----------------------------------------------------------------------------
def next_student_id(df: pd.DataFrame) -> str:
    nums = [int(m.group(1)) for s in df["Student_ID"] if (m := re.fullmatch(r"STU(\d+)", s))]
    return f"STU{(max(nums) + 1 if nums else 1):03d}"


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
        return (
            f"Hello, this is a progress update for {name}. "
            "No test has been recorded yet. Thank you."
        )
    last = m.iloc[-1]
    return (
        f"Hello, this is a progress update for your ward {name}. "
        f"Latest test: {last['Test_Name']} ({last['Subject']}) - "
        f"{last['Marks_Obtained']:g}/{last['Total_Marks']:g} ({last['Percent']:g}%). "
        "Thank you for your support."
    )


def absent_message(name):
    return f"Hello, your ward {name} is ABSENT from class today ({today_display()})."


def num(x):
    try:
        return float(str(x).replace(",", "").strip() or 0)
    except ValueError:
        return 0.0


def money(x):
    return f"₹{x:,.0f}" if float(x).is_integer() else f"₹{x:,.2f}"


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


def batch_list(df):
    in_data = {b.strip() for b in df["Batch"] if b.strip()}
    return [b for b in BATCHES if b in in_data] + sorted(in_data - set(BATCHES), key=str.lower)


def filter_batch(df, pick):
    return df if pick == "All batches" else df[df["Batch"].str.strip() == pick]


def sess(s):
    v = s["Session"].strip()
    return f" · Session: {html.escape(v)}" if v else ""


def ensure_students_schema():
    """Make sure the Students sheet has every column (e.g. Parent_PIN, Session)."""
    ws = get_ws("Students")
    cols = COLUMNS["Students"]
    if ws.col_count < len(cols):
        ws.add_cols(len(cols) - ws.col_count)
    if len(ws.row_values(1)) < len(cols):
        ws.update(range_name="A1", values=[cols])
    return ws


def new_pin_code():
    return str(secrets.randbelow(900000) + 100000)  # 6 digits, never starts with 0


def pin_for_phone(df, phone):
    """One PIN per parent phone, so siblings share a single login."""
    mask = (df["Parent_Phone"] == phone) & (df["Parent_PIN"].str.strip() != "")
    existing = df.loc[mask, "Parent_PIN"]
    return existing.iloc[0].strip() if len(existing) else new_pin_code()


def parent_app_url():
    try:
        return str(st.secrets.get("parent_app_url", ""))
    except Exception:
        return ""


def flash(msg):
    st.session_state["flash"] = msg


def set_attendance(student, status):
    """Insert or update today's attendance row for this student."""
    ws = get_ws("Attendance")
    att = load_sheet("Attendance")
    hit = att[(att["Date"] == today_iso()) & (att["Student_ID"] == student["Student_ID"])]
    if not hit.empty:
        ws.update_cell(int(hit.index[0]) + 2, 4, status)  # +2: header row + 1-based
    else:
        ws.append_row(
            [today_iso(), student["Student_ID"], student["Name"], status],
            value_input_option="RAW",
        )
    st.cache_data.clear()
    flash(f"{student['Name']} marked {status}.")
    st.rerun()


def filter_students(df, q):
    if not q.strip():
        return df
    q = q.strip().lower()
    mask = (
        df["Name"].str.lower().str.contains(q, regex=False)
        | df["Batch"].str.lower().str.contains(q, regex=False)
        | df["Session"].str.lower().str.contains(q, regex=False)
    )
    return df[mask]


def badge(status):
    if status == "Present":
        return '<span class="badge b-green">Present</span>'
    if status == "Absent":
        return '<span class="badge b-red">Absent</span>'
    return '<span class="badge b-grey">Not marked</span>'


# ----------------------------------------------------------------------------
# UI
# ----------------------------------------------------------------------------
header("Student & Parent CRM")
if "flash" in st.session_state:
    st.success(st.session_state.pop("flash"))

students = load_sheet("Students")
students = students.sort_values("Name", key=lambda c: c.str.lower(), kind="stable")
marks = load_sheet("Marks")
attendance = load_sheet("Attendance")
fees = load_sheet("Fees")
today_status = dict(
    zip(
        attendance.loc[attendance["Date"] == today_iso(), "Student_ID"],
        attendance.loc[attendance["Date"] == today_iso(), "Status"],
    )
)

PAGES = ["👥 Students", "✅ Attendance", "📝 Marks", "💰 Fees", "➕ Add"]
page = st.radio("Menu", PAGES, horizontal=True, key="page", label_visibility="collapsed")

# ---- Students -------------------------------------------------------------
if page == PAGES[0]:
    q = st.text_input("🔍 Search by name or batch", key="search_students", placeholder="e.g. Rahul or Batch A")
    shown = filter_students(students, q)
    st.caption(f"{len(shown)} of {len(students)} students")
    if students.empty:
        st.info("No students yet. Add one from the ➕ Add tab.")

    for _, s in shown.iterrows():
        sid, name = s["Student_ID"], s["Name"]
        m = marks_for(marks, sid)
        with st.container(border=True):
            st.markdown(
                f"**{html.escape(name)}** &nbsp; {badge(today_status.get(sid))}<br>"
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

            total, paid, rem = fee_summary(s, fees)
            if total > 0:
                st.markdown(
                    f"💰 Fee: **{money(total)}** · Paid: **{money(paid)}** · Remaining: **{money(rem)}**"
                )
                fmsg = fee_message(name, total, paid, rem)
                f1, f2 = st.columns(2)
                f1.markdown(link_btn("💰 Fee SMS", sms(s["Parent_Phone"], fmsg), "crm-sms"), unsafe_allow_html=True)
                f2.markdown(link_btn("💰 Fee WhatsApp", wa(s["Parent_Phone"], fmsg), "crm-wa"), unsafe_allow_html=True)
            else:
                st.caption("Fee not set (💰 Fees tab me set karein)")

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
                pin = s["Parent_PIN"].strip()
                if pin:
                    st.markdown(f"Mobile: **{s['Parent_Phone']}** · PIN: **{pin}**")
                else:
                    st.write("PIN not set yet.")
                if st.button("Generate / reset PIN", key=f"pin_{sid}"):
                    new_pin = new_pin_code()
                    ws_students = ensure_students_schema()
                    # same parent phone -> same PIN for all siblings
                    for i in students.index[students["Parent_Phone"] == s["Parent_Phone"]]:
                        ws_students.update_cell(int(i) + 2, 8, new_pin)  # column H = Parent_PIN
                    st.cache_data.clear()
                    flash(f"New PIN for {s['Parent_Phone']}: {new_pin}")
                    st.rerun()
                if pin:
                    url = parent_app_url()
                    pmsg = (
                        f"Hello, you can now track {name}'s attendance, fees and progress in our parent app. "
                        + (f"Link: {url} " if url else "")
                        + f"Login with mobile number {s['Parent_Phone']} and PIN {pin}."
                    )
                    st.markdown(
                        link_btn("🟢 Send login on WhatsApp", wa(s["Parent_Phone"], pmsg), "crm-wa"),
                        unsafe_allow_html=True,
                    )

            with st.expander("✏️ Edit batch / session"):
                cur_b = s["Batch"].strip()
                opts = BATCHES + ([cur_b] if cur_b and cur_b not in BATCHES else [])
                new_b = st.selectbox("Batch", opts, index=opts.index(cur_b) if cur_b in opts else 0, key=f"eb_{sid}")
                new_s = st.text_input("Session", value=s["Session"].strip(), placeholder="2026-2028", key=f"es_{sid}")
                if st.button("Save changes", key=f"sv_{sid}"):
                    ws_e = ensure_students_schema()
                    row_no = int(s.name) + 2  # +2: header row and 1-based rows
                    ws_e.update_cell(row_no, 3, new_b)            # column C = Batch
                    ws_e.update_cell(row_no, 9, new_s.strip())    # column I = Session
                    st.cache_data.clear()
                    flash(f"Updated {name}.")
                    st.rerun()

# ---- Attendance -----------------------------------------------------------
if page == PAGES[1]:
    st.subheader(f"Attendance · {today_display()}")
    in_data = {b.strip() for b in students["Batch"] if b.strip()}
    batches = [b for b in BATCHES if b in in_data] + sorted(in_data - set(BATCHES), key=str.lower)
    batch_pick = st.selectbox("📚 Select batch", ["All students"] + batches, key="att_batch")
    qa = st.text_input("🔍 Search name (optional)", key="search_att")
    shown_a = students
    if batch_pick != "All students":
        shown_a = students[students["Batch"].str.strip() == batch_pick]
    shown_a = filter_students(shown_a, qa)
    n_p = sum(today_status.get(i) == "Present" for i in shown_a["Student_ID"])
    n_a = sum(today_status.get(i) == "Absent" for i in shown_a["Student_ID"])
    st.caption(
        f"{len(shown_a)} students · ✅ {n_p} Present · ❌ {n_a} Absent · "
        f"⏳ {len(shown_a) - n_p - n_a} Not marked"
    )
    if students.empty:
        st.info("No students yet.")

    for _, s in shown_a.iterrows():
        sid, name = s["Student_ID"], s["Name"]
        status = today_status.get(sid)
        with st.container(border=True):
            st.markdown(
                f"**{html.escape(name)}** &nbsp; {badge(status)}<br>"
                f"<span class='sub'>{sid} · Batch: {html.escape(s['Batch'])}{sess(s)}</span>",
                unsafe_allow_html=True,
            )
            p, a = st.columns(2)
            if p.button("✅ Present", key=f"p_{sid}"):
                set_attendance(s, "Present")
            if a.button("❌ Absent", key=f"a_{sid}"):
                set_attendance(s, "Absent")

            if status == "Absent":
                msg = absent_message(name)
                st.markdown('<div class="alert-box"><b>🚨 Notify parent now</b></div>', unsafe_allow_html=True)
                w, sm = st.columns(2)
                w.markdown(link_btn("🟢 WhatsApp", wa(s["Parent_Phone"], msg), "crm-wa", big=True), unsafe_allow_html=True)
                sm.markdown(link_btn("💬 SMS", sms(s["Parent_Phone"], msg), "crm-sms", big=True), unsafe_allow_html=True)

# ---- Marks entry ----------------------------------------------------------
if page == PAGES[2]:
    st.subheader("Add test marks")
    if students.empty:
        st.info("Add a student first.")
    else:
        bm = st.selectbox("📚 Select batch", ["All batches"] + batch_list(students), key="marks_batch")
        qm = st.text_input("🔍 Search name (optional)", key="search_marks")
        base_m = filter_batch(students, bm)
        lookup = {f"{r.Name} ({r.Student_ID})": r for r in filter_students(base_m, qm).itertuples()}
        if not lookup:
            st.warning("No match found, showing this batch's students.")
            lookup = {f"{r.Name} ({r.Student_ID})": r for r in base_m.itertuples()}
        with st.form("marks_form", clear_on_submit=True):
            choice = st.selectbox("Student", list(lookup.keys()))
            test_name = st.text_input("Test name / Week", placeholder="Week 1 Test")
            subject = st.text_input("Subject", placeholder="Maths")
            c1, c2 = st.columns(2)
            obtained = c1.number_input("Marks obtained", min_value=0.0, step=0.5, format="%.1f")
            total = c2.number_input("Total marks", min_value=0.0, value=100.0, step=1.0, format="%.1f")
            submitted = st.form_submit_button("Save marks")
        if submitted:
            if not test_name.strip() or not subject.strip():
                st.error("Test name and subject are required.")
            elif total <= 0:
                st.error("Total marks must be greater than 0.")
            elif obtained > total:
                st.error("Marks obtained cannot exceed total marks.")
            else:
                r = lookup[choice]
                get_ws("Marks").append_row(
                    [today_iso(), r.Student_ID, r.Name, test_name.strip(), subject.strip(), obtained, total],
                    value_input_option="RAW",
                )
                st.cache_data.clear()
                flash(f"Saved {obtained:g}/{total:g} for {r.Name}.")
                st.rerun()

# ---- Add student ----------------------------------------------------------
# ---- Fees -------------------------------------------------------------------
if page == PAGES[3]:
    st.subheader("Fees")
    if students.empty:
        st.info("Add a student first.")
    else:
        bp = st.selectbox("📚 Select batch", ["All batches"] + batch_list(students), key="fees_batch")
        qp = st.text_input("🔍 Search name (optional)", key="search_pay")
        base_f = filter_batch(students, bp)
        lookup_f = {f"{r.Name} ({r.Student_ID})": r.Student_ID for r in filter_students(base_f, qp).itertuples()}
        if not lookup_f:
            st.warning("No match found, showing this batch's students.")
            lookup_f = {f"{r.Name} ({r.Student_ID})": r.Student_ID for r in base_f.itertuples()}
        by_id = students.set_index("Student_ID", drop=False)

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
            total, paid, rem = fee_summary(row, fees)
            if amount <= 0:
                st.error("Enter an amount greater than 0.")
            elif total <= 0:
                st.error("Set this student's total fee first (see below).")
            elif amount > rem:
                st.error(f"Amount is more than the remaining {money(rem)}.")
            elif receipt.strip() and (fees["Receipt_No"].str.strip().str.lower() == receipt.strip().lower()).any():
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
            total, paid, rem = fee_summary(row, fees)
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
                sid = lookup_f[pick]
                ridx = int(students.index[students["Student_ID"] == sid][0]) + 2
                get_ws("Students").update_cell(ridx, 7, new_total)  # column G = Total_Fee
                st.cache_data.clear()
                flash("Total fee updated.")
                st.rerun()

        st.markdown("#### Fee status")
        qf = st.text_input("🔍 Search by name or batch", key="search_fees")
        for _, s in filter_students(students, qf).iterrows():
            total, paid, rem = fee_summary(s, fees)
            with st.container(border=True):
                if total <= 0:
                    st.markdown(f"**{html.escape(s['Name'])}** · <span class='sub'>fee not set</span>", unsafe_allow_html=True)
                    continue
                tag = '<span class="badge b-green">Paid</span>' if rem <= 0 else '<span class="badge b-red">Due</span>'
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
                    ph = fees[fees["Student_ID"] == s["Student_ID"]][["Date", "Amount_Paid", "Receipt_No", "Collected_By", "Note"]]
                    if ph.empty:
                        st.write("No payments yet.")
                    else:
                        st.dataframe(ph, hide_index=True)

# ---- Add student -------------------------------------------------------------
if page == PAGES[4]:
    st.subheader("New student")
    with st.form("student_form", clear_on_submit=True):
        name = st.text_input("Name")
        batch = st.selectbox("Batch", BATCHES)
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
    if ok:
        if not name.strip() or not batch.strip():
            st.error("Name and batch are required.")
        elif paid_now > tf:
            st.error("Paid amount cannot be more than the total fee.")
        elif paid_now > 0 and adm_receipt.strip() and (
            fees["Receipt_No"].str.strip().str.lower() == adm_receipt.strip().lower()
        ).any():
            st.error(f"Receipt number {adm_receipt.strip()} is already used. Please check.")
        elif not valid_phone(sp.strip()) or not valid_phone(pp.strip()):
            st.error("Both phone numbers must be exactly 10 digits.")
        else:
            fresh = load_sheet("Students")
            new_id = next_student_id(fresh)
            pin = pin_for_phone(fresh, pp.strip())
            session = session_custom.strip() or session_pick
            ensure_students_schema()
            get_ws("Students").append_row(
                [new_id, name.strip(), batch.strip(), sp.strip(), pp.strip(),
                 now().strftime("%Y-%m-%d %H:%M:%S"), tf, pin, session],
                value_input_option="RAW",
            )
            if paid_now > 0:
                get_ws("Fees").append_row(
                    [today_iso(), new_id, name.strip(), paid_now, "At admission", adm_receipt.strip(), adm_by.strip()],
                    value_input_option="RAW",
                )
            st.session_state["collector"] = adm_by.strip()
            st.cache_data.clear()
            flash(f"Added {name.strip()} as {new_id}. Parent PIN: {pin}")
            st.rerun()
