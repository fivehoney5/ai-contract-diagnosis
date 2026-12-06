"""Persistent registry recheck reminders for the configured demo mailbox."""
import logging
import smtplib
import sqlite3
import ssl
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from uuid import uuid4

LOG = logging.getLogger(__name__)
UTC = timezone.utc
LEASE_SECONDS = 120
RETRY_SECONDS = 300
POLL_SECONDS = 15


def reminder_times(payment_at, monitor_until, now):
    payment = payment_at.astimezone(UTC)
    first = payment - timedelta(minutes=30)
    if first <= now:
        raise ValueError("지금부터 30분 넘게 남은 잔금 일시를 입력해 주세요.")
    if payment > now + timedelta(days=1096):
        raise ValueError("잔금 일시는 3년 이내로 입력해 주세요.")
    end = monitor_until.astimezone(UTC) if monitor_until is not None else None
    if end is not None and not payment < end <= payment + timedelta(days=1096):
        raise ValueError("정기 확인 종료일은 잔금일 이후 3년 이내로 입력해 주세요.")

    times = [(int(first.timestamp()), int(payment.timestamp()), "payment")]
    next_check = payment + timedelta(days=30)
    while end is not None and next_check <= end:
        expiry = min(end + timedelta(seconds=1), next_check + timedelta(days=1))
        times.append((int(next_check.timestamp()), int(expiry.timestamp()), "periodic"))
        next_check += timedelta(days=30)
    return times


class ReminderStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as conn, conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS registry_reminders (
                    analysis_id TEXT NOT NULL,
                    due_at INTEGER NOT NULL,
                    expires_at INTEGER NOT NULL,
                    kind TEXT NOT NULL,
                    retry_at INTEGER NOT NULL,
                    lease_until INTEGER,
                    lease_token TEXT,
                    sent_at INTEGER,
                    PRIMARY KEY (analysis_id, due_at)
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS registry_reminders_due
                ON registry_reminders (retry_at, due_at) WHERE sent_at IS NULL
            """)

    def connect(self):
        return sqlite3.connect(self.path, timeout=5)

    def schedule(self, analysis_id, times, now):
        with closing(self.connect()) as conn, conn:
            # Keep sent rows for deduplication and leave an in-flight delivery alone.
            conn.execute(
                """DELETE FROM registry_reminders WHERE analysis_id = ? AND sent_at IS NULL
                   AND (lease_until IS NULL OR lease_until <= ?)""",
                (analysis_id, now),
            )
            conn.executemany("""
                INSERT INTO registry_reminders (analysis_id, due_at, expires_at, kind, retry_at)
                VALUES (?, ?, ?, ?, ?) ON CONFLICT (analysis_id, due_at) DO NOTHING
            """, [(analysis_id, due, expiry, kind, due) for due, expiry, kind in times])

    def pending(self, analysis_id, now):
        with closing(self.connect()) as conn:
            return conn.execute("""
                SELECT due_at, kind FROM registry_reminders
                WHERE analysis_id = ? AND sent_at IS NULL AND expires_at > ? ORDER BY due_at
            """, (analysis_id, now)).fetchall()

    def claim(self, now):
        token = uuid4().hex
        with closing(self.connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("""
                SELECT analysis_id, due_at, kind FROM registry_reminders
                WHERE sent_at IS NULL AND retry_at <= ? AND expires_at > ?
                AND (lease_until IS NULL OR lease_until <= ?) ORDER BY due_at LIMIT 1
            """, (now, now, now)).fetchone()
            if row is None:
                return None
            conn.execute("""
                UPDATE registry_reminders SET lease_until = ?, lease_token = ?
                WHERE analysis_id = ? AND due_at = ?
            """, (now + LEASE_SECONDS, token, row[0], row[1]))
            return (*row, token)

    def finish(self, job, now, delivered):
        analysis_id, due, _, token = job
        with closing(self.connect()) as conn, conn:
            conn.execute("""
                UPDATE registry_reminders SET sent_at = ?, retry_at = ?, lease_until = NULL, lease_token = NULL
                WHERE analysis_id = ? AND due_at = ? AND lease_token = ?
            """, (now if delivered else None, now + RETRY_SECONDS, analysis_id, due, token))


def send_email(settings, kind):
    message = EmailMessage()
    message["From"] = settings.reminder_sender
    message["To"] = settings.reminder_recipient
    if kind == "payment":
        message["Subject"] = "잔금 송금 전 등기부를 다시 확인해 주세요"
        message.set_content("새 등기부를 발급받아 기존 분석의 등기부 재확인 화면에서 비교해 주세요.")
    else:
        message["Subject"] = "계약 기간 중 등기부 정기 확인 알림"
        message.set_content("새 등기부를 발급받아 소유권과 선순위 권리의 변동을 확인해 주세요.")

    context = ssl.create_default_context()
    if settings.reminder_smtp_security == "ssl":
        client = smtplib.SMTP_SSL(settings.reminder_smtp_host, settings.reminder_smtp_port, timeout=10, context=context)
    else:
        client = smtplib.SMTP(settings.reminder_smtp_host, settings.reminder_smtp_port, timeout=10)
    with client as smtp:
        if settings.reminder_smtp_security == "starttls":
            smtp.starttls(context=context)
        if settings.reminder_smtp_username:
            smtp.login(settings.reminder_smtp_username, settings.reminder_smtp_password.get_secret_value())
        smtp.send_message(message)


def deliver_one(store, send, *, clock=time.time):
    job = store.claim(int(clock()))
    if job is None:
        return False
    try:
        send(job[2])
    except (OSError, ValueError) as exc:
        LOG.warning("Registry reminder delivery failed (%s); will retry", type(exc).__name__)
        store.finish(job, int(clock()), delivered=False)
    else:
        store.finish(job, int(clock()), delivered=True)
    return True


def run_scheduler(store, send, stop):
    while not stop.is_set():
        try:
            if deliver_one(store, send):
                continue
        except sqlite3.Error:
            LOG.exception("Registry reminder scheduler could not access its database")
        stop.wait(POLL_SECONDS)
