# tritrack
TriTrack Project. (Ai 자동화)

## 개요

Apple Silicon 맥북에서 샘플 배치를 한 번 실행하고, 같은 실행 구간의 JSON 로그와 처리 결과를 Grafana Explore에서 확인한다. 샘플은 성공 1건과 실패 0건을 반환한다. main 대상 PR에서는 GitHub Actions가 단위 테스트를 실행한다.

관리자가 `auto-merge` 라벨을 붙인 같은 저장소의 일반 PR은 최신 `pytest` 성공과 보호 규칙을 확인한 뒤 squash 병합 대상이 된다. 배포를 활성화하면 전용 맥북 에이전트가 main을 다시 테스트하고 모니터링 스택과 샘플 배치를 실행한다.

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

```mermaid
flowchart TD
    PR["main 대상 내부 PR · 관리자 라벨"] --> T["PR tests / pytest"]
    T -->|성공| M["보호 규칙 확인 · squash merge"] --> MAIN[main]
    MAIN --> J["Jenkins · 1분 SCM 폴링"] --> A["전용 macOS arm64 에이전트"]
    MAIN -.-> F["Jenkins 정지 시 수동 auto_sync.sh"]
    A --> D["호스트 공용 잠금 · SHA 확인"]
    F --> D
    D --> V["릴리스별 venv · pytest"] -->|성공| C["monitoring Compose"] --> B["샘플 1회 · 성공 SHA 기록"]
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

## GitHub 설정

운영 승인 후 기본 브랜치를 main으로 두고 squash 병합을 허용한다. main 보호 규칙에서 PR과 최신 브랜치 상태를 요구하고 GitHub Actions의 필수 체크를 `pytest`로 지정한다. 기존 체크 표시명이 `test`였다면 새 PR에서 `pytest` 실행을 확인한 뒤 필수 체크를 전환한다. Actions에 보호 규칙 우회 권한을 부여하지 않는다. 병합 후 브랜치 삭제는 저장소 Settings → General → Automatically delete head branches에서 선택한다.

기본 브랜치의 `.github/workflows/auto-merge.yml`은 라벨 부착·초안 해제·재오픈 및 PR 테스트 완료 이벤트를 처리한다. 최근 라벨 부착자의 현재 관리자 권한, PR 번호와 head SHA, `pr-test.yml`의 최신 실행 및 해당 시도의 `pytest` 작업을 조회한다. 관리자 라벨은 병합 의사 표시이므로 철회할 때는 라벨을 제거한다. 보호 규칙과 필수 리뷰가 모두 충족되어야 병합할 수 있다. 병합 시 head SHA를 다시 지정한다. 쓰기 작업은 GitHub API만 호출한다. CI 설정과 Jenkinsfile 변경에는 보호 규칙의 코드 소유자 리뷰를 권장한다.

## Jenkins와 맥북 에이전트

아래는 운영 승인 후의 호스트 초기 설정이다. Jenkins LTS 2.580.3 컨트롤러 이미지는 JDK 21로 고정했다. 맥북 확인 버전은 Docker 서버 29.10.1, Python 3.12.16, Temurin 21.0.13.1이다. [Jenkins LTS 릴리스 기록](https://www.jenkins.io/changelog-stable/)

1. Docker Desktop을 시작하고 저장소 루트에서 `docker compose -f infra/cicd/docker-compose.jenkins.yml up -d`를 실행한다. 컨트롤러는 localhost:8080을 사용한다. 초기 비밀번호는 호스트에서 `docker exec tritrack-jenkins cat /var/jenkins_home/secrets/initialAdminPassword`로 확인한다.
2. Pipeline, Git 플러그인을 설치하고 built-in node의 executor 수를 0으로 둔다. 전용 macOS 노드에 라벨 `tritrack-macos-arm64`, executor 1개, 전용 원격 작업 디렉터리를 지정한다. 노드 페이지의 inbound WebSocket 명령을 Temurin 21로 맥북에서 실행한다. 에이전트 시크릿은 호스트의 권한 제한 파일에 두고 비공개 저장소 읽기 자격 증명은 Jenkins Credentials에 저장한다.
3. 에이전트와 대체 스크립트는 같은 macOS 계정과 HOME, Docker Desktop context를 사용한다. 해당 계정에서 `java -version`, `python3.12 --version`, `docker version`, `docker compose version`을 확인하고 Docker Desktop이 홈 디렉터리를 공유하도록 설정한다.
4. 단일 Pipeline from SCM 작업을 만들고 Git 브랜치 지정자를 `*/main`, remote 이름을 `origin`, Script Path를 `Jenkinsfile`로 지정한다. 운영 승인 전에는 작업을 비활성 상태로 둔다. Jenkinsfile의 1분 폴링은 작업 실행 시 등록된다.

### 수동 첫 배포와 확인

승인 후 에이전트 계정에서 아래 모드를 지정하고 작업을 활성화한 뒤 **Build Now**를 한 번 실행한다. 첫 실행도 Compose 전에 해당 main SHA의 pytest를 수행한다.

```bash
install -d -m 700 "$HOME/.tritrack-deploy"
echo jenkins > "$HOME/.tritrack-deploy/mode"
```

콘솔에서 SHA와 테스트 결과를 확인하고 `docker compose -p monitoring -f infra/monitoring/docker-compose.yml ps`로 서비스를 확인한다. 호스트 로그는 `~/.tritrack-deploy/logs/app.log`에 쌓인다. 위 Grafana 쿼리로 같은 배치의 로그와 메트릭을 대조한다. 같은 SHA에서 Build Now를 다시 실행하면 성공 기록을 읽고 종료한다.

### 실패 대응과 대체 경로

- pytest 실패는 Compose 호출 전에 종료된다. Compose 또는 준비 확인 실패는 일부 서비스가 적용된 상태일 수 있다. Jenkins 콘솔, Compose ps/logs, `~/.tritrack-deploy/pending`의 단계와 SHA를 함께 확인한다.
- 샘플 실패 또는 중단 시 로그에서 해당 실행 결과를 확인한다. 미해결 pending은 다음 배포를 차단한다. 샘플 성공이 확인되면 pending을 같은 디렉터리의 `done-<전체 SHA>`로 옮긴다. 다시 실행하기로 결정했다면 pending을 별도 보관하고 수동 빌드한다. 프로세스 강제 종료로 lock 디렉터리가 남으면 두 경로 모두 종료된 것을 확인한 뒤 빈 lock을 제거한다. 실행 중인 릴리스 디렉터리는 Compose 마운트에 사용된다.
- 대체 경로는 기본 비활성이다. Jenkins 작업을 비활성화하고 진행 중인 빌드 종료 후 컨트롤러를 `docker compose -f infra/cicd/docker-compose.jenkins.yml stop`으로 정지한다. 같은 맥북 계정에서 `echo fallback > "$HOME/.tritrack-deploy/mode"` 후 신뢰한 main 체크아웃의 `./scripts/auto_sync.sh`를 수동 실행한다. 스크립트는 컨트롤러의 exited 상태를 확인하고 origin/main을 fetch한다. 비공개 저장소는 호스트의 읽기 전용 Git 자격 증명을 사용한다. 실행 중인 두 경로는 같은 호스트 잠금을 경합한다.
- 복귀 시 대체 실행이 종료된 뒤 모드를 jenkins로 바꾸고 컨트롤러와 작업을 재개한다. 두 경로가 성공 SHA 기록을 공유한다.
