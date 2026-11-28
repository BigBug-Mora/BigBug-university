"""Persistent Celery protocol messages with routing and publisher confirms."""
from kombu import Connection, Exchange, Producer, Queue
from kombu.exceptions import KombuError
from amqp.exceptions import AMQPError

TASK = "estateflow.execute"
EXCHANGE = Exchange("estateflow.jobs", type="direct", durable=True)


class BrokerUnavailable(Exception):
    pass


def topology(settings):
    return Queue(settings.queue, exchange=EXCHANGE, routing_key=settings.queue, durable=True)


def publish(settings, message):
    def returned(*_args):
        raise BrokerUnavailable("unroutable")

    try:
        with Connection(settings.broker_url, connect_timeout=settings.publish_timeout_seconds,
                        transport_options={"confirm_publish": True},
                        read_timeout=settings.publish_timeout_seconds,
                        write_timeout=settings.publish_timeout_seconds) as connection:
            with connection.channel() as channel:
                queue = topology(settings)
                producer = Producer(channel, exchange=EXCHANGE, on_return=returned)
                producer.publish(([message], {}, {"callbacks": None, "errbacks": None, "chain": None, "chord": None}),
                    headers={"task": TASK, "id": message["dispatch_id"], "lang": "py"},
                    correlation_id=message["dispatch_id"], routing_key=settings.queue, serializer="json",
                    delivery_mode=2, mandatory=True, declare=[queue], retry=False,
                    timeout=settings.publish_timeout_seconds, confirm_timeout=settings.publish_timeout_seconds)
    except (OSError, AMQPError, KombuError):
        raise BrokerUnavailable("broker_unavailable") from None
