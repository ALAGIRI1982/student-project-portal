from email.mime.text import MIMEText
import io
import random
import smtplib
import time
import gspread
from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseUpload
import pandas as pd
import streamlit as st

# 1. Load Secrets from Streamlit Cloud
SENDER_EMAIL = st.secrets["email"]["sender_email"]
SENDER_APP_PASSWORD = st.secrets["email"]["app_password"]
DRIVE_FOLDER_ID = st.secrets["google"]["drive_folder_id"]

# Configurable Limits
OTP_EXPIRY_SECONDS = 600      # 10 minutes
OTP_COOLDOWN_SECONDS = 60     # 60 seconds between resend requests
MAX_PDF_SIZE_MB = 5           # 5 MB maximum upload size
MIN_PDF_SIZE_KB = 5           # 5 KB minimum to block empty files

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]
creds = Credentials.from_service_account_info(
    st.secrets["gcp_service_account"], scopes=SCOPES
)
client = gspread.authorize(creds)
drive_service = build("drive", "v3", credentials=creds)

# Open the Google Sheet named "Student Project"
sheet = client.open("Student Project")


@st.cache_data(ttl=60)
def load_programmes():
    prog_ws = sheet.worksheet("Programme")
    return [p.strip() for p in prog_ws.col_values(1)[1:] if p.strip()]


@st.cache_data(ttl=60)
def load_students_by_programme(prog_name):
    ws = sheet.worksheet(prog_name)
    return pd.DataFrame(ws.get_all_records())


@st.cache_data(ttl=10)
def get_submissions_df():
    """Short 10-second cache to prevent Google Sheets API 429 rate limits during peak traffic."""
    submissions_ws = sheet.worksheet("Submissions")
    sub_records = submissions_ws.get_all_records()
    return pd.DataFrame(sub_records) if sub_records else pd.DataFrame()


def check_existing_submission(reg_no, bypass_cache=False):
    if bypass_cache:
        get_submissions_df.clear()

    sub_df = get_submissions_df()
    if sub_df.empty or "Register_Number" not in sub_df.columns:
        return None

    sub_df = sub_df.copy()
    sub_df["Register_Number"] = (
        sub_df["Register_Number"].astype(str).str.strip().str.upper()
    )
    existing = sub_df[sub_df["Register_Number"] == reg_no.strip().upper()]

    if not existing.empty:
        return existing.iloc[0].to_dict()
    return None


@st.cache_data(ttl=10)
def load_available_guides_cached():
    guide_ws = sheet.worksheet("Guide List")
    guides_df = pd.DataFrame(guide_ws.get_all_records())

    if guides_df.empty:
        return []

    guides_df["Guide_Name"] = guides_df["Guide_Name"].astype(str).str.strip()
    guides_df["Max_Projects"] = pd.to_numeric(
        guides_df["Max_Projects"], errors="coerce"
    ).fillna(0)

    sub_df = get_submissions_df()
    if not sub_df.empty and "Guide_Name" in sub_df.columns:
        counts = sub_df["Guide_Name"].astype(str).str.strip().value_counts()
        guides_df["Current_Count"] = (
            guides_df["Guide_Name"].map(counts).fillna(0)
        )
    else:
        guides_df["Current_Count"] = 0

    available = guides_df[
        guides_df["Current_Count"] < guides_df["Max_Projects"]
    ]
    return available["Guide_Name"].tolist()


def load_available_guides(bypass_cache=False):
    if bypass_cache:
        get_submissions_df.clear()
        load_available_guides_cached.clear()
    return load_available_guides_cached()


def validate_pdf_file(uploaded_file):
    """Validates file size and checks the PDF magic header (%PDF)."""
    file_bytes = uploaded_file.getvalue()
    size_bytes = len(file_bytes)

    if size_bytes < MIN_PDF_SIZE_KB * 1024:
        return (
            False,
            f"Uploaded PDF is too small ({size_bytes / 1024:.1f} KB). Please upload a valid abstract.",
        )

    if size_bytes > MAX_PDF_SIZE_MB * 1024 * 1024:
        return (
            False,
            f"PDF exceeds the {MAX_PDF_SIZE_MB} MB limit ({size_bytes / (1024 * 1024):.1f} MB). Please compress it and try again.",
        )

    if not file_bytes.startswith(b"%PDF"):
        return (
            False,
            "Invalid file format. Please upload a genuine PDF file (not a renamed Word document or image).",
        )

    return True, ""


def send_email(recipient_email, subject, body):
    msg = MIMEText(body)
    msg["Subject"] = subject
    msg["From"] = SENDER_EMAIL
    msg["To"] = recipient_email

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
        server.login(SENDER_EMAIL, SENDER_APP_PASSWORD)
        server.send_message(msg)


def send_otp_email(recipient_email, student_name, otp_code):
    subject = "Project Submission Portal - OTP Verification"
    body = (
        f"Hello {student_name},\n\n"
        f"Your One-Time Password (OTP) for project abstract submission is: {otp_code}\n"
        f"This OTP is valid for 10 minutes.\n\n"
        f"Do not share this code with anyone."
    )
    send_email(recipient_email, subject, body)


def send_confirmation_email(student, project_title, guide_name, drive_link):
    subject = f"Project Submission Receipt - {student['reg_no']}"
    body = (
        f"Hello {student['name']},\n\n"
        f"Your project details and abstract have been successfully recorded.\n\n"
        f"--- SUBMISSION RECEIPT ---\n"
        f"Register Number : {student['reg_no']}\n"
        f"Student Name    : {student['name']}\n"
        f"Programme       : {student['programme']}\n"
        f"Project Title   : {project_title}\n"
        f"Assigned Guide  : {guide_name}\n"
        f"Abstract PDF    : {drive_link}\n"
        f"--------------------------\n\n"
        f"Please keep this email for your records. Contact your project coordinator if any changes are required."
    )
    send_email(student["mail"], subject, body)


def upload_pdf_to_drive(uploaded_file, filename):
    file_metadata = {
        "name": filename,
        "parents": [DRIVE_FOLDER_ID],
    }
    media = MediaIoBaseUpload(
        io.BytesIO(uploaded_file.getvalue()),
        mimetype="application/pdf",
        resumable=True,
    )
    created_file = (
        drive_service.files()
        .create(
            body=file_metadata,
            media_body=media,
            fields="id, webViewLink",
            supportsAllDrives=True,
        )
        .execute()
    )
    return created_file.get("webViewLink")


def reset_session():
    st.session_state.otp_sent = False
    st.session_state.otp_verified = False
    st.session_state.generated_otp = None
    st.session_state.otp_timestamp = 0.0
    st.session_state.verified_student = {}


# Session State Initialization
for key, default in [
    ("otp_sent", False),
    ("otp_verified", False),
    ("generated_otp", None),
    ("otp_timestamp", 0.0),
    ("verified_student", {}),
]:
    if key not in st.session_state:
        st.session_state[key] = default

# --- STREAMLIT GUI ---
st.set_page_config(page_title="Student Project Portal", layout="centered")
st.title("Student Project Submission Portal")

# Lock identity inputs once OTP is verified
is_locked = st.session_state.otp_verified

# STEP 1: Select Programme
st.subheader("1. Select Programme")
programmes = load_programmes()
selected_prog = st.selectbox("Programme", programmes, disabled=is_locked)

# STEP 2: Enter Register Number & Check Programme Sheet
st.subheader("2. Verify Register Number")
reg_input = st.text_input(
    "Enter Register Number",
    value=st.session_state.verified_student.get("reg_no", "") if is_locked else "",
    disabled=is_locked,
).strip().upper()

if is_locked:
    if st.button("Reset / Switch Student"):
        reset_session()
        st.rerun()
else:
    if st.button("Verify & Send OTP"):
        if not reg_input:
            st.error("Please enter your Register Number.")
        else:
            # Enforce OTP resend cooldown
            elapsed_since_last = time.time() - st.session_state.otp_timestamp
            if st.session_state.otp_sent and elapsed_since_last < OTP_COOLDOWN_SECONDS:
                wait_sec = int(OTP_COOLDOWN_SECONDS - elapsed_since_last)
                st.warning(
                    f"OTP was already sent. Please wait {wait_sec} seconds before requesting a new one."
                )
            else:
                try:
                    # 1. Check if Register Number already submitted
                    existing_sub = check_existing_submission(reg_input)
                    if existing_sub is not None:
                        reset_session()
                        st.warning(
                            f"**Submission Already Recorded for {reg_input}!**\n\n"
                            f"* **Project Title:** {existing_sub.get('Project_Title', 'N/A')}\n"
                            f"* **Assigned Guide:** {existing_sub.get('Guide_Name', 'N/A')}\n\n"
                            f"Multiple submissions are not permitted. Contact the coordinator if you need an update."
                        )
                    else:
                        # 2. Check if Register Number exists in Programme sheet
                        df = load_students_by_programme(selected_prog)
                        df["Register_Number"] = (
                            df["Register_Number"].astype(str).str.strip().str.upper()
                        )
                        match = df[df["Register_Number"] == reg_input]

                        if match.empty:
                            reset_session()
                            st.error(
                                f"Register Number '{reg_input}' was NOT found in the '{selected_prog}' sheet."
                            )
                        else:
                            student_name = str(match["Student_Name"].values[0]).strip()
                            mail_id = str(match["Mail_ID"].values[0]).strip()

                            otp = str(random.randint(100000, 999999))
                            send_otp_email(mail_id, student_name, otp)

                            st.session_state.generated_otp = otp
                            st.session_state.otp_timestamp = time.time()
                            st.session_state.otp_sent = True
                            st.session_state.otp_verified = False
                            st.session_state.verified_student = {
                                "programme": selected_prog,
                                "reg_no": reg_input,
                                "name": student_name,
                                "mail": mail_id,
                            }
                            masked_mail = (
                                mail_id[:2] + "***@" + mail_id.split("@")[1]
                                if "@" in mail_id
                                else mail_id
                            )
                            st.success(
                                f"Verified! OTP sent to registered Mail ID: **{masked_mail}** (Valid for 10 minutes)"
                            )
                except Exception as e:
                    st.error(f"Error verifying student or sending OTP: {e}")

# STEP 3: OTP Validation
if st.session_state.otp_sent and not st.session_state.otp_verified:
    st.subheader("3. OTP Verification")
    entered_otp = st.text_input("Enter 6-Digit OTP", max_chars=6).strip()
    if st.button("Validate OTP"):
        if time.time() - st.session_state.otp_timestamp > OTP_EXPIRY_SECONDS:
            reset_session()
            st.error("OTP has expired (10-minute limit). Please click 'Verify & Send OTP' again.")
        elif entered_otp == st.session_state.generated_otp:
            st.session_state.otp_verified = True
            st.success("OTP Verified Successfully!")
            st.rerun()
        else:
            st.error("Invalid OTP. Please check your email and try again.")

# STEP 4: Project Title, Guide Selection & PDF Abstract Upload
if st.session_state.otp_verified:
    student = st.session_state.verified_student
    st.info(
        f"**Verified Student:** {student['name']} ({student['reg_no']} - {student['programme']})"
    )

    st.subheader("4. Project Details & Abstract Upload")

    available_guides = load_available_guides(bypass_cache=False)
    if not available_guides:
        st.error(
            "All guides have reached their maximum project limit. Please contact the project coordinator."
        )
    else:
        selected_guide = st.selectbox(
            "Select Project Guide", ["-- Select a Guide --"] + available_guides
        )
        project_title = st.text_input("Project Title")
        abstract_pdf = st.file_uploader(
            f"Upload Project Abstract (PDF Only, Max {MAX_PDF_SIZE_MB} MB)",
            type=["pdf"],
        )

        if st.button("Submit Project"):
            if selected_guide == "-- Select a Guide --":
                st.error("Please select a Project Guide.")
            elif not project_title.strip():
                st.error("Please enter the Project Title.")
            elif abstract_pdf is None:
                st.error("Please upload your abstract in PDF format.")
            else:
                # 1. Validate PDF size and magic bytes
                is_valid_pdf, pdf_err = validate_pdf_file(abstract_pdf)
                if not is_valid_pdf:
                    st.error(pdf_err)
                    st.stop()

                # 2. Fresh uncached check against duplicate submission & guide limit
                if check_existing_submission(student["reg_no"], bypass_cache=True) is not None:
                    st.error("A submission for this Register Number already exists.")
                    reset_session()
                    st.stop()

                latest_available = load_available_guides(bypass_cache=True)
                if selected_guide not in latest_available:
                    st.error(
                        f"{selected_guide} just reached the maximum project limit. Please select another guide."
                    )
                    st.rerun()

                with st.spinner(
                    "Uploading abstract, saving record, and sending confirmation receipt..."
                ):
                    saved_filename = (
                        f"{student['reg_no']}_{student['programme']}.pdf"
                    )
                    drive_link = upload_pdf_to_drive(
                        abstract_pdf, saved_filename
                    )

                    submissions_ws = sheet.worksheet("Submissions")
                    submissions_ws.append_row([
                        student["programme"],
                        student["reg_no"],
                        student["name"],
                        student["mail"],
                        project_title.strip(),
                        drive_link,
                        selected_guide,
                    ])

                    # Clear caches immediately so the next student sees updated guide counts
                    get_submissions_df.clear()
                    load_available_guides_cached.clear()

                    try:
                        send_confirmation_email(
                            student,
                            project_title.strip(),
                            selected_guide,
                            drive_link,
                        )
                        receipt_status = (
                            f"A confirmation receipt has been sent to **{student['mail']}**."
                        )
                    except Exception as mail_err:
                        receipt_status = f"(Note: Record saved, but receipt email failed to send: {mail_err})"

                st.success(
                    f"Project submitted successfully! {receipt_status}"
                )
                reset_session()
