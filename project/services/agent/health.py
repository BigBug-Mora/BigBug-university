"""Container readiness without service credentials or protected projections."""
import sys
from kombu import Connection
from .config import Settings
from .db import transaction, one
from .rabbitmq import topology


def main():
    try:
        settings = Settings.from_env()
        if sys.argv[1] == "worker":
            with Connection(settings.broker_url, connect_timeout=2, read_timeout=2, write_timeout=2) as connection:
                with connection.channel() as channel:
                    state = topology(settings)(channel).queue_declare(passive=True)
                    return 0 if state.consumer_count > 0 else 1
        with transaction(settings) as db:
            one(db, "SELECT 1")
        return 0
    except Exception:
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
