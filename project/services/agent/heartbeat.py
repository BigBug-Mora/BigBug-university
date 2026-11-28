"""Cooperative lease renewal with a separate short-lived DB connection per tick."""
from threading import Event, Thread
from sqlalchemy.exc import SQLAlchemyError
from .claims import FencedAttempt, renew_attempt_lease


class Heartbeat:
    def __init__(self, settings, claim):
        self.settings, self.claim = settings, claim
        self.stop, self.lost = Event(), Event()
        self.thread = Thread(target=self.renew, name="agent-lease-heartbeat", daemon=True)

    def renew(self):
        while not self.stop.wait(self.settings.heartbeat_interval_seconds):
            try:
                renew_attempt_lease(self.settings, self.claim)
            except (FencedAttempt, SQLAlchemyError):
                self.lost.set()
                return

    def checkpoint(self):
        if self.lost.is_set():
            raise FencedAttempt

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_args):
        self.stop.set()
        self.thread.join()  # DB connect/statement deadlines bound shutdown.
