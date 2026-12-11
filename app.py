import base64
import random
import re
import smtplib
import time
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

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
MAX_PROJECTS_PER_GUIDE = 10  # Maximum projects allowed per faculty member
OTP_EXPIRY_SECONDS = 300    # 5 minutes
OTP_COOLDOWN_SECONDS = 60   # 1 minute between OTP requests
MAX_PDF_SIZE_MB = 5
MAX_PDF_SIZE_BYTES = MAX_PDF_SIZE_MB * 1024 * 1024

SUBMISSION_HEADERS = [
    "Programme",
    "Register_Number",
    "Student_Name",
    "Student_Email",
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
            if c.lower() in ("max_projects", "allocated_projects", "allocated_count", "count")
        ),
        None,
    )

    if not name_col:
        return []

    guides_df[name_col] = guides_df[name_col].astype(str).str.strip()

    # Column D starts at 0 (or blank treated as 0) and tracks allocated projects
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
    """Increments the guide's allocated project count in Column D of 'Guide List' by 1."""
    guide_ws = sheet.worksheet("Guide List")
    headers = [h.strip() for h in guide_ws.row_values(1)]

    name_col_idx = next(
        (i + 1 for i, h in enumerate(headers) if h.lower() in ("guide_name", "name")),
        1,
    )
    count_col_idx = next(
        (
            i + 1
            for i, h in enumerate(headers)
            if h.lower() in ("max_projects", "allocated_projects", "allocated_count", "count")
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


def lookup_student(programme, reg_no):
    try:
        prog_ws = sheet.worksheet(programme)
    except gspread.WorksheetNotFound:
        return None

    df = pd.DataFrame(prog_ws.get_all_records())
    if df.empty:
        return None

    df.columns = df.columns.astype(str).str.strip()
    reg_col = next((c for c in df.columns if "reg" in c.lower()), None)
    name_col = next((c for c in df.columns if "name" in c.lower()), None)
    email_col = next((c for c in df.columns if "mail" in c.lower()), None)

    if not (reg_col and name_col and email_col):
        return None

    df[reg_col] = df[reg_col].astype(str).str.strip().str.upper()
    match = df[df[reg_col] == reg_no.strip().upper()]
    if match.empty:
        return None

    row = match.iloc[0]
    return {
        "reg_no": str(row[reg_col]).strip().upper(),
        "name": str(row[name_col]).strip(),
        "email": str(row[email_col]).strip(),
    }


def get_programmes():
    try:
        prog_ws = sheet.worksheet("Programme")
        vals = prog_ws.col_values(1)[1:]  # Skip header
        return [v.strip() for v in vals if v.strip()]
    except Exception:
        return ["MCA", "MIS", "MAG", "MCY", "BIT", "BCS", "BCA", "BYB"]


def send_email(to_email, subject, html_body):
    sender = st.secrets["email"]["sender_email"]
    password = st.secrets["email"]["app_password"]

    msg = MIMEMultipart("alternative")
    msg["From"] = sender
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.attach(MIMEText(html_body, "html"))

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
        server.login(sender, password)
        server.sendmail(sender, to_email, msg.as_string())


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
        "file_base64": base64.b64encode(uploaded_file.getvalue()).decode("utf-8"),
    }
    response = requests.post(APPS_SCRIPT_URL, json=payload, timeout=30)
    response.raise_for_status()
    result = response.json()
    if "link" not in result:
        raise RuntimeError(f"Drive upload failed: {result}")
    return result["link"]


# --- SESSION STATE INITIALIZATION ---
defaults = {
    "otp_sent": False,
    "otp_code": None,
    "otp_timestamp": 0.0,
    "last_otp_request": 0.0,
    "verified": False,
    "student_info": None,
    "selected_programme": None,
    "submitted": False,
}
for k, v in defaults.items():
    if k not in st.session_state:
        st.session_state[k] = v


# --- UI HEADER ---
st.title("🎓 Student Project Submission Portal")
st.markdown(
    "Verify your student identity via VIT email OTP and submit your project title, guide preference, and abstract PDF."
)
st.divider()

# --- STEP 1: IDENTITY & OTP VERIFICATION ---
st.subheader("Step 1: Student Verification")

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
    if st.button("Send OTP to Registered Email", type="primary"):
        now = time.time()
        if not reg_no:
            st.error("Please enter your Register Number.")
        elif now - st.session_state.last_otp_request < OTP_COOLDOWN_SECONDS:
            wait = int(
                OTP_COOLDOWN_SECONDS - (now - st.session_state.last_otp_request)
            )
            st.warning(
                f"Please wait {wait} seconds before requesting another OTP."
            )
        elif check_already_submitted(reg_no):
            st.error(
                f"Register Number **{reg_no}** has already submitted a project. Multiple submissions are not allowed."
            )
        else:
            student = lookup_student(programme, reg_no)
            if not student:
                st.error(
                    f"Register Number **{reg_no}** was not found under **{programme}**."
                )
            else:
                otp = f"{random.randint(100000, 999999)}"
                html_otp = f"""
                <p>Dear <b>{student['name']}</b> ({student['reg_no']}),</p>
                <p>Your One-Time Password (OTP) for the Student Project Submission Portal is:</p>
                <h2 style="letter-spacing: 3px;">{otp}</h2>
                <p>This OTP is valid for 5 minutes. Do not share it with anyone.</p>
                """
                try:
                    send_email(
                        student["email"],
                        "Project Portal Verification OTP",
                        html_otp,
                    )
                    st.session_state.otp_sent = True
                    st.session_state.otp_code = otp
                    st.session_state.otp_timestamp = now
                    st.session_state.last_otp_request = now
                    st.session_state.student_info = student
                    st.session_state.selected_programme = programme
                    st.success(
                        f"OTP sent to **{student['email']}**. Please check your inbox/spam folder."
                    )
                except Exception as e:
                    st.error(f"Failed to send OTP email: {e}")

    if st.session_state.otp_sent:
        entered_otp = st.text_input("Enter 6-Digit OTP", max_chars=6).strip()
        if st.button("Verify OTP"):
            if (
                time.time() - st.session_state.otp_timestamp
                > OTP_EXPIRY_SECONDS
            ):
                st.error("OTP has expired. Please request a new OTP.")
                st.session_state.otp_sent = False
            elif entered_otp == st.session_state.otp_code:
                st.session_state.verified = True
                st.rerun()
            else:
                st.error("Invalid OTP. Please check and try again.")
else:
    student = st.session_state.student_info
    st.success(
        f"Verified: **{student['name']}** ({student['reg_no']}) | **{st.session_state.selected_programme}** | {student['email']}"
    )

# --- STEP 2: PROJECT SUBMISSION FORM ---
if st.session_state.verified:
    st.divider()
    st.subheader("Step 2: Project Details & Abstract Upload")

    if st.session_state.submitted:
        st.balloons()
        st.success(
            "Your project details and abstract have been recorded! A confirmation receipt has been sent to your email."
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
                    # Re-check guide availability right before writing to prevent race conditions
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
                                    student["email"],
                                    project_title,
                                    domain,
                                    selected_guide,
                                    drive_link,
                                ]
                                sub_ws.append_row(row_data)

                                # Increment the guide's allocated project count in Guide List
                                increment_guide_count(selected_guide)
                                load_available_guides_cached.clear()

                                receipt_html = f"""
                                <h3>Project Submission Confirmation</h3>
                                <p>Dear <b>{student['name']}</b>,</p>
                                <p>Your project submission has been successfully recorded with the following details:</p>
                                <ul>
                                  <li><b>Programme:</b> {prog}</li>
                                  <li><b>Register Number:</b> {student['reg_no']}</li>
                                  <li><b>Project Title:</b> {project_title}</li>
                                  <li><b>Domain:</b> {domain}</li>
                                  <li><b>Assigned Guide:</b> {selected_guide}</li>
                                  <li><b>Uploaded Abstract:</b> <a href="{drive_link}">View PDF</a></li>
                                </ul>
                                """
                                send_email(
                                    student["email"],
                                    f"Project Submission Receipt - {student['reg_no']}",
                                    receipt_html,
                                )

                                st.session_state.submitted = True
                                st.rerun()
                            except Exception as e:
                                st.error(f"Submission failed: {e}")
