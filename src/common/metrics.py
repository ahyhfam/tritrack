import os

from prometheus_client import CollectorRegistry, Gauge, pushadd_to_gateway


def publish(duration, successes, failures, success_time):
    registry = CollectorRegistry()

    def gauge(name, description, value):
        Gauge(f"tritrack_batch_{name}", description, registry=registry).set(value)

    gauge("duration_seconds", "Elapsed seconds in this run", duration)
    gauge("success_count", "Successful items in this run", successes)
    gauge("failure_count", "Failed items in this run", failures)
    if success_time is not None:
        gauge("last_success_timestamp_seconds", "Last successful run (Unix time)", success_time)
    # POST replaces only the supplied metric families, retaining last success on failure.
    pushadd_to_gateway(os.getenv("PUSHGATEWAY_URL", "http://localhost:9091"),
                       job="tritrack_batch", registry=registry, timeout=5)
