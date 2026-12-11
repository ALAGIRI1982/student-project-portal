import base64
import re
from datetime import datetime, timedelta, timezone

import gspread
import pandas as pd
import requests
import streamlit as st
from google.oauth2.service_account import Credentials

# --- PAGE CONFIGURATION ---
st.set_page_config(
    page_title="Student Project Submission Portal",
    page_icon="🎓",
    layout="centered",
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
MAX_PROJECTS_PER_GUIDE = 4  # Maximum projects allowed per faculty member
MAX_PDF_SIZE_MB = 5
MAX_PDF_SIZE_BYTES = MAX_PDF_SIZE_MB * 1024 * 1024

SUBMISSION_HEADERS = [
    "Programme",
    "Register_Number",
    "Student_Name",
    "Project_Title",
    "Domain",
    "Guide_Name",
    "Abstract_Link",
]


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
        # Handle YYYY-MM-DD from Google Sheets
        if len(parts[0]) == 4:
            parts = [parts[2], parts[1], parts[0]]
        # Strip leading zeros so 06 and 6 both match
        day = parts[0].lstrip("0") or "0"
        month = parts[1].lstrip("0") or "0"
        year = parts[2]
        return f"{day}-{month}-{year}"
    return s


def verify_student_dob(programme, reg_no, dob_input):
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

    if not (reg_col and name_col and dob_col):
        return (
            None,
            f"Sheet **{programme}** must have Register Number, Name, and DOB columns.",
        )

    df[reg_col] = df[reg_col].astype(str).str.strip().str.upper()
    match = df[df[reg_col] == reg_no.strip().upper()]
    if match.empty:
        return (
            None,
            f"Register Number **{reg_no}** was not found under **{programme}**.",
        )

    row = match.iloc[0]
    if normalize_date_str(row[dob_col]) != normalize_date_str(dob_input):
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


# --- UI HEADER ---
st.title("🎓 Student Project Submission Portal")
st.markdown(
    "Verify your student identity using your Register Number and Date of Birth to submit your project details."
)
st.divider()

# --- STEP 1: STUDENT VERIFICATION ---
st.subheader("Step 1: Student Verification")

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
            "Register Number",
            placeholder="e.g., 24MCA0001",
            disabled=st.session_state.verified,
        )
        .strip()
        .upper()
    )
with col3:
    dob = st.text_input(
        "Date of Birth (DD-MM-YYYY)",
        placeholder="e.g., 15-08-2003",
        disabled=st.session_state.verified,
    ).strip()

if not st.session_state.verified:
    if st.button("Verify Identity", type="primary"):
        if not reg_no or not dob:
            st.error("Please enter both your Register Number and Date of Birth.")
        elif check_already_submitted(reg_no):
            st.error(
                f"Register Number **{reg_no}** has already submitted a project. Multiple submissions are not allowed."
            )
        else:
            student, err = verify_student_dob(programme, reg_no, dob)
            if err:
                st.error(err)
            else:
                st.session_state.verified = True
                st.session_state.student_info = student
                st.session_state.selected_programme = programme
                st.rerun()
else:
    student = st.session_state.student_info
    st.success(
        f"Verified: **{student['name']}** ({student['reg_no']}) | **{st.session_state.selected_programme}**"
    )

# --- STEP 2: PROJECT SUBMISSION FORM ---
if st.session_state.verified:
    st.divider()
    st.subheader("Step 2: Project Details & Abstract Upload")

    if st.session_state.submitted and st.session_state.receipt_data:
        r = st.session_state.receipt_data
        st.balloons()
        st.success("Your project submission has been recorded successfully!")

        st.markdown("### 📄 Submission Receipt")
        st.info(
            f"**Submitted At (IST):** {r['timestamp']}  \n"
            f"**Programme:** {r['programme']}  \n"
            f"**Register Number:** {r['reg_no']}  \n"
            f"**Student Name:** {r['name']}  \n"
            f"**Project Title:** {r['project_title']}  \n"
            f"**Domain:** {r['domain']}  \n"
            f"**Assigned Guide:** {r['guide']}  \n"
            f"**Abstract PDF:** [View Uploaded File]({r['drive_link']})"
        )

        receipt_text = (
            "=========================================\n"
            "  STUDENT PROJECT SUBMISSION RECEIPT\n"
            "=========================================\n"
            f"Submitted At    : {r['timestamp']}\n"
            f"Programme       : {r['programme']}\n"
            f"Register Number : {r['reg_no']}\n"
            f"Student Name    : {r['name']}\n"
            f"Project Title   : {r['project_title']}\n"
            f"Domain          : {r['domain']}\n"
            f"Assigned Guide  : {r['guide']}\n"
            f"Abstract Link   : {r['drive_link']}\n"
            "=========================================\n"
        )

        st.download_button(
            label="⬇️ Download Receipt (.txt)",
            data=receipt_text,
            file_name=f"Receipt_{r['reg_no']}.txt",
            mime="text/plain",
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
                project_title = st.text_input(
                    "Project Title",
                    placeholder="Enter your complete project title",
                ).strip()

                domain = st.text_input(
                    "Project Domain",
                    placeholder="e.g., Artificial Intelligence, Cybersecurity, Cloud Computing",
                ).strip()

                selected_guide = st.selectbox(
                    "Select Project Guide (Only guides with available slots are shown)",
                    available_guides,
                )

                abstract_pdf = st.file_uploader(
                    f"Upload Project Abstract (PDF only, max {MAX_PDF_SIZE_MB} MB)",
                    type=["pdf"],
                )

                submit_btn = st.form_submit_button(
                    "Submit Project", type="primary"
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
                                    "project_title": project_title,
                                    "domain": domain,
                                    "guide": selected_guide,
                                    "drive_link": drive_link,
                                }
                                st.session_state.submitted = True
                                st.rerun()
                            except Exception as e:
                                st.error(f"Submission failed: {e}")
