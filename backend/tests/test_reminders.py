from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from app.services.reminders import ReminderStore, deliver_one, reminder_times, run_scheduler, send_email


class ReminderTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "analyses.db"
        self.store = ReminderStore(self.path)

    def test_payment_and_periodic_times(self):
        now = datetime(2026, 12, 6, tzinfo=timezone.utc)
        payment = now + timedelta(days=1)
        times = reminder_times(payment, payment + timedelta(days=60), now)
        self.assertEqual([kind for _, _, kind in times], ["payment", "periodic", "periodic"])
        self.assertEqual(times[0][0], int((payment - timedelta(minutes=30)).timestamp()))
        self.assertEqual(times[1][0], int((payment + timedelta(days=30)).timestamp()))
        self.assertEqual(times[2][0], int((payment + timedelta(days=60)).timestamp()))
        with self.assertRaises(ValueError):
            reminder_times(now + timedelta(minutes=30), None, now)
        with self.assertRaises(ValueError):
            reminder_times(payment, payment, now)

    def test_schedule_is_persistent_replaceable_and_skips_expired(self):
        self.store.schedule("a", [(100, 200, "payment"), (300, 400, "periodic")], 40)
        self.store.schedule("a", [(100, 200, "payment"), (310, 400, "periodic")], 50)
        restarted = ReminderStore(self.path)
        self.assertEqual(restarted.pending("a", 60), [(100, "payment"), (310, "periodic")])
        self.assertIsNone(restarted.claim(210))
        restarted.schedule("a", [], 210)
        self.assertEqual(restarted.pending("a", 220), [])

    def test_concurrent_workers_get_one_claim(self):
        self.store.schedule("a", [(100, 900, "payment")], 50)
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = list(pool.map(self.store.claim, [100, 100]))
        self.assertEqual(sum(job is not None for job in jobs), 1)

    def test_delivery_retries_and_does_not_resend_a_completed_job(self):
        self.store.schedule("a", [(100, 900, "payment")], 50)
        send = Mock(side_effect=[OSError("offline"), None])
        with self.assertLogs("app.services.reminders", level="WARNING"):
            self.assertTrue(deliver_one(self.store, send, clock=lambda: 100))
        self.assertFalse(deliver_one(self.store, send, clock=lambda: 399))
        self.assertTrue(deliver_one(self.store, send, clock=lambda: 400))
        self.store.schedule("a", [(100, 900, "payment")], 405)
        self.assertFalse(deliver_one(self.store, send, clock=lambda: 410))
        self.assertEqual(send.call_count, 2)

    def test_scheduler_drains_due_job_and_honors_shutdown(self):
        self.store.schedule("a", [(0, 4_000_000_000, "periodic")], 0)

        stop = Event()
        sink = Mock(side_effect=lambda _kind: stop.set())
        worker = Thread(target=run_scheduler, args=(self.store, sink, stop), daemon=True)
        worker.start()
        worker.join(2)
        stop.set()
        self.assertFalse(worker.is_alive())
        sink.assert_called_once_with("periodic")
        self.assertEqual(self.store.pending("a", 1), [])

    def test_smtp_uses_configured_mailbox(self):
        settings = SimpleNamespace(
            reminder_sender="sender@example.test", reminder_recipient="receiver@example.test",
            reminder_smtp_security="starttls", reminder_smtp_host="smtp.example.test",
            reminder_smtp_port=587, reminder_smtp_username="",
        )
        with patch("app.services.reminders.smtplib.SMTP") as smtp:
            send_email(settings, "payment")
        connection = smtp.return_value.__enter__.return_value
        connection.starttls.assert_called_once()
        message = connection.send_message.call_args.args[0]
        self.assertEqual(message["To"], "receiver@example.test")
        self.assertIn("등기부", message["Subject"])
