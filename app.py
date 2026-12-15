import base64
import re
from datetime import datetime, timedelta, timezone

import gspread
import pandas as pd
import requests
import streamlit as st
from fpdf import FPDF
from google.oauth2.service_account import Credentials

# --- PAGE CONFIGURATION ---
st.set_page_config(
    page_title="VIT Student Project Submission Portal",
    page_icon="🎓",
    layout="wide",
)

# --- CUSTOM COLORFUL THEME & CSS ---
st.markdown(
    """
    <style>
    .stApp {
        background: linear-gradient(135deg, #f0f4ff 0%, #fdf2f8 50%, #f0fdf4 100%);
    }
    .hero-banner {
        background: linear-gradient(120deg, #1e3a8a 0%, #4f46e5 55%, #9333ea 100%);
        padding: 2rem 2rem;
        border-radius: 18px;
        color: #ffffff;
        box-shadow: 0 10px 25px rgba(79, 70, 229, 0.25);
        margin-bottom: 1.5rem;
        text-align: center;
    }
    .hero-banner h1 {
        color: #ffffff !important;
        font-size: 2rem;
        font-weight: 800;
        margin: 0 0 0.4rem 0;
        letter-spacing: -0.5px;
    }
    .hero-banner p {
        color: #e0e7ff;
        font-size: 1rem;
        margin: 0;
    }
    .step-badge-1 {
        display: inline-block;
        background: linear-gradient(90deg, #2563eb, #06b6d4);
        color: white;
        padding: 6px 16px;
        border-radius: 999px;
        font-weight: 700;
        font-size: 0.95rem;
        margin-bottom: 0.8rem;
        box-shadow: 0 4px 10px rgba(37, 99, 235, 0.25);
    }
    .step-badge-2 {
        display: inline-block;
        background: linear-gradient(90deg, #7c3aed, #ec4899);
        color: white;
        padding: 6px 16px;
        border-radius: 999px;
        font-weight: 700;
        font-size: 0.95rem;
        margin-bottom: 0.8rem;
        box-shadow: 0 4px 10px rgba(124, 58, 237, 0.25);
    }
    .verified-card {
        background: linear-gradient(120deg, #059669 0%, #10b981 100%);
        color: #ffffff;
        padding: 1rem 1.4rem;
        border-radius: 14px;
        font-weight: 600;
        box-shadow: 0 6px 16px rgba(16, 185, 129, 0.25);
        margin-top: 0.5rem;
    }
    .receipt-card {
        background: #ffffff;
        border-left: 6px solid #4f46e5;
        border-radius: 14px;
        padding: 1.5rem;
        box-shadow: 0 8px 24px rgba(15, 23, 42, 0.08);
        margin: 1rem 0;
        color: #1e293b;
        line-height: 1.75;
    }
    .receipt-card h3 {
        color: #4f46e5;
        margin-top: 0;
    }
    div.stButton > button[kind="primary"],
    div.stFormSubmitButton > button[kind="primary"],
    div.stDownloadButton > button[kind="primary"] {
        background: linear-gradient(90deg, #4f46e5 0%, #9333ea 100%) !important;
        color: #ffffff !important;
        border: none !important;
        border-radius: 10px !important;
        padding: 0.6rem 1.5rem !important;
        font-weight: 700 !important;
        box-shadow: 0 6px 15px rgba(79, 70, 229, 0.3) !important;
        transition: transform 0.15s ease, box-shadow 0.15s ease !important;
    }
    div.stButton > button[kind="primary"]:hover,
    div.stFormSubmitButton > button[kind="primary"]:hover,
    div.stDownloadButton > button[kind="primary"]:hover {
        transform: translateY(-1px);
        box-shadow: 0 8px 20px rgba(147, 51, 234, 0.4) !important;
    }
    div[data-testid="stForm"] {
        background-color: rgba(255, 255, 255, 0.88);
        border: 1px solid #e0e7ff;
        border-radius: 16px;
        padding: 1.5rem;
        box-shadow: 0 8px 24px rgba(30, 58, 138, 0.06);
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# --- GOOGLE SHEETS & DRIVE AUTHENTICATION ---
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


@st.cache_resource
def init_google_sheet():
    service_account_info = dict(st.secrets["gcp_service_account"])
    service_account_info["private_key"] = service_account_info[
        "private_key"
    ].replace("\\n", "\n")

    creds = Credentials.from_service_account_info(
        service_account_info, scopes=SCOPES
    )
    client = gspread.authorize(creds)
    return client.open("Student Project")


sheet = init_google_sheet()
DRIVE_FOLDER_ID = st.secrets["google"]["drive_folder_id"]
APPS_SCRIPT_URL = st.secrets["google"]["apps_script_url"]

# --- CONSTANTS ---
MAX_PROJECTS_PER_GUIDE = 4
MAX_PDF_SIZE_MB = 5
MAX_PDF_SIZE_BYTES = MAX_PDF_SIZE_MB * 1024 * 1024

SUBMISSION_HEADERS = [
    "Programme",
    "Register_Number",
    "Student_Name",
    "Project_Type",
    "Project_Title",
    "Domain",
    "Guide_Name",
    "Abstract_Link",
]


# --- PDF RECEIPT GENERATOR ---
def generate_receipt_pdf(receipt):
    def safe_text(val):
        return str(val).encode("latin-1", "replace").decode("latin-1")

    pdf = FPDF()
    pdf.add_page()
    pdf.set_auto_page_break(auto=True, margin=15)

    # Top Royal Indigo Banner
    pdf.set_fill_color(49, 46, 129)
    pdf.rect(10, 10, 190, 28, style="F")

    pdf.set_xy(10, 14)
    pdf.set_font("Helvetica", "B", 16)
    pdf.set_text_color(255, 255, 255)
    pdf.cell(190, 9, "STUDENT PROJECT SUBMISSION RECEIPT", ln=True, align="C")

    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(224, 231, 255)
    pdf.cell(
        190,
        7,
        "Official Acknowledgement of Project Guide & Abstract Registration",
        ln=True,
        align="C",
    )

    pdf.ln(10)

    # Status Badge
    pdf.set_fill_color(220, 252, 231)
    pdf.set_text_color(22, 101, 52)
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(
        190,
        9,
        "  STATUS: VERIFIED & RECORDED SUCCESSFULLY",
        border=0,
        ln=True,
        fill=True,
    )
    pdf.ln(6)

    rows = [
        ("Submission Timestamp", safe_text(receipt["timestamp"])),
        ("Programme", safe_text(receipt["programme"])),
        ("Register Number", safe_text(receipt["reg_no"])),
        ("Student Name", safe_text(receipt["name"])),
        ("Project Type", safe_text(receipt["project_type"])),
        ("Project Title", safe_text(receipt["project_title"])),
        ("Project Domain", safe_text(receipt["domain"])),
        ("Assigned Faculty Guide", safe_text(receipt["guide"])),
        ("Uploaded Abstract Link", safe_text(receipt["drive_link"])),
    ]

    left_x = 10
    label_w = 62
    val_w = 128
    line_h = 7
    pad_y = 2.5

    pdf.set_draw_color(203, 213, 225)
    pdf.set_line_width(0.3)

    for idx, (label, value) in enumerate(rows):
        y_top = pdf.get_y()
        bg = (248, 250, 252) if idx % 2 == 0 else (255, 255, 255)

        pdf.set_font("Helvetica", "", 10)
        display_val = (
            "Open Uploaded Abstract PDF on Google Drive"
            if label == "Uploaded Abstract Link"
            else value
        )
        lines = pdf.multi_cell(
            val_w - 6, line_h, display_val, split_only=True
        )
        row_h = max(11, len(lines) * line_h + pad_y * 2)

        pdf.set_fill_color(*bg)
        pdf.rect(left_x, y_top, label_w, row_h, style="DF")
        pdf.rect(left_x + label_w, y_top, val_w, row_h, style="DF")

        pdf.set_xy(left_x + 3, y_top + pad_y)
        pdf.set_font("Helvetica", "B", 10)
        pdf.set_text_color(30, 41, 59)
        pdf.cell(label_w - 6, line_h, label)

        pdf.set_xy(left_x + label_w + 3, y_top + pad_y)
        if label == "Uploaded Abstract Link":
            pdf.set_font("Helvetica", "U", 9)
            pdf.set_text_color(37, 99, 235)
            pdf.cell(
                val_w - 6,
                line_h,
                display_val,
                link=receipt["drive_link"],
            )
        else:
            pdf.set_font("Helvetica", "", 10)
            pdf.set_text_color(15, 23, 42)
            pdf.multi_cell(val_w - 6, line_h, display_val)

        pdf.set_y(y_top + row_h)

    pdf.ln(10)
    pdf.set_font("Helvetica", "I", 9)
    pdf.set_text_color(100, 116, 139)
    pdf.multi_cell(
        190,
        6,
        "Note: This is a system-generated receipt. Please retain a copy for your project review and coordinator verification.",
        align="C",
    )

    return bytes(pdf.output())


# --- HELPER FUNCTIONS ---
def get_submissions_df():
    sub_ws = sheet.worksheet("Submissions")
    records = sub_ws.get_all_records()
    df = pd.DataFrame(records)
    if not df.empty:
        df.columns = df.columns.astype(str).str.strip()
    return df


def check_already_submitted(reg_no):
    sub_df = get_submissions_df()
    if sub_df.empty or "Register_Number" not in sub_df.columns:
        return False
    existing = (
        sub_df["Register_Number"].astype(str).str.strip().str.upper().tolist()
    )
    return reg_no.strip().upper() in existing


@st.cache_data(ttl=10)
def load_available_guides_cached():
    guide_ws = sheet.worksheet("Guide List")
    guides_df = pd.DataFrame(guide_ws.get_all_records())

    if guides_df.empty:
        return []

    guides_df.columns = guides_df.columns.astype(str).str.strip()
    name_col = next(
        (c for c in guides_df.columns if c.lower() in ("guide_name", "name")),
        None,
    )
    count_col = next(
        (
            c
            for c in guides_df.columns
            if c.lower()
            in (
                "max_projects",
                "allocated_projects",
                "allocated_count",
                "count",
            )
        ),
        None,
    )

    if not name_col:
        return []

    guides_df[name_col] = guides_df[name_col].astype(str).str.strip()

    if count_col:
        guides_df["Allocated_Count"] = pd.to_numeric(
            guides_df[count_col], errors="coerce"
        ).fillna(0)
    else:
        guides_df["Allocated_Count"] = 0

    available = guides_df[
        (guides_df[name_col] != "")
        & (guides_df["Allocated_Count"] < MAX_PROJECTS_PER_GUIDE)
    ]
    return available[name_col].tolist()


def load_available_guides(bypass_cache=False):
    if bypass_cache:
        load_available_guides_cached.clear()
    return load_available_guides_cached()


def increment_guide_count(guide_name):
    guide_ws = sheet.worksheet("Guide List")
    headers = [h.strip() for h in guide_ws.row_values(1)]

    name_col_idx = next(
        (
            i + 1
            for i, h in enumerate(headers)
            if h.lower() in ("guide_name", "name")
        ),
        1,
    )
    count_col_idx = next(
        (
            i + 1
            for i, h in enumerate(headers)
            if h.lower()
            in (
                "max_projects",
                "allocated_projects",
                "allocated_count",
                "count",
            )
        ),
        4,
    )

    names = guide_ws.col_values(name_col_idx)
    for row_idx, val in enumerate(names[1:], start=2):
        if val.strip() == guide_name.strip():
            current_val = guide_ws.cell(row_idx, count_col_idx).value
            try:
                current_num = int(float(current_val)) if current_val else 0
            except ValueError:
                current_num = 0
            guide_ws.update_cell(row_idx, count_col_idx, current_num + 1)
            break


@st.cache_data(ttl=300)
def get_programme_df(programme):
    try:
        prog_ws = sheet.worksheet(programme)
        df = pd.DataFrame(prog_ws.get_all_records())
        if not df.empty:
            df.columns = df.columns.astype(str).str.strip()
        return df
    except gspread.WorksheetNotFound:
        return pd.DataFrame()


def normalize_date_str(val):
    s = re.sub(r"[/.\s]", "-", str(val).strip())
    parts = s.split("-")
    if len(parts) == 3:
        if len(parts[0]) == 4:
            parts = [parts[2], parts[1], parts[0]]
        day = parts[0].lstrip("0") or "0"
        month = parts[1].lstrip("0") or "0"
        year = parts[2]
        return f"{day}-{month}-{year}"
    return s


def verify_student_optional_dob(programme, reg_no, dob_input=""):
    df = get_programme_df(programme)
    if df.empty:
        return None, f"Worksheet for **{programme}** not found or empty."

    reg_col = next((c for c in df.columns if "reg" in c.lower()), None)
    name_col = next((c for c in df.columns if "name" in c.lower()), None)
    dob_col = next(
        (
            c
            for c in df.columns
            if any(
                k in c.lower()
                for k in ("dob", "birth", "mobile", "phone", "pin")
            )
        ),
        None,
    )

    if not (reg_col and name_col):
        return (
            None,
            f"Sheet **{programme}** must have Register Number and Name columns.",
        )

    df[reg_col] = df[reg_col].astype(str).str.strip().str.upper()
    match = df[df[reg_col] == reg_no.strip().upper()]
    if match.empty:
        return (
            None,
            f"Register Number **{reg_no}** was not found under **{programme}**.",
        )

    row = match.iloc[0]

    # Validate DOB only if the user entered one AND the sheet has a DOB value
    if dob_input.strip():
        if not dob_col:
            return (
                None,
                f"Sheet **{programme}** does not contain a DOB column to verify against.",
            )
        sheet_dob = str(row[dob_col]).strip()
        if sheet_dob and normalize_date_str(sheet_dob) != normalize_date_str(dob_input):
            return None, "Date of Birth does not match our records."

    return {
        "reg_no": str(row[reg_col]).strip().upper(),
        "name": str(row[name_col]).strip(),
    }, ""


@st.cache_data(ttl=600)
def get_programmes():
    try:
        prog_ws = sheet.worksheet("Programme")
        vals = prog_ws.col_values(1)[1:]
        return [v.strip() for v in vals if v.strip()]
    except Exception:
        return ["MCA", "MIS", "MAG", "MCY", "BIT", "BCS", "BCA", "BYB"]


def validate_pdf(uploaded_file):
    if uploaded_file is None:
        return False, "Please upload your project abstract PDF."
    if uploaded_file.size > MAX_PDF_SIZE_BYTES:
        return False, f"File exceeds the {MAX_PDF_SIZE_MB} MB limit."
    header = uploaded_file.getvalue()[:5]
    if header != b"%PDF-":
        return False, "Invalid PDF file. Please upload a genuine PDF document."
    return True, ""


def sanitize_filename(name):
    return re.sub(r"[^A-Za-z0-9_.-]", "_", name)


def upload_pdf_to_drive(uploaded_file, filename):
    payload = {
        "folder_id": DRIVE_FOLDER_ID,
        "filename": filename,
        "file_base64": base64.b64encode(uploaded_file.getvalue()).decode(
            "utf-8"
        ),
    }
    response = requests.post(APPS_SCRIPT_URL, json=payload, timeout=30)
    response.raise_for_status()
    result = response.json()
    if "link" not in result:
        raise RuntimeError(f"Drive upload failed: {result}")
    return result["link"]


# --- ADMIN ANALYTICS HELPER ---
def build_programme_analytics(programmes, sub_df):
    submitted_regs = set()
    if not sub_df.empty and "Register_Number" in sub_df.columns:
        submitted_regs = set(
            sub_df["Register_Number"].astype(str).str.strip().str.upper()
        )

    summary_rows = []
    non_registered_records = []

    for prog in programmes:
        df = get_programme_df(prog)
        if df.empty:
            summary_rows.append(
                {
                    "Programme": prog,
                    "Total Students": 0,
                    "Registered": 0,
                    "Non-Registered": 0,
                    "Completion %": 0.0,
                }
            )
            continue

        reg_col = next((c for c in df.columns if "reg" in c.lower()), None)
        name_col = next((c for c in df.columns if "name" in c.lower()), None)

        if not reg_col:
            continue

        df[reg_col] = df[reg_col].astype(str).str.strip().str.upper()
        df = df[df[reg_col] != ""].drop_duplicates(subset=[reg_col])

        total_count = len(df)
        is_reg = df[reg_col].isin(submitted_regs)

        reg_df = df[is_reg]
        non_reg_df = df[~is_reg]

        reg_count = len(reg_df)
        non_reg_count = len(non_reg_df)
        pct = round((reg_count / total_count) * 100, 1) if total_count > 0 else 0.0

        summary_rows.append(
            {
                "Programme": prog,
                "Total Students": total_count,
                "Registered": reg_count,
                "Non-Registered": non_reg_count,
                "Completion %": pct,
            }
        )

        for _, row in non_reg_df.iterrows():
            non_registered_records.append(
                {
                    "Programme": prog,
                    "Register_Number": row[reg_col],
                    "Student_Name": str(row[name_col]).strip() if name_col else "N/A",
                }
            )

    summary_df = pd.DataFrame(summary_rows)
    non_reg_all_df = pd.DataFrame(non_registered_records)
    return summary_df, non_reg_all_df


# --- SESSION STATE INITIALIZATION ---
defaults = {
    "verified": False,
    "student_info": None,
    "selected_programme": None,
    "submitted": False,
    "receipt_data": None,
    "admin_logged_in": False,
}
for k, v in defaults.items():
    if k not in st.session_state:
        st.session_state[k] = v


# --- SIDEBAR NAVIGATION ---
with st.sidebar:
    st.markdown("### 🧭 Portal Navigation")
    portal_mode = st.radio(
        "Select Portal",
        ["🎓 Student Portal", "🔐 Admin Dashboard"],
        label_visibility="collapsed",
    )

    if portal_mode == "🔐 Admin Dashboard" and st.session_state.admin_logged_in:
        st.success("Logged in as Admin")
        if st.button("🔄 Refresh Sheet Data"):
            st.cache_data.clear()
            st.rerun()
        if st.button("🚪 Logout"):
            st.session_state.admin_logged_in = False
            st.rerun()


# =====================================================================
# VIEW 1: ADMIN DASHBOARD
# =====================================================================
if portal_mode == "🔐 Admin Dashboard":
    st.markdown(
        """
        <div class="hero-banner">
            <h1>🔐 Coordinator Admin Dashboard</h1>
            <p>Monitor programme-wise registrations, pending students, and uploaded abstracts.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # --- ADMIN LOGIN GATE ---
    if not st.session_state.admin_logged_in:
        col_l, col_c, col_r = st.columns([1, 2, 1])
        with col_c:
            with st.form("admin_login_form"):
                st.subheader("Administrator Sign In")
                admin_user = st.text_input("Username")
                admin_pass = st.text_input("Password", type="password")
                login_btn = st.form_submit_button("🔓 Login", type="primary")

            if login_btn:
                expected_user = st.secrets["admin"]["username"]
                expected_pass = st.secrets["admin"]["password"]
                if admin_user == expected_user and admin_pass == expected_pass:
                    st.session_state.admin_logged_in = True
                    st.rerun()
                else:
                    st.error("Invalid admin username or password.")
    else:
        programmes = get_programmes()
        sub_df = get_submissions_df()
        summary_df, non_reg_all_df = build_programme_analytics(programmes, sub_df)

        total_students = int(summary_df["Total Students"].sum())
        total_registered = int(summary_df["Registered"].sum())
        total_non_registered = int(summary_df["Non-Registered"].sum())
        overall_pct = (
            round((total_registered / total_students) * 100, 1)
            if total_students > 0
            else 0.0
        )

        # KPI Cards
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("👥 Total Students", total_students)
        m2.metric("✅ Registered", total_registered)
        m3.metric("⏳ Non-Registered", total_non_registered)
        m4.metric("📈 Overall Completion", f"{overall_pct}%")

        st.markdown("---")

        # Programme-wise Summary Table + Chart
        col_tbl, col_cht = st.columns([1.2, 1])
        with col_tbl:
            st.subheader("📊 Programme-Wise Summary")
            st.dataframe(
                summary_df,
                use_container_width=True,
                hide_index=True,
            )

        with col_cht:
            st.subheader("📉 Registered vs Non-Registered")
            if not summary_df.empty:
                chart_df = summary_df.set_index("Programme")[
                    ["Registered", "Non-Registered"]
                ]
                st.bar_chart(chart_df, color=["#10b981", "#f43f5e"])

        st.markdown("---")

        # Detailed Tabs: Registered vs Non-Registered Students
        tab_reg, tab_non_reg = st.tabs(
            [
                f"✅ Registered Students ({total_registered})",
                f"⏳ Non-Registered Students ({total_non_registered})",
            ]
        )

        with tab_reg:
            prog_filter_reg = st.selectbox(
                "Filter Registered Students by Programme",
                ["All Programmes"] + programmes,
                key="filter_reg",
            )
            if sub_df.empty:
                st.info("No student submissions recorded yet.")
            else:
                filtered_reg = (
                    sub_df
                    if prog_filter_reg == "All Programmes"
                    else sub_df[
                        sub_df["Programme"].astype(str).str.strip()
                        == prog_filter_reg
                    ]
                )
                st.dataframe(
                    filtered_reg,
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "Abstract_Link": st.column_config.LinkColumn(
                            "Abstract PDF",
                            display_text="Open PDF ↗",
                        )
                    },
                )
                st.download_button(
                    label="⬇️ Download Registered List (CSV)",
                    data=filtered_reg.to_csv(index=False).encode("utf-8"),
                    file_name=f"Registered_{prog_filter_reg}.csv",
                    mime="text/csv",
                )

        with tab_non_reg:
            prog_filter_non = st.selectbox(
                "Filter Non-Registered Students by Programme",
                ["All Programmes"] + programmes,
                key="filter_non_reg",
            )
            if non_reg_all_df.empty:
                st.success("All students across all programmes have registered!")
            else:
                filtered_non_reg = (
                    non_reg_all_df
                    if prog_filter_non == "All Programmes"
                    else non_reg_all_df[
                        non_reg_all_df["Programme"] == prog_filter_non
                    ]
                )
                st.dataframe(
                    filtered_non_reg, use_container_width=True, hide_index=True
                )
                st.download_button(
                    label="⬇️ Download Non-Registered List (CSV)",
                    data=filtered_non_reg.to_csv(index=False).encode("utf-8"),
                    file_name=f"Non_Registered_{prog_filter_non}.csv",
                    mime="text/csv",
                )


# =====================================================================
# VIEW 2: STUDENT PORTAL
# =====================================================================
else:
    st.markdown(
        """
        <div class="hero-banner">
            <h1>🎓 Student Project Submission Portal</h1>
            <p>Verify your identity, select your faculty guide, and upload your project abstract in seconds.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # --- STEP 1: STUDENT VERIFICATION ---
    st.markdown(
        '<span class="step-badge-1">STEP 1 • STUDENT VERIFICATION</span>',
        unsafe_allow_html=True,
    )

    programmes = get_programmes()

    col1, col2, col3 = st.columns(3)
    with col1:
        programme = st.selectbox(
            "Programme",
            programmes,
            disabled=st.session_state.verified,
        )
    with col2:
        reg_no = (
            st.text_input(
                "Register Number *",
                placeholder="e.g., 24MCA0001",
                disabled=st.session_state.verified,
            )
            .strip()
            .upper()
        )
    with col3:
        dob = st.text_input(
            "Date of Birth (Optional)",
            placeholder="DD-MM-YYYY (if applicable)",
            disabled=st.session_state.verified,
        ).strip()

    if not st.session_state.verified:
        if st.button("✨ Verify Identity", type="primary"):
            if not reg_no:
                st.error("Please enter your Register Number.")
            elif check_already_submitted(reg_no):
                st.error(
                    f"Register Number **{reg_no}** has already submitted a project. Multiple submissions are not allowed."
                )
            else:
                student, err = verify_student_optional_dob(programme, reg_no, dob)
                if err:
                    st.error(err)
                else:
                    st.session_state.verified = True
                    st.session_state.student_info = student
                    st.session_state.selected_programme = programme
                    st.rerun()
    else:
        student = st.session_state.student_info
        st.markdown(
            f"""
            <div class="verified-card">
                ✅ Verified Student: <strong>{student['name']}</strong> ({student['reg_no']}) &nbsp;|&nbsp; Programme: <strong>{st.session_state.selected_programme}</strong>
            </div>
            """,
            unsafe_allow_html=True,
        )

    # --- STEP 2: PROJECT SUBMISSION FORM ---
    if st.session_state.verified:
        st.markdown("<br>", unsafe_allow_html=True)
        st.markdown(
            '<span class="step-badge-2">STEP 2 • PROJECT DETAILS & ABSTRACT UPLOAD</span>',
            unsafe_allow_html=True,
        )

        if st.session_state.submitted and st.session_state.receipt_data:
            r = st.session_state.receipt_data
            st.balloons()
            st.success("🎉 Your project submission has been recorded successfully!")

            st.markdown(
                f"""
                <div class="receipt-card">
                    <h3>📄 Official Submission Receipt</h3>
                    <strong>Submitted At (IST):</strong> {r['timestamp']}<br>
                    <strong>Programme:</strong> {r['programme']}<br>
                    <strong>Register Number:</strong> {r['reg_no']}<br>
                    <strong>Student Name:</strong> {r['name']}<br>
                    <strong>Project Type:</strong> {r['project_type']}<br>
                    <strong>Project Title:</strong> {r['project_title']}<br>
                    <strong>Domain:</strong> {r['domain']}<br>
                    <strong>Assigned Guide:</strong> {r['guide']}<br>
                    <strong>Abstract PDF:</strong> <a href="{r['drive_link']}" target="_blank">View Uploaded PDF on Google Drive ↗</a>
                </div>
                """,
                unsafe_allow_html=True,
            )

            pdf_bytes = generate_receipt_pdf(r)

            st.download_button(
                label="⬇️ Download Official Receipt (PDF)",
                data=pdf_bytes,
                file_name=f"Receipt_{r['reg_no']}.pdf",
                mime="application/pdf",
                type="primary",
            )
        else:
            available_guides = load_available_guides(bypass_cache=False)

            if not available_guides:
                st.warning(
                    "No guides currently have available slots. Please contact your project coordinator."
                )
            else:
                with st.form("project_submission_form"):
                    project_type = st.radio(
                        "🏷️ Project Type",
                        options=["In-House", "Internship"],
                        horizontal=True,
                    )

                    project_title = st.text_input(
                        "📌 Project Title",
                        placeholder="Enter your complete project title",
                    ).strip()

                    domain = st.text_input(
                        "💡 Project Domain",
                        placeholder="e.g., Artificial Intelligence, Cybersecurity, Cloud Computing",
                    ).strip()

                    selected_guide = st.selectbox(
                        "👩‍🏫 Select Project Guide (Only guides with available slots are shown)",
                        available_guides,
                    )

                    abstract_pdf = st.file_uploader(
                        f"📎 Upload Project Abstract (PDF only, max {MAX_PDF_SIZE_MB} MB)",
                        type=["pdf"],
                    )

                    submit_btn = st.form_submit_button(
                        "🚀 Submit Project", type="primary"
                    )

                if submit_btn:
                    student = st.session_state.student_info
                    prog = st.session_state.selected_programme

                    is_valid_pdf, pdf_err = validate_pdf(abstract_pdf)
                    if not project_title or not domain:
                        st.error("Please fill in both Project Title and Domain.")
                    elif not is_valid_pdf:
                        st.error(pdf_err)
                    elif check_already_submitted(student["reg_no"]):
                        st.error(
                            "A submission already exists for your Register Number."
                        )
                    else:
                        fresh_guides = load_available_guides(bypass_cache=True)
                        if selected_guide not in fresh_guides:
                            st.error(
                                f"**{selected_guide}** just reached maximum capacity ({MAX_PROJECTS_PER_GUIDE} projects). Please select another guide."
                            )
                        else:
                            with st.spinner(
                                "Uploading abstract PDF and saving submission..."
                            ):
                                try:
                                    saved_filename = sanitize_filename(
                                        f"{prog}_{student['reg_no']}_{student['name']}.pdf"
                                    )
                                    drive_link = upload_pdf_to_drive(
                                        abstract_pdf, saved_filename
                                    )

                                    sub_ws = sheet.worksheet("Submissions")
                                    existing_headers = sub_ws.row_values(1)
                                    if not existing_headers:
                                        sub_ws.append_row(SUBMISSION_HEADERS)

                                    row_data = [
                                        prog,
                                        student["reg_no"],
                                        student["name"],
                                        project_type,
                                        project_title,
                                        domain,
                                        selected_guide,
                                        drive_link,
                                    ]
                                    sub_ws.append_row(row_data)

                                    increment_guide_count(selected_guide)
                                    load_available_guides_cached.clear()

                                    ist_now = datetime.now(
                                        timezone(timedelta(hours=5, minutes=30))
                                    ).strftime("%d-%b-%Y %I:%M:%S %p IST")

                                    st.session_state.receipt_data = {
                                        "timestamp": ist_now,
                                        "programme": prog,
                                        "reg_no": student["reg_no"],
                                        "name": student["name"],
                                        "project_type": project_type,
                                        "project_title": project_title,
                                        "domain": domain,
                                        "guide": selected_guide,
                                        "drive_link": drive_link,
                                    }
                                    st.session_state.submitted = True
                                    st.rerun()
                                except Exception as e:
                                    st.error(f"Submission failed: {e}")
                            
"""--------------------------------without upload------------------------------------------
            from datetime import datetime, timedelta, timezone

import gspread
import pandas as pd
import streamlit as st
from fpdf import FPDF
from google.oauth2.service_account import Credentials

# --- PAGE CONFIGURATION ---
st.set_page_config(
    page_title="VIT Student Project Submission Portal",
    page_icon="🎓",
    layout="centered",
)

# --- CUSTOM COLORFUL THEME & CSS ---
st.markdown(
    """
    <style>
    .stApp {
        background: linear-gradient(135deg, #f0f4ff 0%, #fdf2f8 50%, #f0fdf4 100%);
    }
    .hero-banner {
        background: linear-gradient(120deg, #1e3a8a 0%, #4f46e5 55%, #9333ea 100%);
        padding: 2rem 2rem;
        border-radius: 18px;
        color: #ffffff;
        box-shadow: 0 10px 25px rgba(79, 70, 229, 0.25);
        margin-bottom: 1.5rem;
        text-align: center;
    }
    .hero-banner h1 {
        color: #ffffff !important;
        font-size: 2rem;
        font-weight: 800;
        margin: 0 0 0.4rem 0;
        letter-spacing: -0.5px;
    }
    .hero-banner p {
        color: #e0e7ff;
        font-size: 1rem;
        margin: 0;
    }
    .step-badge-1 {
        display: inline-block;
        background: linear-gradient(90deg, #2563eb, #06b6d4);
        color: white;
        padding: 6px 16px;
        border-radius: 999px;
        font-weight: 700;
        font-size: 0.95rem;
        margin-bottom: 0.8rem;
        box-shadow: 0 4px 10px rgba(37, 99, 235, 0.25);
    }
    .step-badge-2 {
        display: inline-block;
        background: linear-gradient(90deg, #7c3aed, #ec4899);
        color: white;
        padding: 6px 16px;
        border-radius: 999px;
        font-weight: 700;
        font-size: 0.95rem;
        margin-bottom: 0.8rem;
        box-shadow: 0 4px 10px rgba(124, 58, 237, 0.25);
    }
    .verified-card {
        background: linear-gradient(120deg, #059669 0%, #10b981 100%);
        color: #ffffff;
        padding: 1rem 1.4rem;
        border-radius: 14px;
        font-weight: 600;
        box-shadow: 0 6px 16px rgba(16, 185, 129, 0.25);
        margin-top: 0.5rem;
    }
    .receipt-card {
        background: #ffffff;
        border-left: 6px solid #4f46e5;
        border-radius: 14px;
        padding: 1.5rem;
        box-shadow: 0 8px 24px rgba(15, 23, 42, 0.08);
        margin: 1rem 0;
        color: #1e293b;
        line-height: 1.75;
    }
    .receipt-card h3 {
        color: #4f46e5;
        margin-top: 0;
    }
    div.stButton > button[kind="primary"],
    div.stFormSubmitButton > button[kind="primary"],
    div.stDownloadButton > button[kind="primary"] {
        background: linear-gradient(90deg, #4f46e5 0%, #9333ea 100%) !important;
        color: #ffffff !important;
        border: none !important;
        border-radius: 10px !important;
        padding: 0.6rem 1.5rem !important;
        font-weight: 700 !important;
        box-shadow: 0 6px 15px rgba(79, 70, 229, 0.3) !important;
        transition: transform 0.15s ease, box-shadow 0.15s ease !important;
    }
    div.stButton > button[kind="primary"]:hover,
    div.stFormSubmitButton > button[kind="primary"]:hover,
    div.stDownloadButton > button[kind="primary"]:hover {
        transform: translateY(-1px);
        box-shadow: 0 8px 20px rgba(147, 51, 234, 0.4) !important;
    }
    div[data-testid="stForm"] {
        background-color: rgba(255, 255, 255, 0.88);
        border: 1px solid #e0e7ff;
        border-radius: 16px;
        padding: 1.5rem;
        box-shadow: 0 8px 24px rgba(30, 58, 138, 0.06);
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# --- GOOGLE SHEETS AUTHENTICATION ---
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


@st.cache_resource
def init_google_sheet():
    service_account_info = dict(st.secrets["gcp_service_account"])
    service_account_info["private_key"] = service_account_info[
        "private_key"
    ].replace("\\n", "\n")

    creds = Credentials.from_service_account_info(
        service_account_info, scopes=SCOPES
    )
    client = gspread.authorize(creds)
    return client.open("Student Project")


sheet = init_google_sheet()

# --- CONSTANTS ---
MAX_PROJECTS_PER_GUIDE = 4

SUBMISSION_HEADERS = [
    "Programme",
    "Register_Number",
    "Student_Name",
    "Project_Type",
    "Project_Title",
    "Domain",
    "Guide_Name",
]


# --- PDF RECEIPT GENERATOR ---
def generate_receipt_pdf(receipt):
    def safe_text(val):
        return str(val).encode("latin-1", "replace").decode("latin-1")

    pdf = FPDF()
    pdf.add_page()
    pdf.set_auto_page_break(auto=True, margin=15)

    # Top Royal Indigo Banner
    pdf.set_fill_color(49, 46, 129)
    pdf.rect(10, 10, 190, 28, style="F")

    pdf.set_xy(10, 14)
    pdf.set_font("Helvetica", "B", 16)
    pdf.set_text_color(255, 255, 255)
    pdf.cell(190, 9, "STUDENT PROJECT SUBMISSION RECEIPT", ln=True, align="C")

    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(224, 231, 255)
    pdf.cell(
        190,
        7,
        "Official Acknowledgement of Project Guide Registration",
        ln=True,
        align="C",
    )

    pdf.ln(10)

    # Status Badge
    pdf.set_fill_color(220, 252, 231)
    pdf.set_text_color(22, 101, 52)
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(
        190,
        9,
        "  STATUS: VERIFIED & RECORDED SUCCESSFULLY",
        border=0,
        ln=True,
        fill=True,
    )
    pdf.ln(6)

    rows = [
        ("Submission Timestamp", safe_text(receipt["timestamp"])),
        ("Programme", safe_text(receipt["programme"])),
        ("Register Number", safe_text(receipt["reg_no"])),
        ("Student Name", safe_text(receipt["name"])),
        ("Project Type", safe_text(receipt["project_type"])),
        ("Project Title", safe_text(receipt["project_title"])),
        ("Project Domain", safe_text(receipt["domain"])),
        ("Assigned Faculty Guide", safe_text(receipt["guide"])),
    ]

    left_x = 10
    label_w = 62
    val_w = 128
    line_h = 7
    pad_y = 2.5

    pdf.set_draw_color(203, 213, 225)
    pdf.set_line_width(0.3)

    for idx, (label, value) in enumerate(rows):
        y_top = pdf.get_y()
        bg = (248, 250, 252) if idx % 2 == 0 else (255, 255, 255)

        pdf.set_font("Helvetica", "", 10)
        lines = pdf.multi_cell(val_w - 6, line_h, value, split_only=True)
        row_h = max(11, len(lines) * line_h + pad_y * 2)

        pdf.set_fill_color(*bg)
        pdf.rect(left_x, y_top, label_w, row_h, style="DF")
        pdf.rect(left_x + label_w, y_top, val_w, row_h, style="DF")

        pdf.set_xy(left_x + 3, y_top + pad_y)
        pdf.set_font("Helvetica", "B", 10)
        pdf.set_text_color(30, 41, 59)
        pdf.cell(label_w - 6, line_h, label)

        pdf.set_xy(left_x + label_w + 3, y_top + pad_y)
        pdf.set_font("Helvetica", "", 10)
        pdf.set_text_color(15, 23, 42)
        pdf.multi_cell(val_w - 6, line_h, value)

        pdf.set_y(y_top + row_h)

    pdf.ln(10)
    pdf.set_font("Helvetica", "I", 9)
    pdf.set_text_color(100, 116, 139)
    pdf.multi_cell(
        190,
        6,
        "Note: This is a system-generated receipt. Please retain a copy for your project review and coordinator verification.",
        align="C",
    )

    return bytes(pdf.output())


# --- HELPER FUNCTIONS ---
def get_submissions_df():
    sub_ws = sheet.worksheet("Submissions")
    records = sub_ws.get_all_records()
    df = pd.DataFrame(records)
    if not df.empty:
        df.columns = df.columns.astype(str).str.strip()
    return df


def check_already_submitted(reg_no):
    sub_df = get_submissions_df()
    if sub_df.empty or "Register_Number" not in sub_df.columns:
        return False
    existing = (
        sub_df["Register_Number"].astype(str).str.strip().str.upper().tolist()
    )
    return reg_no.strip().upper() in existing


@st.cache_data(ttl=10)
def load_available_guides_cached():
    guide_ws = sheet.worksheet("Guide List")
    guides_df = pd.DataFrame(guide_ws.get_all_records())

    if guides_df.empty:
        return []

    guides_df.columns = guides_df.columns.astype(str).str.strip()
    name_col = next(
        (c for c in guides_df.columns if c.lower() in ("guide_name", "name")),
        None,
    )
    count_col = next(
        (
            c
            for c in guides_df.columns
            if c.lower()
            in (
                "max_projects",
                "allocated_projects",
                "allocated_count",
                "count",
            )
        ),
        None,
    )

    if not name_col:
        return []

    guides_df[name_col] = guides_df[name_col].astype(str).str.strip()

    if count_col:
        guides_df["Allocated_Count"] = pd.to_numeric(
            guides_df[count_col], errors="coerce"
        ).fillna(0)
    else:
        guides_df["Allocated_Count"] = 0

    available = guides_df[
        (guides_df[name_col] != "")
        & (guides_df["Allocated_Count"] < MAX_PROJECTS_PER_GUIDE)
    ]
    return available[name_col].tolist()


def load_available_guides(bypass_cache=False):
    if bypass_cache:
        load_available_guides_cached.clear()
    return load_available_guides_cached()


def increment_guide_count(guide_name):
    guide_ws = sheet.worksheet("Guide List")
    headers = [h.strip() for h in guide_ws.row_values(1)]

    name_col_idx = next(
        (
            i + 1
            for i, h in enumerate(headers)
            if h.lower() in ("guide_name", "name")
        ),
        1,
    )
    count_col_idx = next(
        (
            i + 1
            for i, h in enumerate(headers)
            if h.lower()
            in (
                "max_projects",
                "allocated_projects",
                "allocated_count",
                "count",
            )
        ),
        4,
    )

    names = guide_ws.col_values(name_col_idx)
    for row_idx, val in enumerate(names[1:], start=2):
        if val.strip() == guide_name.strip():
            current_val = guide_ws.cell(row_idx, count_col_idx).value
            try:
                current_num = int(float(current_val)) if current_val else 0
            except ValueError:
                current_num = 0
            guide_ws.update_cell(row_idx, count_col_idx, current_num + 1)
            break


@st.cache_data(ttl=300)
def get_programme_df(programme):
    try:
        prog_ws = sheet.worksheet(programme)
        df = pd.DataFrame(prog_ws.get_all_records())
        if not df.empty:
            df.columns = df.columns.astype(str).str.strip()
        return df
    except gspread.WorksheetNotFound:
        return pd.DataFrame()


def verify_student(programme, reg_no):
    df = get_programme_df(programme)
    if df.empty:
        return None, f"Worksheet for **{programme}** not found or empty."

    reg_col = next((c for c in df.columns if "reg" in c.lower()), None)
    name_col = next((c for c in df.columns if "name" in c.lower()), None)

    if not (reg_col and name_col):
        return (
            None,
            f"Sheet **{programme}** must have Register Number and Name columns.",
        )

    df[reg_col] = df[reg_col].astype(str).str.strip().str.upper()
    match = df[df[reg_col] == reg_no.strip().upper()]
    if match.empty:
        return (
            None,
            f"Register Number **{reg_no}** was not found under **{programme}**.",
        )

    row = match.iloc[0]
    return {
        "reg_no": str(row[reg_col]).strip().upper(),
        "name": str(row[name_col]).strip(),
    }, ""


@st.cache_data(ttl=600)
def get_programmes():
    try:
        prog_ws = sheet.worksheet("Programme")
        vals = prog_ws.col_values(1)[1:]
        return [v.strip() for v in vals if v.strip()]
    except Exception:
        return ["MCA", "MIS", "MAG", "MCY", "BIT", "BCS", "BCA", "BYB"]


# --- SESSION STATE INITIALIZATION ---
defaults = {
    "verified": False,
    "student_info": None,
    "selected_programme": None,
    "submitted": False,
    "receipt_data": None,
}
for k, v in defaults.items():
    if k not in st.session_state:
        st.session_state[k] = v


# --- COLORFUL HERO HEADER ---
st.markdown(
    """
    <div class="hero-banner">
        <h1>🎓 Student Project Submission Portal</h1>
        <p>Verify your identity and select your faculty guide in seconds.</p>
    </div>
    """,
    unsafe_allow_html=True,
)

# --- STEP 1: STUDENT VERIFICATION ---
st.markdown(
    '<span class="step-badge-1">STEP 1 • STUDENT VERIFICATION</span>',
    unsafe_allow_html=True,
)

programmes = get_programmes()

col1, col2 = st.columns(2)
with col1:
    programme = st.selectbox(
        "Programme",
        programmes,
        disabled=st.session_state.verified,
    )
with col2:
    reg_no = (
        st.text_input(
            "Register Number",
            placeholder="e.g., 24MCA0001",
            disabled=st.session_state.verified,
        )
        .strip()
        .upper()
    )

if not st.session_state.verified:
    if st.button("✨ Verify Identity", type="primary"):
        if not reg_no:
            st.error("Please enter your Register Number.")
        elif check_already_submitted(reg_no):
            st.error(
                f"Register Number **{reg_no}** has already submitted a project. Multiple submissions are not allowed."
            )
        else:
            student, err = verify_student(programme, reg_no)
            if err:
                st.error(err)
            else:
                st.session_state.verified = True
                st.session_state.student_info = student
                st.session_state.selected_programme = programme
                st.rerun()
else:
    student = st.session_state.student_info
    st.markdown(
        f"""
        <div class="verified-card">
            ✅ Verified Student: <strong>{student['name']}</strong> ({student['reg_no']}) &nbsp;|&nbsp; Programme: <strong>{st.session_state.selected_programme}</strong>
        </div>
        """,
        unsafe_allow_html=True,
    )

# --- STEP 2: PROJECT SUBMISSION FORM ---
if st.session_state.verified:
    st.markdown("<br>", unsafe_allow_html=True)
    st.markdown(
        '<span class="step-badge-2">STEP 2 • PROJECT DETAILS</span>',
        unsafe_allow_html=True,
    )

    if st.session_state.submitted and st.session_state.receipt_data:
        r = st.session_state.receipt_data
        st.balloons()
        st.success("🎉 Your project submission has been recorded successfully!")

        st.markdown(
            f"""
            <div class="receipt-card">
                <h3>📄 Official Submission Receipt</h3>
                <strong>Submitted At (IST):</strong> {r['timestamp']}<br>
                <strong>Programme:</strong> {r['programme']}<br>
                <strong>Register Number:</strong> {r['reg_no']}<br>
                <strong>Student Name:</strong> {r['name']}<br>
                <strong>Project Type:</strong> {r['project_type']}<br>
                <strong>Project Title:</strong> {r['project_title']}<br>
                <strong>Domain:</strong> {r['domain']}<br>
                <strong>Assigned Guide:</strong> {r['guide']}
            </div>
            """,
            unsafe_allow_html=True,
        )

        pdf_bytes = generate_receipt_pdf(r)

        st.download_button(
            label="⬇️ Download Official Receipt (PDF)",
            data=pdf_bytes,
            file_name=f"Receipt_{r['reg_no']}.pdf",
            mime="application/pdf",
            type="primary",
        )
    else:
        available_guides = load_available_guides(bypass_cache=False)

        if not available_guides:
            st.warning(
                "No guides currently have available slots. Please contact your project coordinator."
            )
        else:
            with st.form("project_submission_form"):
                project_type = st.radio(
                    "🏷️ Project Type",
                    options=["In-House", "Internship"],
                    horizontal=True,
                )

                project_title = st.text_input(
                    "📌 Project Title",
                    placeholder="Enter your complete project title",
                ).strip()

                domain = st.text_input(
                    "💡 Project Domain",
                    placeholder="e.g., Artificial Intelligence, Cybersecurity, Cloud Computing",
                ).strip()

                selected_guide = st.selectbox(
                    "👩‍🏫 Select Project Guide (Only guides with available slots are shown)",
                    available_guides,
                )

                submit_btn = st.form_submit_button(
                    "🚀 Submit Project", type="primary"
                )

            if submit_btn:
                student = st.session_state.student_info
                prog = st.session_state.selected_programme

                if not project_title or not domain:
                    st.error("Please fill in both Project Title and Domain.")
                elif check_already_submitted(student["reg_no"]):
                    st.error(
                        "A submission already exists for your Register Number."
                    )
                else:
                    fresh_guides = load_available_guides(bypass_cache=True)
                    if selected_guide not in fresh_guides:
                        st.error(
                            f"**{selected_guide}** just reached maximum capacity ({MAX_PROJECTS_PER_GUIDE} projects). Please select another guide."
                        )
                    else:
                        with st.spinner("Saving submission..."):
                            try:
                                sub_ws = sheet.worksheet("Submissions")
                                existing_headers = sub_ws.row_values(1)
                                if not existing_headers:
                                    sub_ws.append_row(SUBMISSION_HEADERS)

                                row_data = [
                                    prog,
                                    student["reg_no"],
                                    student["name"],
                                    project_type,
                                    project_title,
                                    domain,
                                    selected_guide,
                                ]
                                sub_ws.append_row(row_data)

                                increment_guide_count(selected_guide)
                                load_available_guides_cached.clear()

                                ist_now = datetime.now(
                                    timezone(timedelta(hours=5, minutes=30))
                                ).strftime("%d-%b-%Y %I:%M:%S %p IST")

                                st.session_state.receipt_data = {
                                    "timestamp": ist_now,
                                    "programme": prog,
                                    "reg_no": student["reg_no"],
                                    "name": student["name"],
                                    "project_type": project_type,
                                    "project_title": project_title,
                                    "domain": domain,
                                    "guide": selected_guide,
                                }
                                st.session_state.submitted = True
                                st.rerun()
                            except Exception as e:
                                st.error(f"Submission failed: {e}")"""
