import base64
import os
import re
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import altair as alt
import gspread
import pandas as pd
import streamlit as st
from google.oauth2.service_account import Credentials

SHEET_NAME = "Student_CRM_DB"
# read-only: this app can never change your data
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
]
COLUMNS = {
    "Students": ["Student_ID", "Name", "Batch", "Student_Phone", "Parent_Phone", "Created_At", "Total_Fee", "Parent_PIN", "Session"],
    "Marks": ["Date", "Student_ID", "Student_Name", "Test_Name", "Subject", "Marks_Obtained", "Total_Marks"],
    "Attendance": ["Date", "Student_ID", "Student_Name", "Status"],
    "Fees": ["Date", "Student_ID", "Student_Name", "Amount_Paid", "Note", "Receipt_No", "Collected_By"],
}
MAX_TRIES = 5
TZ = ZoneInfo("Asia/Kolkata")

INSTITUTE = "AIM IIT MEDICAL"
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
.stButton > button, .stFormSubmitButton > button {width: 100%; border-radius: 0.6rem; font-weight: 600;}
.badge {display:inline-block; padding:0.15rem 0.6rem; border-radius:999px; font-size:0.8rem;
        font-weight:700; color:#fff;}
div[data-testid="stHorizontalBlock"] {flex-wrap: nowrap !important; gap: 0.5rem;}
div[data-testid="stHorizontalBlock"] > div, div[data-testid="stColumn"] {min-width: 0 !important;}
.b-green {background:#16a34a;} .b-red {background:#dc2626;} .b-grey {background:#6b7280;}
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
    header = values[0]
    rows = [r + [""] * (len(header) - len(r)) for r in values[1:]]
    df = pd.DataFrame([r[: len(header)] for r in rows], columns=header)
    for c in cols:
        if c not in df.columns:
            df[c] = ""
    return df[cols]


def num(x):
    try:
        return float(str(x).replace(",", "").strip() or 0)
    except ValueError:
        return 0.0


def money(x):
    return f"₹{x:,.0f}" if float(x).is_integer() else f"₹{x:,.2f}"


try:
    students = load_sheet("Students")
except Exception as e:
    st.error(f"Could not connect right now. Please try again later.\n\n{e}")
    st.stop()


# ---------------------------------------------------------------- login
def login_screen():
    header("Parent Portal")
    st.caption("Track your child's attendance, fees and study progress.")
    st.session_state.setdefault("tries", 0)

    if st.session_state["tries"] >= MAX_TRIES:
        st.error("Too many wrong attempts. Please contact your teacher for help.")
        return

    with st.form("login"):
        phone = st.text_input("Parent mobile number (10 digits)", max_chars=13, placeholder="9876543210")
        pin = st.text_input("PIN", type="password", max_chars=6, placeholder="6-digit PIN")
        go = st.form_submit_button("Login")

    if go:
        digits = re.sub(r"\D", "", phone)[-10:]
        pin = pin.strip()
        ok = students[
            (students["Parent_Phone"].str.strip() == digits)
            & (students["Parent_PIN"].str.strip() == pin)
        ]
        if len(digits) != 10 or not pin or ok.empty:
            st.session_state["tries"] += 1
            time.sleep(1.5)  # slows down guessing
            left = MAX_TRIES - st.session_state["tries"]
            st.error(f"Wrong mobile number or PIN. Attempts left: {max(left, 0)}")
        else:
            st.session_state["kids"] = list(ok["Student_ID"])  # only THIS parent's children
            st.session_state["tries"] = 0
            st.rerun()


if "kids" not in st.session_state:
    login_screen()
    footer()
    st.stop()

# only the logged-in parent's children are ever loaded below
kids = students[students["Student_ID"].isin(st.session_state["kids"])]
if kids.empty:
    st.session_state.clear()
    st.rerun()

marks_all = load_sheet("Marks")
att_all = load_sheet("Attendance")
fees_all = load_sheet("Fees")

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
    a["D"] = pd.to_datetime(a["Date"], errors="coerce")
    a = a.dropna(subset=["D"]).sort_values("D", ascending=False)
    if a.empty:
        st.info("No attendance recorded yet.")
        return
    total = len(a)
    present = int((a["Status"] == "Present").sum())
    absent = int((a["Status"] == "Absent").sum())
    pct = present / total * 100

    today = datetime.now(TZ).strftime("%Y-%m-%d")
    t = a[a["Date"] == today]
    if not t.empty:
        s = t.iloc[0]["Status"]
        cls = "b-green" if s == "Present" else "b-red"
        st.markdown(f"Today: <span class='badge {cls}'>{s}</span>", unsafe_allow_html=True)

    c1, c2, c3 = st.columns(3)
    c1.metric("Attendance", f"{pct:.0f}%")
    c2.metric("Present", present)
    c3.metric("Absent", absent)
    st.progress(min(pct / 100, 1.0))

    month = datetime.now(TZ).strftime("%Y-%m")
    mm = a[a["D"].dt.strftime("%Y-%m") == month]
    if len(mm):
        st.caption(
            f"This month: {int((mm['Status'] == 'Present').sum())} present, "
            f"{int((mm['Status'] == 'Absent').sum())} absent out of {len(mm)} days"
        )

    st.markdown("**Recent days**")
    recent = a.head(30).copy()
    recent["Date"] = recent["D"].dt.strftime("%d-%m-%Y")
    recent["Status"] = recent["Status"].map({"Present": "✅ Present", "Absent": "❌ Absent"}).fillna(recent["Status"])
    st.dataframe(recent[["Date", "Status"]], hide_index=True)


def fees_view(kid):
    total = num(kid["Total_Fee"])
    if total <= 0:
        st.info("Fee details are not set yet. Please contact the teacher.")
        return
    f = fees_all[fees_all["Student_ID"] == kid["Student_ID"]]
    paid = float(sum(num(x) for x in f["Amount_Paid"]))
    rem = max(total - paid, 0)

    tag = "<span class='badge b-green'>Fully paid</span>" if rem <= 0 else "<span class='badge b-red'>Payment due</span>"
    st.markdown(tag, unsafe_allow_html=True)
    c1, c2, c3 = st.columns(3)
    c1.metric("Total fee", money(total))
    c2.metric("Paid", money(paid))
    c3.metric("Remaining", money(rem))
    st.progress(min(paid / total, 1.0))

    st.markdown("**Payments**")
    if f.empty:
        st.write("No payments recorded yet.")
    else:
        p = f.copy()
        p["Date"] = pd.to_datetime(p["Date"], errors="coerce").dt.strftime("%d-%m-%Y")
        p["Amount"] = p["Amount_Paid"].map(lambda x: money(num(x)))
        p["Receipt"] = p["Receipt_No"]
        st.dataframe(p[["Date", "Amount", "Receipt", "Note"]], hide_index=True)


def progress_view(sid):
    m = marks_all[marks_all["Student_ID"] == sid].copy()
    m["Marks_Obtained"] = pd.to_numeric(m["Marks_Obtained"], errors="coerce")
    m["Total_Marks"] = pd.to_numeric(m["Total_Marks"], errors="coerce")
    m = m.dropna(subset=["Marks_Obtained", "Total_Marks"])
    m = m[m["Total_Marks"] > 0]
    if m.empty:
        st.info("No test results yet.")
        return
    m["Percent"] = (m["Marks_Obtained"] / m["Total_Marks"] * 100).round(1)
    m["D"] = pd.to_datetime(m["Date"], errors="coerce")
    m["Subject"] = m["Subject"].str.strip().str.title()
    m = m.sort_values("D", kind="stable")

    overall = m["Percent"].tolist()
    c1, c2 = st.columns(2)
    c1.metric("Overall average", f"{sum(overall) / len(overall):.0f}%")
    c2.metric("Tests given", len(m))
    st.markdown(f"**Overall:** {trend_text(overall)}")

    avg = m.groupby("Subject")["Percent"].mean().round(1)
    if len(avg) > 1:
        st.markdown("**Subject-wise average**")
        st.bar_chart(avg, height=200)
        st.caption(f"Needs most attention: {avg.idxmin()} ({avg.min():.0f}%)")

    st.markdown("**Progress by subject**")
    for subj in sorted(m["Subject"].unique()):
        d = m[m["Subject"] == subj].copy()
        d["Label"] = d["Test_Name"] + " (" + d["D"].dt.strftime("%d %b").fillna("") + ")"
        st.markdown(f"**{subj}** · avg {d['Percent'].mean():.0f}% · {trend_text(d['Percent'].tolist())}")
        chart = (
            alt.Chart(d)
            .mark_line(point=True)
            .encode(
                x=alt.X("Label:N", sort=None, title=None),
                y=alt.Y("Percent:Q", scale=alt.Scale(domain=[0, 100]), title="%"),
                tooltip=["Test_Name", "Marks_Obtained", "Total_Marks", "Percent"],
            )
            .properties(height=180)
        )
        st.altair_chart(chart)


# ---------------------------------------------------------------- page
header("Parent Portal")
_, out = st.columns([3, 1])
if out.button("Logout"):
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
st.caption(f"Batch: {kid['Batch']}" + (f" · Session: {kid['Session']}" if kid["Session"].strip() else ""))

t_att, t_fee, t_prog = st.tabs(["📅 Attendance", "💰 Fees", "📈 Progress"])
with t_att:
    attendance_view(sid)
with t_fee:
    fees_view(kid)
with t_prog:
    progress_view(sid)

st.caption("Data refreshes every minute.")
footer()
