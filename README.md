# tritrack
TriTrack Project. (Ai 자동화)

## 개요

Apple Silicon 맥북에서 샘플 배치를 한 번 실행하고, 같은 실행 구간의 JSON 로그와 처리 결과를 Grafana Explore에서 확인한다. 샘플은 성공 1건과 실패 0건을 반환한다. main 대상 PR에서는 GitHub Actions가 단위 테스트를 실행한다.

## 구조

```mermaid
flowchart LR
    B["호스트 배치 · python -m src.main"] --> F["logs/app.log · JSON"]
    B --> C["콘솔 · JSON"]
    F --> A["Alloy · 읽기 전용 마운트"] --> L["Loki :3100"] --> G["Grafana · localhost:3000"]
    B --> P["Pushgateway · localhost:9091"]
    P -->|"5초마다 수집"| M["Prometheus :9090"] --> G
    PR["main 대상 PR"] --> GA["GitHub Actions · pr-test.yml"] --> T["pytest -q"]
```

배치 진입점은 `src/main.py`, 로그와 메트릭 구현은 `src/common/`, 스택 설정은 `infra/monitoring/`에 있다. Pushgateway 주소는 호스트에서 기본값 `http://localhost:9091`을 사용한다. 같은 Compose 네트워크에서 배치를 실행할 때는 `PUSHGATEWAY_URL=http://pushgateway:9091`로 지정한다.

## 맥북 실행 및 확인

Docker Desktop을 시작하고 저장소 루트에서 Python 3.12로 실행한다.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
pytest -q
docker compose -f infra/monitoring/docker-compose.yml config -q
docker compose -f infra/monitoring/docker-compose.yml up -d
curl --retry 20 --retry-connrefused --retry-delay 1 -fsS http://localhost:9091/-/ready
python -m src.main
tail -n 2 logs/app.log
open http://localhost:3000
```

Grafana의 첫 로그인은 `admin` / `admin`이다. Explore에서 최근 15분을 선택하고 수집을 기다린 뒤 다음 두 쿼리를 각각 실행한다.

| 데이터소스 | 쿼리 | 확인할 값 |
| --- | --- | --- |
| Loki | `{service="tritrack-batch"} \| json` | 콘솔과 같은 `extra.run_id`의 시작·종료 메시지 |
| Prometheus | `{job="tritrack_batch", __name__=~"tritrack_batch_.+"}` | `duration_seconds`는 종료 로그의 소요 초, `success_count`와 `failure_count`는 이번 실행의 1과 0, `last_success_timestamp_seconds`는 마지막 성공의 Unix 시각 (모두 `tritrack_batch_` 접두사) |

메트릭 전송이 실패하면 배치는 JSON 경고를 기록하고 원래 종료 코드를 반환한다. 스택 종료 명령은 다음과 같다.

```bash
docker compose -f infra/monitoring/docker-compose.yml down
```
