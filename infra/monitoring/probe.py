"""Read-only probes run on the monitoring network."""
import json
import sys
import time
from urllib.parse import urlencode
from urllib.request import urlopen

SERVICES = {
    "grafana": "http://grafana:3000/api/health",
    "loki": "http://loki:3100/ready",
    "prometheus": "http://prometheus:9090/-/ready",
    "pushgateway": "http://pushgateway:9091/-/ready",
}


def read(url):
    with urlopen(url, timeout=3) as response:
        return response.read()


# 261205TT002C_FIX01: HTTP 준비 응답과 Grafana DB 정상 상태를 확인한다.
def ready(service):
    body = read(SERVICES[service])
    return service != "grafana" or json.loads(body).get("database") == "ok"


# 261205TT002C_FIX01: 같은 run_id의 배치 종료 로그가 Loki에 수집됐는지 검증한다.
def loki(sample):
    query = '{service="tritrack-batch"} |= ' + json.dumps(sample["run_id"])
    params = urlencode({"query": query, "start": int((sample["last_success_timestamp_seconds"] - 10) * 1e9)})
    result = json.loads(read("http://loki:3100/loki/api/v1/query_range?" + params))
    for stream in result["data"]["result"]:
        for _, line in stream["values"]:
            record = json.loads(line)
            if record["message"] == "Batch finished" and record["extra"] == sample:
                return True
    return False


# 261205TT002C_FIX01: 샘플 성공 시각과 처리 결과를 같은 Prometheus 조회에서 비교한다.
def prometheus(sample):
    names = {"duration_seconds": "duration_seconds", "success_count": "successes",
             "failure_count": "failures", "last_success_timestamp_seconds": "last_success_timestamp_seconds"}
    query = '{job="tritrack_batch",__name__=~"tritrack_batch_.+"}'
    result = json.loads(read("http://prometheus:9090/api/v1/query?" + urlencode({"query": query})))
    values = {s["metric"]["__name__"]: float(s["value"][1]) for s in result["data"]["result"]}
    return all(values.get("tritrack_batch_" + name) == sample[field] for name, field in names.items())


# 261205TT002C_FIX01: 시작·수집 지연을 제한 시간까지 재시도하고 실패 서비스를 보고한다.
def wait(stage, service, probe, timeout=90):
    deadline = time.monotonic() + timeout
    reason = "expected observation missing"
    while time.monotonic() < deadline:
        try:
            if probe():
                return
        except (OSError, ValueError, KeyError) as exc:
            reason = str(exc)
        time.sleep(min(2, max(0, deadline - time.monotonic())))
    raise SystemExit(f"{stage} {service}: timeout: {reason}")


if __name__ == "__main__":
    stage, service = sys.argv[1:]
    if stage == "ready":
        wait(stage, service, lambda: ready(service))
    elif stage == "verify":
        records = [json.loads(line) for line in sys.stdin if line.strip()]
        [sample] = [r["extra"] for r in records if r["message"] == "Batch finished"]
        if not sample["last_success_timestamp_seconds"] or any(r["level"] == "WARNING" for r in records):
            sys.exit(f"verify {service}: incomplete sample delivery")
        check = {"loki": loki, "prometheus": prometheus}[service]
        wait(stage, service, lambda: check(sample))
    else:
        sys.exit("expected ready or verify")
