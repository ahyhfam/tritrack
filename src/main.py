import time
from uuid import uuid4

from .common.logger import get_logger
from .common.metrics import publish


def sample_batch():
    return 1, 0


def main(batch=sample_batch, logger=None):
    logger = logger or get_logger()
    run_id = uuid4().hex
    start = time.monotonic()
    logger.info("Batch started", extra={"fields": {"run_id": run_id}})
    try:
        successes, failures = batch()
    except Exception as exc:
        successes, failures = 0, 1
        logger.error("Batch failed", extra={"fields": {"run_id": run_id, "error": str(exc)}})
    duration = time.monotonic() - start
    fields = dict(run_id=run_id, successes=successes, failures=failures, duration_seconds=duration)
    # 261205TT002C_FIX01: 종료 로그와 Prometheus에서 같은 성공 시각을 대조한다.
    success_time = time.time() if failures == 0 else None
    fields["last_success_timestamp_seconds"] = success_time
    logger.info("Batch finished", extra={"fields": fields})
    try:
        publish(duration, successes, failures, success_time)
    except Exception as exc:
        logger.warning("Pushgateway delivery failed", extra={"fields": {"run_id": run_id, "error": str(exc)}})
    return int(failures != 0)


if __name__ == "__main__":
    raise SystemExit(main())
