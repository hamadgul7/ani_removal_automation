import mysql.connector
from mysql.connector import Error
from collections import defaultdict
from tqdm import tqdm
import subprocess
import requests
import re
import smtplib
import time
from email.mime.text import MIMEText

# ================= CONFIG =================

INPUT_FILE = "/opt/spoofing_Scripts/ANI_Removal_Automation/ANI Not In Service 9-feb-2026_67.csv"

DB_CONFIG = {
    "host": "",  # Remote DB host
    "user": "",
    "password": "",
    "database": "",
    "ssl_disabled": True
}

BATCH = 500

SMTP_USER = ""
SMTP_PASS = ""   # Gmail App Password
TO_EMAIL = ""

API_URL = ""

PM2_PROCESS_NAME = ""
REMOTE_HOST = ""
SSH_USER = ""  # ensure your SSH key allows root login

# ================= HELPERS =================

def normalize(number):
    number = number.strip()
    if len(number) != 11 or not number.isdigit():
        return None
    table = number[1:4]
    phone = number[1:]
    return table, phone


def send_email(subject, body):
    msg = MIMEText(body)
    msg["Subject"] = subject
    msg["From"] = SMTP_USER
    msg["To"] = TO_EMAIL

    with smtplib.SMTP("smtp.gmail.com", 587) as server:
        server.starttls()
        server.login(SMTP_USER, SMTP_PASS)
        server.send_message(msg)


def restart_pm2_remote():
    """Restart PM2 process on the remote server using SSH key authentication"""
    cmd = f"ssh {SSH_USER}@{REMOTE_HOST} pm2 restart {PM2_PROCESS_NAME}"
    result = subprocess.run(
        cmd,
        shell=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True
    )
    if result.returncode != 0:
        raise Exception(f"PM2 restart failed: {result.stderr}")
    return result.stdout.strip()


def check_api():
    r = requests.get(API_URL, timeout=10)
    if r.status_code != 200:
        return False, f"HTTP {r.status_code}"
    match = re.search(r"\b\d{11}\b", r.text)
    if match:
        return True, match.group()
    return False, "No 11-digit number in response"

# ================= MAIN =================

groups = defaultdict(set)

with open(INPUT_FILE, "r") as f:
    for line in tqdm(f, desc="Reading input file"):
        result = normalize(line)
        if result:
            table, phone = result
            groups[table].add(phone)

print("\nConnecting to MySQL...")

conn = None
cur = None

try:
    conn = mysql.connector.connect(**DB_CONFIG)
    cur = conn.cursor()

    for table, phones in groups.items():
        phone_list = list(phones)
        print(f"\nProcessing table: {table} | Phones: {len(phone_list)}")

        cur.execute("SHOW TABLES LIKE %s", (table,))
        if not cur.fetchone():
            print(f"⚠ Table {table} does NOT exist — skipped")
            continue

        deleted_total = 0

        for i in range(0, len(phone_list), BATCH):
            chunk = phone_list[i:i + BATCH]
            placeholders = ",".join(["%s"] * len(chunk))
            sql = f"DELETE FROM `{table}` WHERE phone IN ({placeholders})"
            cur.execute(sql, chunk)
            deleted_total += cur.rowcount
            conn.commit()

        print(f"✔ Deleted {deleted_total} phone(s) from table {table}")

    print("\n🎉 Completed Successfully")

    # ===== POST-SUCCESS ACTIONS =====
    print(f"Restarting PM2 process '{PM2_PROCESS_NAME}' on remote host {REMOTE_HOST}...")
    restart_pm2_remote()

    print("⏳ Waiting 60 seconds for API to stabilize...")
    time.sleep(60)

    api_ok, api_result = check_api()

    mail_body = (
        "ANI Removal Script completed successfully ✅\n\n"
        f"PM2 Process Restarted on {REMOTE_HOST}: {PM2_PROCESS_NAME} ✅\n\n"
    )

    if api_ok:
        mail_body += (
            "API check successful ✅\n"
            f"URL returned a valid 11-digit number: {api_result}\n"
        )
    else:
        mail_body += (
            "API check FAILED ❌\n"
            f"Reason: {api_result}\n"
        )

    send_email(
        "✅ ANI Removal Scripti( Slave-01 ) – SUCCESS",
        mail_body
    )

except Error as e:
    error_msg = f"❌ Database Error:\n{e}"
    print(error_msg)
    send_email("❌ ANI Removal Script( Slave-01 ) – FAILED", error_msg)
    if conn:
        conn.rollback()

except Exception as e:
    error_msg = f"❌ Script Error:\n{e}"
    print(error_msg)
    send_email("❌ ANI Removal Script( Slave-01 ) – FAILED", error_msg)

finally:
    if cur:
        cur.close()
    if conn and conn.is_connected():
        conn.close()
        print("🔌 MySQL connection closed")

