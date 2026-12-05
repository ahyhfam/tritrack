import json
import logging
import sys
from datetime import UTC, datetime
from pathlib import Path

LOG_FILE = Path(__file__).resolve().parents[2] / "logs" / "app.log"


class JsonFormatter(logging.Formatter):
    def format(self, record):
        return json.dumps({
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "service": "tritrack-batch",
            "message": record.getMessage(),
            "extra": getattr(record, "fields", {}),
        }, ensure_ascii=False)


def get_logger(path=LOG_FILE):
    path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(f"tritrack.batch.{path}")
    if not logger.handlers:
        logger.setLevel(logging.INFO)
        logger.propagate = False
        for handler in (logging.StreamHandler(sys.stdout),
                        logging.FileHandler(path, encoding="utf-8")):
            handler.setFormatter(JsonFormatter())
            logger.addHandler(handler)
    return logger
