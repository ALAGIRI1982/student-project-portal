from datetime import datetime
from email.mime.text import MIMEText
import io
import random
import smtplib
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


def send_otp_email(recipient_email, student_name, otp_code):
    subject = "Project Submission Portal - OTP Verification"
    body = (
        f"Hello {student_name},\n\n"
        f"Your One-Time Password (OTP) for project abstract submission is: {otp_code}\n\n"
        f"Do not share this code with anyone."
    )
    msg = MIMEText(body)
    msg["Subject"] = subject
    msg["From"] = SENDER_EMAIL
    msg["To"] = recipient_email

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
        server.login(SENDER_EMAIL, SENDER_APP_PASSWORD)
        server.send_message(msg)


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


# Session State Initialization
for key, default in [
    ("otp_sent", False),
    ("otp_verified", False),
    ("generated_otp", None),
    ("verified_student", {}),
]:
    if key not in st.session_state:
        st.session_state[key] = default

# --- STREAMLIT GUI ---
st.set_page_config(page_title="Student Project Portal", layout="centered")
st.title("Student Project Submission Portal")

# STEP 1: Select Programme
st.subheader("1. Select Programme")
programmes = load_programmes()
selected_prog = st.selectbox("Programme", programmes)

# STEP 2: Enter Register Number & Check Programme Sheet
st.subheader("2. Verify Register Number")
reg_input = st.text_input("Enter Register Number").strip().upper()

if st.button("Verify & Send OTP"):
    if not reg_input:
        st.error("Please enter your Register Number.")
    else:
        try:
            df = load_students_by_programme(selected_prog)
            df["Register_Number"] = (
                df["Register_Number"].astype(str).str.strip().str.upper()
            )
            match = df[df["Register_Number"] == reg_input]

            if match.empty:
                st.session_state.otp_sent = False
                st.session_state.otp_verified = False
                st.error(
                    f"Register Number '{reg_input}' was NOT found in the '{selected_prog}' sheet."
                )
            else:
                student_name = str(match["Student_Name"].values[0]).strip()
                mail_id = str(match["Mail_ID"].values[0]).strip()

                otp = str(random.randint(100000, 999999))
                send_otp_email(mail_id, student_name, otp)

                st.session_state.generated_otp = otp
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
                    f"Verified! OTP sent to registered Mail ID: **{masked_mail}**"
                )
        except Exception as e:
            st.error(f"Error verifying student or sending OTP: {e}")

# STEP 3: OTP Validation
if st.session_state.otp_sent and not st.session_state.otp_verified:
    st.subheader("3. OTP Verification")
    entered_otp = st.text_input("Enter 6-Digit OTP", max_chars=6).strip()
    if st.button("Validate OTP"):
        if entered_otp == st.session_state.generated_otp:
            st.session_state.otp_verified = True
            st.success("OTP Verified Successfully!")
            st.rerun()
        else:
            st.error("Invalid OTP. Please check your email and try again.")

# STEP 4: Project Title & PDF Abstract Upload
if st.session_state.otp_verified:
    student = st.session_state.verified_student
    st.info(
        f"**Verified Student:** {student['name']} ({student['reg_no']} - {student['programme']})"
    )

    st.subheader("4. Project Details & Abstract Upload")
    project_title = st.text_input("Project Title")
    abstract_pdf = st.file_uploader(
        "Upload Project Abstract (PDF Only)", type=["pdf"]
    )

    if st.button("Submit Project"):
        if not project_title.strip():
            st.error("Please enter the Project Title.")
        elif abstract_pdf is None:
            st.error("Please upload your abstract in PDF format.")
        else:
            with st.spinner("Uploading abstract to Google Drive and saving record..."):
                saved_filename = f"{student['reg_no']}_{student['programme']}.pdf"
                drive_link = upload_pdf_to_drive(abstract_pdf, saved_filename)

                submissions_ws = sheet.worksheet("Submissions")
                timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                submissions_ws.append_row([
                    timestamp,
                    student["programme"],
                    student["reg_no"],
                    student["name"],
                    student["mail"],
                    project_title.strip(),
                    drive_link,
                ])

            st.success("Project Title and PDF Abstract submitted successfully!")
            st.session_state.otp_sent = False
            st.session_state.otp_verified = False
            st.session_state.generated_otp = None
