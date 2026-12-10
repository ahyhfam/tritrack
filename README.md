# tritrack
TriTrack Project. (Ai 자동화)

## 개요

공식 인스타그램 프로필은 대회 등록·수정 시 선택 입력한다. 웹 수동 조회와 등록 목록을 사용하는 배치는 공식 홈페이지와 접수처를 먼저 확인한다. 마지막 확정 대회일이 지나면 상세에서 지난 대회와 새 회차 미확인을 표시한다. 지난 회차는 활성 수집 대상으로 남고 새 회차가 확정되어도 이력을 조회할 수 있다.

**Instagram 보조 조회**는 Facebook 페이지에 연결한 TriTrack 전문 계정 하나로 Business Discovery를 호출한다. 웹과 배치 서버의 비공개 환경 설정에 `TRITRACK_META_IG_USER_ID`(TriTrack Instagram 전문 계정 ID), `TRITRACK_META_USER_TOKEN`(Facebook Login 사용자 토큰), `TRITRACK_META_VERSION`(앱이 지원하는 버전, 예: `v27.0`)을 제공한다. 등록 프로필 URL의 username이 조회 대상이다. 공개 Business·Creator 계정을 지원하며 연령 제한 계정은 조회할 수 없다. 계정이나 권한이 준비되지 않으면 프로필 링크와 상태를 표시하고 기존 웹 수집을 계속한다. 토큰은 HTTPS Authorization 헤더에만 넣는다.

필수 권한은 `instagram_basic`, `instagram_manage_insights`, `pages_read_engagement`이다. Business Manager를 통해 페이지 역할을 부여받았다면 `ads_read` 또는 `ads_management`도 필요하다. 앱 역할 사용자의 테스트와 외부 앱 사용자의 접근 요건은 다르다. 후자를 지원할 때는 필요한 권한의 Advanced Access와 App Review 승인 상태를 앱 대시보드에서 확인한다. [Business Discovery 가이드](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-facebook-login/business-discovery) · [필수 권한 및 페이지 조회 명세](https://developers.facebook.com/documentation/instagram-platform/instagram-graph-api/reference/ig-user/business_discovery)

중첩된 media 응답의 after 커서로 다음 페이지를 구성한다. 날짜·정렬 파라미터는 전송하지 않는다. 웹 수동 조회와 배치는 고정된 조회 기간과 커서를 공유하고 로컬에서 게시 시각과 ID를 확인한다. 초기 보완 범위는 12개월·최대 30건이다. 여러 페이지면 범위 안의 최신 유효 공지를 선택하고, 30건 뒤에 커서가 남으면 과거 미확인 범위를 표시한다. 이후에는 최초 범위 종료 시각부터 신규 구간을 추적한다. 기존 회차의 첫 조회는 KST 당일 자정부터 시작한다. 증분 조회에서는 오래된 글이나 중복 ID를 만나도 페이지 끝까지 이어가며, 오류가 나면 같은 구간에서 재개한다.

수동 **정보 갱신**은 체크한 활성 등록만 예약 배치와 같은 공식 수집 경로로 조회한다. 핵심값은 대회일과 신청 기간이다. 날짜만 공개되면 해당 날짜만 표시하고, 공통 접수와 종목별 접수를 구분한다. 회차·종목·참가비·접수방식 누락만으로 Instagram 과거 조회를 시작하지 않는다. 미리보기에서 불확실한 항목과 출처를 확인하고 **변경 저장**으로 반영한다.

등록 삭제는 원본 행에 `is_deleted=Y`를 기록한다. 삭제된 ID와 이력은 보존되며 같은 대회를 다시 등록하면 별도 ID로 다음 배치에 편입된다. 요강에서 표시 회차를 나중에 확인해도 같은 내부 행사로 연결되면 기존 신청 체크와 알림 이력을 유지한다. 일정이 달라지고 동일 행사임을 확인할 근거가 부족하면 연결을 보류한다.

신규 회차는 최초 한 번, 같은 회차는 확정 대회일이나 종목별 접수 시작·마감 변경 시 한 메시지로 안내한다. 출처 충돌은 항목별 검토 대상으로 표시한다. 오류 메시지는 발생시각·대회·단계·오류 유형·실행 ID를 담는다.

비공개 웹의 **Dashboard**에서 KST 기준 개최일·접수기간과 코스별 정원을 월별로 확인한다. 날짜를 확정할 수 없는 대회는 별도로 표시한다. 대회관리 상세의 ‘내가 신청한 대회’ 체크는 회차 단위로 보관한다. 장비 가격은 준비 중이다.

**대회 기록**은 대회명·회차·일자·종목·배번호를 직접 입력한다. 넷타임은 필수이고 건타임은 선택이다. 등록 폼 작성 중 PC와 모바일에서 기록증 바로 아래에 레이스 메모를 표시한다. 메모가 비면 배번호형 카드 장식을 유지한다. 일반 대회사진은 저장 후 상세의 사진 모음에서 확인한다. 모바일에서는 폼 아래 기록증과 메모가 실시간으로 갱신된다. ‘기록 등록’을 한 번 누르면 내부 검증·티켓 발급을 거쳐 저장하고 상세로 이동하며 네 줄 메모의 줄바꿈은 상세까지 유지된다. 등록·상세·목록·대시보드는 업로드한 기록증 1장을 우선 표시하며, 없으면 직접 입력한 값으로 기본 기록증을 표시한다. 기록증은 교체·제거할 수 있고 대회 사진 모음은 별도로 최대 5장을 받는다. JPEG/PNG 파일 헤더에서 읽은 원본 치수 또는 파일 크기가 1200만 화소 또는 2MiB를 초과하면 브라우저에서 방향과 비율을 유지해 전송 한도 안으로 줄인다. 브라우저는 변환 결과의 헤더 치수와 실제 바이트 수를 다시 확인한다. 서버는 이미지를 재검증하고 메타데이터를 제거한다. 메모는 UTF-8 300바이트까지다. 상세에서 기존 값과 첨부를 불러와 수정·미리보기·저장하거나 대회명과 일자를 확인해 삭제할 수 있다.

Jenkins 수집 작업은 직접 빌드 원인으로 예약·수동을 구분하고, 결과 JSON을 비공개 파일에 원자적으로 저장할 수 있다.

Grafana의 **TriTrack 운영 배치와 API** 대시보드는 운영 실수집, 내부 웹 요청, 외부 공식 출처 요청을 세 구역으로 표시한다. 상단 네 카드에서 최근 운영 배치의 대회 성공·실패, 종료 후 경과 시간, 종료 기록 수신 여부를 확인한다. 아래에는 소요 시간 추이와 웹 API 응답시간·느린 요청 비율 그래프가 있다. 예약·수동 필터를 적용하거나 배치·API·외부 출처 상세를 펼쳐 원인을 확인한다.

등록 대회 수집은 기본 요강과 공지를 먼저 읽고 종목별 대회일·코스·참가비·접수기간의 근거를 확인한다. 부족한 항목이 있으면 해당 대회의 승인된 보완 출처를 제한된 횟수로 조회한다.

수동 등록 대회 배치는 요강, 같은 회차 공지 상세, 고정된 공식 보완 출처를 대조한다. 서울하프는 공동 주최 측의 명시 회차와 양쪽 요강의 행사 근거·일시를 확인하고, 양평은 공식 게시판의 검토된 마감 게시물을 회차·제목으로 대조한다. `--show` 결과에서 대상별 sources와 종목별 evidence로 URL·KST 조회 시각을 확인한다.

Apple Silicon 맥북에서 샘플 배치를 한 번 실행하고, 같은 실행 구간의 JSON 로그와 처리 결과를 Grafana Explore에서 확인한다. 샘플은 성공 1건과 실패 0건을 반환한다. main 대상 PR에서는 GitHub Actions가 단위 테스트를 실행한다.

관리자가 `auto-merge` 라벨을 붙인 같은 저장소의 일반 PR은 최신 `pytest` 성공과 보호 규칙을 확인한 뒤 squash 병합 대상이 된다. 배포를 활성화하면 전용 맥북 에이전트가 main을 다시 테스트하고 모니터링 스택과 샘플 배치를 실행한다.

Grafana 설정, Loki 로그, Prometheus 시계열은 이름이 고정된 외부 Docker 볼륨에 저장한다. 최초 전환 때는 중지된 기존 서비스의 검증된 백업을 빈 볼륨으로 한 번 복원한다. Alloy 위치와 호스트 원본 로그는 기존 위치를 사용한다. 배포 성공 기록에는 서비스 준비, 이번 샘플의 로그 수집과 메트릭 조회까지 필요하다.

경주벚꽃마라톤 수동 수집기는 대회요강과 같은 회차의 접수 공지를 대조해 종목별 마지막 정상값을 별도 SQLite에 보관한다. 신규 회차와 유효한 변경은 실행 결과 JSON에서 확인할 수 있다.

로컬 웹의 **대회 관리**에서 등록한 활성 대회를 선택해 공식 자료를 조회한다. 미리보기에서 변경 전후와 근거를 확인하고 **변경 저장**을 눌러 웹 DB에 수동 확인 이력을 남긴다. 활성 대회는 등록 직후 체크할 수 있고 배치 이력이 없으면 ‘기존값 없음’부터 비교한다. 체크하거나 해제하면 편집·상세가 닫힌다. 미저장 입력이 있을 때 초기화를 취소하면 입력과 체크 목록을 유지한다.

8040 대회관리 목록에서 웹 수동 검증과 Jenkins의 최근 운영 배치 결과를 각각 확인할 수 있다. 대회명을 누르면 이번 관측과 마지막으로 저장된 회차의 확정값, 항목별 공식 출처를 볼 수 있다.

## 운영 배치 결과 조회

기존 웹 실행 명령에 운영 실수집 DB 경로를 명시한다. 아래 두 변수에는 각각 웹 등록 DB와 배치가 쓰는 실수집 DB 경로를 지정한다.

```bash
python -m src.race_web --port 8040 --db "${WEB_DB:?웹 등록 DB 경로 필요}" --batch-db "${BATCH_DB:?실수집 DB 경로 필요}"
```

브라우저에서 `http://127.0.0.1:8040`을 새로고침하면 커밋된 결과를 다시 읽는다. ‘정보 갱신’은 선택한 대회의 수동 확인 미리보기를 연다. 운영 배치 조회는 대상 ID와 공식 요강·공지 URL 두 개가 모두 일치할 때 연결한다. 수집 실패 뒤에는 이번 관측이 비어 있고 보관된 확정값은 별도로 표시된다. 접수기간이나 참가비의 근거가 없으면 미확인으로 표시한다.

운영 열에 ‘등록 정보 변경’이 보이면 두 등록 목록의 주소를 대조한다. ‘미수집’은 대응하는 수집 자료가 없는 상태다. ‘조회 불가’이면 설정과 파일의 존재·읽기 권한·실수집 DB 유형을 확인하고 쓰기 잠금이 풀린 후 새로고침한다. 이때 웹 등록과 기존 수동 이력은 계속 사용할 수 있다.

## 구조

```mermaid
flowchart LR
    Official[공식 홈페이지·접수처] --> Edition[회차·대회일 판정]
    Auth[TriTrack 전문 계정 · Facebook Login] --> Meta[Meta Business Discovery]
    Profile[등록 프로필의 username] --> Meta
    Meta --> Cursor[대상별 기간·커서·게시물 ID]
    Cursor --> Edition
    Edition --> Archive[지난 대회·새 회차 미확인]
    Edition --> Review[항목별 근거 확인]
    Review --> Notify[신규 회차 또는 확정 일정 변경 알림]
    Registry[대회관리 등록·확정값] --> Calendar[KST 월별 캘린더]
    Snapshot[공식 배치 스냅샷 읽기 전용] --> Calendar
    Source[직접 입력 폼] --> Live[실시간 기록증과 메모]
    Source --> Inspect[JPEG·PNG 헤더와 바이트 확인]
    Inspect --> Encode[초과 시 방향 유지 축소 및 출력 헤더 검사]
    Encode --> Register[기록 등록]
    Register --> Ticket[입력 검증 및 티켓 발급]
    Ticket --> Confirm[같은 입력은 동일 티켓으로 저장·재시도]
    Confirm --> DB[별도 비공개 records.sqlite]
    DB --> Cert[개인 기록증 BLOB 또는 직접 입력 기본 기록증]
    Cert --> Detail[상세·목록·최근 기록]
    DB --> Gallery[상세 사진 모음과 메모]
    DB --> Recent[대시보드 최근 기록·신청 상태]
    UI[src/race_ui 공통 헤더·제목 자산 슬롯] --> Calendar
    Detail --> Edit[기존 첨부 선택·수정 미리보기]
    Edit --> Inspect
    Encode --> Version
    Edit --> Version[버전 확인 후 원자적 갱신]
    Detail --> Delete[대회명·대회일 확인 후 삭제]
    Delete --> Version
    Version --> DB
    UI --> Detail
```

개인 DB는 웹 등록 DB와 같은 디렉터리의 `<등록 DB 파일명>.records.sqlite`이며 파일 생성 권한은 0600이다. 대회 사진은 personal_photo, 업로드 기록증은 personal_certificate, 메모는 personal_record에 저장한다. 브라우저는 같은 루프백 서버의 사진 경로를 사용한다. 이번 작업의 원본 배너·장식 인계본은 다운로드 확인 전까지 적용 대기 상태다. 기존 배너는 `src/race_ui/hero-original-*.png`에 있고 제목·신발·안전핀 연결 위치는 `records.js`의 `data-title-asset`과 `data-artwork`다.

### 격리 확인

```bash
python -m pip install -r requirements.txt playwright
python -c 'import sqlite3; assert sqlite3.sqlite_version == "3.55.0"'
case_dir=$(mktemp -d)
TRITRACK_TELEMETRY_DIR="$case_dir/logs" python -m pytest -q
python -m tests.manual_web_smoke
# PATH에서 chromium을 찾을 수 있는 환경에서 실행
python -m tests.records_browser_smoke "$case_dir/captures"
TRITRACK_TELEMETRY_DIR="$case_dir/logs" python -m src.race_web --db "$case_dir/registry" --fixture fixtures/cherry
```

로컬 서버의 `/#dashboard`, `/#records`, `/#record-new`에서 확인한다. 브라우저 검증은 임시 DB·합성 대회와 단색 JPEG/PNG용 픽셀 데이터를 사용한다. 브라우저 캡처는 지정한 디렉터리에 남긴다. 브라우저 스모크는 FIX06-PC.png와 FIX06-mobile.png를 생성하고 임시 SQLite에서 등록 건수를 확인한다. 필수값 누락, 저장 거절, 저장 성공 후 응답 유실 및 동일 티켓 재시도를 재현한다.

### 261207TT003U_FIX03 날짜와 일반 사진

등록·수정의 회색 네이티브 날짜 선택기는 회차 크기의 외곽 안에 배치한다. 일반 사진은 선택기가 전달한 JPEG/PNG 바이트를 확인하고 MPO 대표 프레임을 단일 JPEG로 변환한다. RAW는 사진 번호와 JPEG 변환 안내를 표시한다. 실물 iPhone 선택기가 제공한 파일 형식은 미확인이다.

### 261207TT003U_FIX02 화면 구조

대회 기록의 등록·수정은 공통 폼에서 회차와 네이티브 대회일의 바깥 치수를 맞춘다. 상세·수정의 이동과 삭제는 등록 취소와 같은 보조 버튼 스타일을 공유한다. 목록 제목·버튼 묶음과 첫 기록 카드 사이에는 줄바꿈 후에도 12px 여백을 둔다.

합성 기록 레이아웃 측정과 화면 6장 캡처는 `python -m tests.records_layout_smoke /tmp/fix02-captures`로 재현한다. 모바일은 기본 WebKit이며 Chromium으로 대체하려면 `--mobile-engine chromium`을 붙인다.

### 261207TT003U_FIX01 재현

실물 iPhone의 디코더 치수 차이는 아직 확인 전이다. 합성 JPEG 4032×3024를 선택하고 브라우저의 naturalWidth와 naturalHeight가 각각 절반을 보고하게 하면 이전 버전은 원본을 보내 미리보기에서 400을 받는다. FIX01의 사진·기록증 공통 처리는 PNG IHDR 또는 JPEG SOF에서 원본 크기를 읽고, 필요한 경우 축소한 뒤 실제 전송할 이미지의 치수·바이트를 검사한다. 치수를 확인할 수 없으면 해당 첨부를 안내한다. 등록의 취소와 상세의 목록·수정은 기존 버튼 CSS를 공유하며, 모바일 등록 폼에서는 기본 날짜 선택기를 유지한다.

Chromium은 PATH에서, WebKit은 Playwright 설치 경로에서 실행한다. 두 엔진의 1280px 및 320px 작업은 신규·수정의 전송 본문을 Pillow로 열어 4032×3024 → 4000×3000, 회전 후 3000×4000, 작은 PNG 원본 보존을 확인한다. WebKit 실행 파일이 없으면 해당 두 경우가 skip으로 표시된다.

```bash
python -m playwright install webkit
python -m pytest -q -rs tests/test_record_image_headers.py
```

### 261207TT003U 인계

| 신규 메서드 | 정확한 중계 경로 | 최대 요청 본문 |
| --- | --- | ---: |
| POST | `/api/record-update` | 16,842,760바이트 |
| POST | `/api/record-delete` | 65,536바이트 |

배포 승인 후 기존 Tailscale 소유자 인증, 동일 출처 및 JSON 검사 아래 두 경로만 추가한다. 새 GET 경로는 필요 없다. 목록 응답의 revision과 ID로 수정·삭제 시점을 확인한다. 이전 DB의 revision 기본값은 0이다. 삭제 ID를 보관해 예전 등록 티켓의 재전송으로 기록이 복원되는 것을 차단한다.

배포 전 개인 DB에 SQLite 온라인 백업 API 또는 CLI의 `.backup`을 사용하고 복사본에서 `PRAGMA integrity_check` 결과가 `ok`인지 확인한다. 백업은 원본과 같은 접근권한으로 보관한다. 파일 단순 복사 시에는 쓰기를 먼저 중지하고 WAL의 미반영 변경을 확인한다. 복원 전 서버를 중지하고 현재 DB도 별도 백업한다. 이전 백업을 복원하면 그 뒤의 수정·삭제와 신청 상태 변경까지 되돌아가므로 복원 시점을 확인한다. DB 본체와 다른 시점의 WAL/SHM을 혼용하지 않는다. FIX06 코드만 복원하면 버전 검사와 삭제 티켓 차단이 사라지므로 중계 허용과 열린 탭도 함께 점검한다.

Linux에서 시스템 Python이 다른 SQLite를 사용하면 다음처럼 독립 라이브러리를 준비한다. 동적 링크된 Python 가상환경에서 위 격리 확인 명령을 실행한다.

```bash
git clone --depth 1 --branch version-3.55.0 https://github.com/sqlite/sqlite.git /tmp/tt003sqlite
(cd /tmp/tt003sqlite && ./configure --disable-tcl && make -j4 libsqlite3.so)
export LD_PRELOAD=/tmp/tt003sqlite/libsqlite3.so
```

### FIX04 비공개 중계와 롤백

- 기존 개인 사진과 같은 인증·인가를 거쳐 루프백으로 전달할 신규 라우트는 **GET `^/record-certificate/[0-9a-f]{32}$`** 이다. 인증은 Tailscale 중계가 담당하며 앱은 루프백 바인딩과 로컬 Host 검사를 사용한다. 응답은 `image/jpeg`, `Cache-Control: no-store`이다.
- 정확한 두 POST 경로 `/api/record-preview`, `/api/record-save`에만 요청 본문 한도 **16,842,760바이트**를 적용한다. 각 2MiB 이미지의 base64 2,796,204바이트 × 6에 JSON·티켓용 65,536바이트를 더한 값이다. 기존 기타 POST 한도는 65,536바이트다. 중계에서 개인 URL·ID·요청/응답 본문을 일반 로그에 남기지 않는다.
- 반영 전 앱 쓰기를 멈추고 개인 SQLite를 일관된 백업으로 보관한다. 새 코드는 기존 DB에 `personal_certificate` 테이블만 추가하고 새 저장은 기록·사진·기록증을 한 트랜잭션으로 처리한다. 이전 버전은 이 테이블을 사용하지 않으므로 코드 롤백 시 DB를 유지한다. 과거 백업 복원은 이후에 저장된 개인 기록까지 되돌리므로 별도 복구 절차에서만 수행한다.
- `tests/test_personal_records.py`는 2MiB 이미지 6장의 로컬 HTTP 미리보기·저장, 과거 스키마 보존, EXIF 제거, 파일·픽셀 제한을 검증한다. 브라우저 스모크에서 `FIX04-before-1280.png`, `FIX04-upload-1280.png`, `FIX06-mobile.png`를 비교한다. 운영 인계 시 실제 중계에서도 미인증 요청 거절과 인증 사용자의 이미지 조회·최대 용량 저장을 확인한다.

```mermaid
flowchart LR
    Causes["Jenkins 직접 빌드 원인"] --> Run
    Run --> Validate["비공개 임시 JSON 검증"] --> Latest["latest-result.json"]
    Run["실수집 · 예약 / 수동"] --> Op["operations.log · KST JSONL"] --> AlloyOps["Alloy"] --> LokiOps["Loki"] --> GrafOps["TriTrack 운영 배치와 API"]
    GrafOps --> Summary["최근 배치 카드 · 소요 시간 추이"]
    GrafOps --> ApiCharts["API 평균·p50·p95(ms) / 500ms 초과 비율(%)"]
    GrafOps --> Details["접힌 배치 · API · 공식 출처 상세"]
    WebAPI["8040 API"] --> Hist["web.prom · 응답시간 히스토그램"] --> Exp["내부 textfile exporter"] --> PromOps["Prometheus"] --> GrafOps
    JBatch["Jenkins 실수집"] --> BatchStore["배치 SQLite"]
    BatchStore -->|"mode=ro · 커밋된 스냅샷"| WebRace["8040 대회관리"]
    WebRace <-->|"등록·수동 이력"| WebStore["웹 전용 SQLite"]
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
    D --> V["릴리스별 venv · pytest"] -->|성공| C["이관 표식 확인 · monitoring Compose"]
    C --> R["Grafana DB · Loki · Prometheus · Pushgateway 준비 확인"]
    R -->|성공| B["샘플 1회"] --> Q["같은 run_id 로그 · 같은 성공 시각과 처리 결과"]
    Q -->|성공| OK["done-SHA"]
    R -->|시간 초과| F1["pending에 단계와 서비스 보존"]
    B -->|실패| F1
    Q -->|실패| F1
```

배치 진입점은 `src/main.py`, 로그와 메트릭 구현은 `src/common/`, 스택 설정은 `infra/monitoring/`에 있다. Pushgateway 주소는 호스트에서 기본값 `http://localhost:9091`을 사용한다. 같은 Compose 네트워크에서 배치를 실행할 때는 `PUSHGATEWAY_URL=http://pushgateway:9091`로 지정한다.

## 로컬 웹 대회관리

```mermaid
flowchart LR
    Select["활성 대회 선택"] --> Registry["운영 등록표 · 승인 URL 쌍"]
    Registry --> Collector["공식 출처 수집기 · 회차와 코스별 근거 검증"]
    Collector --> Preview["메모리 미리보기 · 관측 시각과 변경 전후"]
    Batch["운영 배치 DB"] -->|읽기 전용 확정값| Preview
    Web["웹 SQLite"] -->|이전 수동 확인| Preview
    Preview -->|취소 또는 만료| End["폐기"]
    Preview -->|변경 저장| Check["배치 공유 잠금 · 웹 쓰기 트랜잭션 안에서 기준 재검사"]
    Check -->|기준 변경 · 갱신 중 · 확인 불가| Retry["저장 중지 · 재조회"]
    Check -->|유효한 변경과 이력| Web
```

1. 대회 요강 URL과 대회 공지 URL을 등록한다. 활성 대회는 등록 원본을 수동으로 조회할 수 있다. 전용 계획이 없으면 예약 배치와 같은 일반 수집기를 사용한다.
2. 체크한 뒤 **정보 갱신**을 누른다. 대회별 공식 수집기를 한 번 호출하고 코스·항목별 근거, 변경 전후와 KST 시각을 표시한다. 취소하거나 다른 메뉴로 이동하면 저장하지 않는다.
3. **변경 저장**을 누르면 유효한 변경을 웹 DB에 한 트랜잭션으로 저장한다. 실패·미공개·근거 충돌은 확정값을 유지한다. 미리보기 유효시간은 15분이다. 기준이 바뀌거나 서버가 재시작되면 재조회한다.
4. 목록의 대회명을 눌러 상세에서 수동 확인과 운영 배치를 각각 확인한다. 코스별 표는 좁은 화면에서 좌우로 스크롤할 수 있다.

**확정값 비교.** 상세와 미리보기는 최신 회차의 종목·필드별 기준을 공유한다. 배치는 저장된 회차의 필드별 근거 시각을, 수동은 해당 필드를 변경 저장한 시각을 사용한다. 이전 형식의 수동 이력은 실제 변경 항목에 남은 근거 시각을 사용한다. 누적값이나 배치의 마지막 시도 시각으로 다른 필드의 시각을 채우지 않는다. 같은 회차에서 양쪽 기록의 시각을 비교할 수 없거나 동률에 값이 다르면 상세에 두 근거를 표시하고 그 대회의 저장 후보를 만들지 않는다. 새 회차에는 이전 회차 값을 이월하지 않는다.

예를 들어 같은 종목에서 수동 4만 원 이후 배치가 5만 원을 확정하면 다음 4만 원 관측은 5만 원 → 4만 원 후보가 된다. 저장은 웹 이력만 추가하며, 상세의 다른 종목·필드에는 각자의 확정 근거가 남는다. 배치가 사용하는 `<배치 DB>.lock`에 읽기 권한이 필요하다. 외부 조회가 끝나고 저장을 누를 때만 짧게 공유 잠금을 사용한다. 잠금 파일 누락, 배치 실행 표식, 기준 변경 시 재조회한다.

### 격리 재현

저장소 루트에서 Python 3.12와 `requirements.txt` 의존성을 설치한 환경을 사용한다.

```bash
python -m pytest -q
python -m pytest -q tests/test_race_manual.py
# 브라우저 검증용 추가 도구. 시스템 chromium 또는 Playwright Chromium을 사용한다.
python -m pip install playwright
python -m playwright install chromium
python -m tests.manual_web_smoke
```

HTTP 검증은 임시 웹 DB와 합성 배치 DB를 만들고 5개 대회 중 2개를 선택해 호출 수, 실패 후 재시도, 취소, 기준 변경 및 재시작 후 이력을 확인한다. 브라우저 검증은 별도의 임시 루프백 포트에 가상 수집기를 연결해 1280px·375px에서 다섯 대회의 상세와 목록, 등록·수정·실패, 조회와 저장을 점검한다. 두 검증 모두 로컬 자료만 사용한다. 동일 회차의 역전·동률·시각 누락과 회차 전환은 HTTP 테스트의 `test_same_edition_field_confirmation`에서 재현한다. `test_new_target_and_save_lock`은 외부 조회 중 배타 잠금 획득, 저장 경합 차단과 중복 저장을 확인한다. 브라우저 검증은 신규 등록 후 첫 미리보기, 미저장 편집의 취소·동의와 체크 해제도 포함한다.

직접 확인하려면 다음처럼 새 웹 DB와 fixture 모드로 실행한다. 브라우저에서 `http://127.0.0.1:8041`을 열어 운영 등록표의 주소 쌍으로 대회를 등록한다.

```bash
test_dir=$(mktemp -d)
python -m src.race_web --db "$test_dir/test.sqlite" --port 8041 --fixture fixtures/cherry
```

## 경주벚꽃마라톤 수동 수집

```mermaid
flowchart LR
    S["기본 HTML fixture 또는 명시한 공식 사이트"] --> V["회차·필수 값·KST 날짜·공지 대조"]
    V -->|정상 종목| D["별도 SQLite의 마지막 정상값"] --> C["신규 회차 1건 또는 종목별 변경"]
    V -->|충돌·누락| R["확인 필요 기록 · 해당 종목 정상값 보존"]
    S -->|명시적 빈 결과 또는 수집 실패| E["empty 또는 failed · 저장값 보존"]
```

저장소 루트에서 Python 3.12로 실행한다.

```bash
python -m src.cherry
python -m src.cherry --db /tmp/cherry-demo.sqlite
python -m src.cherry --live
```

기본 입력은 제33회 요강과 빈 공지 목록을 담은 작은 fixture다. 첫 실행은 종료된 회차의 종목 3개를 저장하고 후보는 0건을 반환한다. 기본 파일은 `~/.tritrack-collector/cherry-fixture.sqlite`, 실사이트를 명시하면 `cherry-live.sqlite`다. `--db`에는 수집 전용 파일을 지정한다. 다른 로컬 자료는 `--fixture 디렉터리`로 선택하며 `guide.html`, `list.html`, 목록에서 선택한 게시글별 `notice-번호.html`을 사용한다.

`races`의 키는 원본 사이트 대회 ID·회차·종목이다. 대회명, KST 출발 일시와 장소, 종목별 접수 시작·마감·원화 참가비, 요강 URL과 마지막 값 수집 시각을 저장한다. 같은 값이면 기존 행과 시각을 유지한다. `reviews`에는 확인 사유, 원문 URL, 최초 관찰 시각이 남는다. `candidates`는 해당 실행에서 커밋한 신규·변경 목록이다. 종료 회차는 보관만 한다.

실사이트 모드는 공식 요강과 지정된 공지 목록 한 페이지, 제목에 같은 회차와 접수·참가비가 표시된 해당 게시판의 공개 상세만 GET한다. 요청 타임아웃은 8초이며 리디렉션은 거부한다. 홈페이지의 다른 링크나 첨부물은 열지 않는다. `empty`는 요강의 명시적 빈 결과, `failed`는 통신·구조 오류(종료 코드 1), `review`는 값 확인이 필요한 상태다. 공지 목록의 ‘총 0건’과 고정 공지가 함께 표시될 수 있어 게시글 링크도 확인한다.

## 맥북 실행 및 확인

1회 이관과 수동 첫 배포 후, 해당 릴리스 디렉터리에서 아래 명령으로 상태를 확인한다. 샘플은 배포 경로가 한 번 실행한다.

```bash
docker compose -p monitoring -f infra/monitoring/docker-compose.yml ps
tail -n 2 "$HOME/.tritrack-deploy/logs/app.log"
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

아래 1회 이관을 완료한 뒤 승인된 에이전트 계정에서 모드를 지정하고 작업을 활성화한 뒤 **Build Now**를 한 번 실행한다. 첫 실행도 Compose 전에 해당 main SHA의 pytest를 수행한다.

```bash
install -d -m 700 "$HOME/.tritrack-deploy"
echo jenkins > "$HOME/.tritrack-deploy/mode"
```

콘솔에서 SHA와 테스트 결과를 확인하고 `docker compose -p monitoring -f infra/monitoring/docker-compose.yml ps`로 서비스를 확인한다. 호스트 로그는 `~/.tritrack-deploy/logs/app.log`에 쌓인다. 위 Grafana 쿼리로 같은 배치의 로그와 메트릭을 대조한다. 같은 SHA에서 Build Now를 다시 실행하면 성공 기록을 읽고 종료한다.

### 실패 대응과 대체 경로

- pytest 실패는 Compose 호출 전에 종료된다. Compose 또는 준비 확인 실패는 일부 서비스가 적용된 상태일 수 있다. Jenkins 콘솔, Compose ps/logs, `~/.tritrack-deploy/pending`의 단계와 SHA를 함께 확인한다.
- 샘플 또는 조회 실패는 `pending`과 `sample-<SHA>.jsonl`에 남는다. 자동 실행을 중지하고 실행 중인 프로세스가 없는지 확인한다. `ready` 실패는 샘플 실행 전이다. `sample` 또는 `verify` 실패는 이미 실행됐을 수 있으므로 자동 재시도하지 않는다. 보관한 stdout에서 종료 로그의 run_id, 성공 시각, 처리량, 소요 시간을 확인한다. 샘플이 성공 종료하고 조회 단계(`verify`)에서 중단된 경우에만 아래 명령으로 조회를 다시 검증한다.

  ```bash
  state="$HOME/.tritrack-deploy"
  sha=$(awk '{print $1}' "$state/pending")
  (
    set -e
    mkdir "$state/lock"
    trap 'rmdir "$state/lock"' EXIT
    test "$(awk '{print $1, $2}' "$state/pending")" = "$sha verify"
    for service in loki prometheus; do
      docker run --rm -i --network monitoring_default \
        -v "$state/releases/$sha/infra/monitoring/probe.py:/probe.py:ro" \
        python:3.12-alpine python /probe.py verify "$service" < "$state/sample-$sha.jsonl"
    done
    mv "$state/pending" "$state/done-$sha"
  )
  ```

  샘플 증거가 없거나 조회가 실패하면 pending을 보존한다. 원인과 중복 실행 가능성을 검토한 뒤 승인된 재배포에 한해 pending을 별도 보관한다. 강제 종료로 남은 lock은 두 경로와 이관 프로세스가 종료됐음을 확인한 후 제거한다.
- 대체 경로는 기본 비활성이다. Jenkins 작업을 비활성화하고 진행 중인 빌드 종료 후 컨트롤러를 `docker compose -f infra/cicd/docker-compose.jenkins.yml stop`으로 정지한다. 같은 맥북 계정에서 `echo fallback > "$HOME/.tritrack-deploy/mode"` 후 신뢰한 main 체크아웃의 `./scripts/auto_sync.sh`를 수동 실행한다. 스크립트는 컨트롤러의 exited 상태를 확인하고 origin/main을 fetch한다. 비공개 저장소는 호스트의 읽기 전용 Git 자격 증명을 사용한다. 실행 중인 두 경로는 같은 호스트 잠금을 경합한다.
- 복귀 시 대체 실행이 종료된 뒤 모드를 jenkins로 바꾸고 컨트롤러와 작업을 재개한다. 두 경로가 성공 SHA 기록을 공유한다.

## 기존 모니터링 데이터 1회 이관

| 서비스 | 중지된 원본 | 새 외부 볼륨 | 복원 소유자 UID:GID |
| --- | --- | --- | --- |
| Grafana | 컨테이너의 `/var/lib/grafana` 전체 | `tritrack-grafana-data` | 472:0 |
| Loki | 컨테이너의 `/loki` 전체 | `tritrack-loki-data` | 10001:10001 |
| Prometheus | `/prometheus`에 연결된 기존 익명 볼륨 | `tritrack-prometheus-data` | 65534:65534 |

### 점검과 백업

1. `./scripts/migrate_monitoring.sh`는 계획만 출력한다. 실제 전환 전 복구 담당자와 다운타임을 정하고 백업과 신규 볼륨을 위한 공간을 확보한다. Jenkins 작업과 대체 실행을 중지한다. 기존 프로젝트 이름은 `monitoring`이다. 기존 Compose 파일로 컨테이너 ID, 각 Mount의 Source/Name과 Destination, Grafana 설정 한 건, Loki 로그 한 줄, 특정 시각의 Prometheus 값과 쿼리를 기록한다. Alloy 위치 볼륨 `monitoring_alloy-data`와 호스트 로그 디렉터리도 식별·백업한다.
2. **기존 릴리스**에서 `docker compose -p monitoring -f infra/monitoring/docker-compose.yml stop`을 실행한다. 컨테이너와 익명 볼륨을 그대로 보관한다. 각 서비스가 정상 종료됐는지 확인하고, 보관한 컨테이너 ID에서 아래처럼 전체 트리를 복사한다. Grafana SQLite의 WAL/SHM, Loki WAL과 인덱스, Prometheus WAL과 TSDB 블록도 대상이다. 아래 변수는 실제 확인한 컨테이너 ID이고, 현재 디렉터리는 백업을 보관할 상위 디렉터리다. 출력된 신규 디렉터리 경로를 이후 단계의 BACKUP_DIR로 사용한다.

   ```bash
   # 261205TT002C_FIX02: 백업 복사가 모두 성공한 경우에만 매니페스트를 만든다.
   (
     set -eu
     umask 077
     backup_dir=$(mktemp -d "$PWD/tritrack-backup.XXXXXXXX")
     cd "$backup_dir"
     pwd -P
     docker cp -a "$GRAFANA_ID:/var/lib/grafana/." - > grafana.tar.part
     mv grafana.tar.part grafana.tar
     docker cp -a "$LOKI_ID:/loki/." - > loki.tar.part
     mv loki.tar.part loki.tar
     docker cp -a "$PROMETHEUS_ID:/prometheus/." - > prometheus.tar.part
     mv prometheus.tar.part prometheus.tar
     shasum -a 256 grafana.tar loki.tar prometheus.tar > SHA256SUMS.part
     shasum -a 256 -c SHA256SUMS.part
     mv SHA256SUMS.part SHA256SUMS
     shasum -a 256 SHA256SUMS
   )
   ```

3. `tar -tvf`로 루트 기준 상대 경로, 소유권과 실제 데이터 파일을 확인한다. 일반 파일과 디렉터리만 허용한다. Grafana DB와 플러그인, Loki chunks/WAL, Prometheus WAL/블록이 **원본의 데이터**인지 검증한다. 격리 복원 후 위에 기록한 설정·로그·시계열 조회가 일치해야 운영 복구에 사용한다. 백업을 읽기 전용으로 보관하고 검증한 목록의 SHA-256을 별도로 기록한다. 백업에는 서비스 자격 증명이 포함될 수 있다.

### 오프라인 복원과 재시작

운영 승인 후 같은 Docker context와 에이전트 계정에서 `./scripts/migrate_monitoring.sh --apply "$BACKUP_DIR" "$VERIFIED_MANIFEST_SHA256"`를 한 번 실행한다. 스크립트는 배포 잠금을 획득하고 기존 스택 정지와 이관 저널을 확인한다. 세 볼륨 모두 비어 있어야 한다. 아카이브 해시·경로·구조를 검사하고 서비스 소유권으로 복원한 후 Grafana DB 무결성을 검사한다. 세 볼륨의 `.tritrack-fix01`과 호스트의 `migration.done`에 같은 목록 해시가 남는다. Grafana의 첫 실행은 이 복원 이후다.

이후 Jenkins 또는 승인된 대체 경로로 배포한다. 배포는 Compose 적용 전 호스트 기록과 세 볼륨 표식을 대조한다. Compose를 직접 실행할 때도 데이터 서비스가 시작되려면 복원 표식 검사가 통과해야 한다. 준비 확인은 내부 네트워크에서 서비스별 90초까지 재시도한다. Compose 시작 제한은 120초다. 샘플 후 Loki와 Prometheus 조회도 각각 90초까지 재시도한다. 보관한 대조 항목과 Alloy의 수집 위치, 호스트 원본 로그를 첫 배포에서 함께 확인한다.

중단되면 `migration.pending`, 볼륨 내용, 백업 원본과 체크섬을 보존한다. 이 상태에서 재실행하면 복사를 거부한다. 표식을 수동 생성하거나 부분 복원 볼륨 위에 다시 풀지 않는다. 원복하려면 운영자를 통해 기존 이미지·설정과 **기존 데이터**를 연결한다. 기존 컨테이너가 보존되어 있으면 해당 컨테이너를 재시작하고, 이미 교체됐다면 검증한 백업을 별도의 빈 저장소에 복원해 기록한 데이터를 확인한다. 새 시도는 부분 볼륨을 별도 보관하고 빈 대상을 준비한 뒤, 이전 저널을 함께 보관하는 별도 복구 결정이 필요하다. 이관 스크립트에는 삭제나 강제 재실행 옵션이 없다.

### 등록 대회 1회 수집과 맥 로컬 미리보기

`python -m src.tritrack`은 경주·쉬엄쉬엄·고양·서울·양평의 공식 요강과 공지 주소 쌍을 확인한 뒤 활성 대상만 순차 처리한다. 기본 자료는 경주 fixture와 `fixtures/tritrack.json`의 공개 문구 발췌·접근 실패 사례다. 기본 대상 ID는 예시이며 실제 ID는 등록 목록 가져오기로 유지한다. 시간은 KST ISO 형식이다.

```mermaid
flowchart LR
  A[맥 등록 목록 읽기 전용] --> B[전용 SQLite]
  B --> C[활성 여부와 허용 URL 쌍 확인]
  C --> D[fixture 또는 명시적 실수집]
  D --> I[서울·양평 요강 본문의 회차와 대회일 대조]
  I --> E[대상별 결과와 검증된 회차]
  E --> F[회차 최초 저장 또는 KST 대회일 변경]
  F --> G[로컬 Slack 미리보기]
  D --> H[배치 오류 미리보기]
```

맥에서 새 미리보기 DB 경로를 지정한다. 첫 명령은 ID·이름·활성·요강 URL·공지 URL만 읽는다. 두 번째 명령이 수동 배치 1회이며 세 번째 명령은 저장된 결과만 출력한다.

```sh
python -m src.tritrack --db ~/fixture-preview.sqlite --import-targets "$REGISTRY_DB"
python -m src.tritrack --db ~/fixture-preview.sqlite
python -m src.tritrack --db ~/fixture-preview.sqlite --show
```

실수집은 별도 새 경로에서 위 세 명령 모두에 `--live`를 추가한다. 가져오기를 생략하면 예시 목록을 사용한다. JSON의 observed는 마지막으로 읽은 일정이며 verified는 공식 회차가 식별되어 저장된 자료다. 접수 일부는 확인 필요로 남을 수 있다. URL 불일치·비활성은 건너뛴다. 상세 확인이 필요하거나 접수 연도가 없는 일정은 보류한다. 한 대상의 HTTP 실패는 다음 대상 진행을 막지 않는다.

previews는 누적된 로컬 메시지다. 실제 Slack 연결·발송·자동 재전송 기능은 없다. 승인된 테스트 채널이 정해진 뒤 최초 등록과 통제된 오류 각 한 건을 별도로 확인해야 한다. 실행 프로세스가 중단된 흔적은 다음 수동 배치에서 확인한다.

#### 맥 브라우저에서 조회

위 수동 배치로 만든 격리 DB를 명시해 실행한다.

```sh
python -m src.tritrack_preview --db ~/fixture-preview.sqlite --port 8042
open http://127.0.0.1:8042/
```

두 번째 명령은 다른 터미널에서 실행한다. 서버는 loopback에서 시작 시점의 저장 자료를 표시한다. 최근 수집 자료와 검증된 회차, 종목별 한국시간 일정, 공식 출처 및 Slack 미리보기를 확인할 수 있다. 이후 배치 결과를 보려면 Ctrl+C로 종료하고 같은 서버 명령을 다시 실행한다. 화면 조회는 수집이나 발송을 실행하지 않는다.

#### 승인된 Slack 테스트 채널 수동 검증

일반 수집과 브라우저 조회는 메시지를 전송하지 않는다. 채널 소유자가 테스트 채널 ID를 승인한 뒤, 해당 채널에 참여한 `chat:write` 봇의 토큰을 보안 환경 설정에서 `TRITRACK_SLACK_BOT_TOKEN`으로 주입하고 승인된 ID를 `TRITRACK_APPROVED_TEST_CHANNEL`에 설정한다. 채널 이름 대신 승인받은 C로 시작하는 ID를 두 명령에 직접 지정한다.

```sh
python -m src.tritrack_slack --db ~/fixture-preview.sqlite --test-mode --channel C_APPROVED_ID --event registration
python -m src.tritrack_slack --db ~/fixture-preview.sqlite --test-mode --channel C_APPROVED_ID --event error
```

`C_APPROVED_ID`는 교체할 자리다. 두 명령은 각각 경주 fixture를 과거 기준일로 검증한 최초 등록과 메모리에서 발생시킨 수집 시간 초과를 사용한다. 이력과 분리된 test_deliveries에 시각·채널·메시지·결과가 남는다. 브라우저 서버를 재시작하면 결과를 볼 수 있다. 같은 fixture DB를 계속 사용한다. DB별·종류별 1회이며 결과가 있으면 수동 재호출도 기존 결과를 반환한다. success는 Slack이 확인한 성공, failed는 명시적 거절, unknown은 네트워크 단절·프로세스 중단 등으로 전달 여부를 확인할 수 없는 상태다. unknown은 승인 채널에서 직접 대조한다.

#### 회차별 알림 기준 (261205TT005U_FIX01)

공식 회차 번호(경주·양평) 또는 공식 대회명에 붙은 연도(서울)로 회차를 식별한다. 회차와 대회일을 확인해 처음 저장하면 접수 연도·마감·추가 접수 확인이 남아 있어도 종목을 묶어 최초 등록을 한 건 기록한다. 날짜 미확정·회차 미식별·종료 회차는 대회 알림 대상에서 제외한다. 기존 editions 행은 이미 저장된 회차로 간주한다.

같은 회차에서 마지막 확정 대회일과 새 대회일의 KST 달력 날짜가 다를 때만 이전 날짜와 새 날짜를 기록한다. 접수·종목·시간만 바뀌거나 대회일이 처음 확인되면 변경 알림은 생기지 않는다. 미확정·실패 시 마지막 확정일을 유지한다. 승인 채널용 기존 수동 테스트 명령의 `--event date-change`는 격리 fixture에서 합성한 날짜 변경 한 건을 사용한다.

서울·양평은 같은 요강 본문의 명시적 회차와 대회일을 함께 확인한다. 지난 회차 공지는 제외하고, 서울의 추가 접수·변경은 현재 회차를 명시한 개별 공지 제목에서만 반영한다. 새 회차 공지가 요강보다 앞서거나 요강 회차가 불명확하면 확인 필요로 표시하고 저장된 확정값을 유지한다. 오프라인 fixture의 회차 표제는 이 판별을 재현하기 위한 예시다.

### 수동 실수집 배치의 운영 Slack 발송 (261205TT006U)

`src.tritrack`은 기본 미발송이다. 운영 경로는 실수집 전용 SQLite에 새로 생성된 최초 등록·확정 대회일 변경·집계 오류를 저장한다. 승인 채널을 명시한 배치에서만 이벤트와 같은 트랜잭션에 채널별 대기 행을 만든다. 기본 미발송 배치의 이벤트는 미리보기 이력에만 남는다. 최초 등록·날짜 변경 문구와 오류 집계 기준은 기존 배치를 따른다.

```mermaid
flowchart LR
    A[등록 목록 읽기 전용] --> B[새 실수집 전용 DB]
    B --> C[수동 실수집]
    C --> D[SQLite 수집 결과와 알림 대기]
    D --> E[명시적 발송 및 채널 확인]
    E --> F[Slack 1회 요청]
    F --> G[이벤트별 결과 기록]
```

아래 명령은 향후 승인된 환경의 수동 실행 예시다. 최초 가져오기는 ID·이름·활성 여부·공식 URL 쌍만 복사한다. 기존 fixture·미리보기 DB 경로는 운영 발송 모드에서 거부한다. 등록 목록 가져오기와 상태 조회는 수집이나 발송을 실행하지 않는다.

```sh
python -m src.tritrack --live --production-db "$LIVE_DB" --import-targets "$REGISTRY_DB"
python -m src.tritrack --live --production-db "$LIVE_DB"
python -m src.tritrack --live --production-db "$LIVE_DB" --show
```

발송 승인 후 운영 채널 ID는 `TRITRACK_APPROVED_PRODUCTION_CHANNEL`, 다른 테스트 채널 ID는 `TRITRACK_APPROVED_TEST_CHANNEL`로 설정한다. 두 값과 봇 토큰이 필요하다. 다음 명령은 실수집 한 번을 마치고 이 전용 DB에서 **생성 당시 같은 채널 발송이 승인된 pending 이벤트**를 순서대로 처리한다. 실행자가 지정한 채널 ID가 승인값과 일치해야 한다.

```sh
python -m src.tritrack --live --production-db "$LIVE_DB" --send-slack "$DESTINATION_CHANNEL"
```

맥 Jenkins에서 해당 작업에 사용 가능한 **Secret text** 자격 증명을 준비하고, 승인된 수동 단계에만 Credentials Binding의 `withCredentials([string(credentialsId: '관리자가-지정한-ID', variable: 'TRITRACK_SLACK_BOT_TOKEN')])`을 적용한다. 바인딩 범위 안에서 위 명령을 Groovy 단일 인용 셸 스크립트로 실행한다. 토큰은 환경에서만 읽으며 셸 추적·환경 덤프는 사용하지 않는다.

`--show` 결과의 deliveries에는 event_id, 발송 시도 채널·KST 시각·outcome이 있다. 구버전의 승인 근거가 없는 pending은 archived로 보관한다. pending은 승인 후 미시도, success는 Slack 확인, failed는 명시적 거절, unknown은 전달 여부 미확인이다. 요청 직전에 unknown을 먼저 커밋하며 프로세스가 중단되어도 재시작은 pending만 처리한다. failed와 unknown은 자동 재시도하지 않는다. unknown은 채널과 시각을 대조한다. 발송 결과는 별도 트랜잭션에 남으며 수집 자료와 배치 오류 알림에 영향을 주지 않는다.

### 대회별 공식 보완 출처 (261206TT001U)

```mermaid
flowchart LR
    A[등록된 활성 출처 쌍] --> B[요강과 공지 목록]
    B --> C[공식 게시판·제목·회차가 일치하는 상세]
    B --> D[고정된 주최 기관·공식 접수처 페이지]
    C --> E[회차·대회일·종목 근거 대조]
    D --> E
    E --> F[최근 관측값과 값별 출처·한국시간]
    E --> G[확정 회차 저장과 기존 알림 판정]
```

- 경주는 공식 목록에 연결된 같은 회차의 접수·참가비·일정 상세를 최대 3건까지 읽는다. 제목·본문 또는 일정이 맞지 않으면 보류한다.
- 양평은 등록 공지 화면과 별도로 지정된 tb_bbs1 목록을 읽는다. 상세는 검토된 읽기 경로로 최대 3건이며 제28회 190번 자료는 연도 없는 전체 마감 안내를 원문으로만 남긴다. 종목과 연도·시각이 명시된 접수 일정만 해당 종목의 값으로 사용한다.
- 서울하프는 서울시체육회 요강의 명시적 대회명·회차·일시를 원요강과 대조한다. 새 공지에 이전 대회일을 붙이지 않는다.
- 쉬엄쉬엄은 서울시 모집 공지와 서울시체육회 프로그램의 행사 기간을 대조해 경기 부문의 본접수·사전접수 상태를 구분한다. 시간 없는 행사 시작일을 종목 출발 시각으로 변환하지 않는다. 고정 모집 문서만으로 미래 회차를 발견할 수 없다.
- 고양 원요강이 HTTP 403이면 그 결과를 기록하고, 승인된 2026년 상품 한 건에서 대회명·연도·일시·종목을 대조한다. 추가 상품 검색과 미공개 접수일 추정은 하지 않는다.

출처를 추가할 때는 공식 연결 근거, 고정 URL 또는 허용할 상세 경로와 쿼리, 회차·종목 일치 조건, 요청 상한을 확인하고 과거/신규/충돌 fixture를 함께 검증한다. 네트워크 오류와 추출 실패는 대상별 조회 기록 및 상태 이유로 확인한다. 보완 출처의 값이 충돌한 경우 최근 관측값과 이전 확정값을 구분한다.

오프라인 재현은 새 임시 경로에서 `python -m src.tritrack --db "$FIXTURE_DB"`를 두 번 실행하고 같은 경로에서 `--show`를 실행한다. 기본 fixture에는 고양 원요강의 403과 접수처의 과거 경기, 쉬엄쉬엄의 과거 모집이 포함된다.

양평 제28회 190번 마감 공지는 목록에서 확인한 `bid=tb_bbs1&mode=&no=&mode=view&no=190`과 기존 `bid=tb_bbs1&mode=&mode=view&no=&no=190` 두 표기만 같은 상세로 처리한다. 공식 게시판 경로와 정확한 제목을 대조한 뒤 기존 승인 URL을 한 번만 조회한다. 결과의 전체 마감 원문은 ‘4월 30일’이며 종목별 마감 연도와 시각은 미확인으로 둔다.

### 조건부 공식 출처 보완 (261206TT002U)

```mermaid
flowchart TD
    A[등록된 요강과 공지] --> B[회차와 종목별 네 항목 확인]
    B -->|모두 확인| E[기본값 보존]
    B -->|누락·무효·근거 확인 필요| C[승인된 보완 단계 1회]
    C --> D[대회·회차·종목 및 값 대조]
    D -->|일치| F[부족한 값과 근거 저장]
    D -->|충돌·미공개| G[확인 필요 표시와 마지막 확정값 보존]
```

- 회차와 대회일, 식별 가능한 코스, 종목별 참가비, 접수 시작·마감을 확인한다. 공식 무료는 0원, 선착순 마감은 원문 상태로 기록한다. 미공개는 확인이 필요한 상태로 유지한다. 같은 회차의 재접수·정정 공지가 있으면 기존 일정의 근거를 다시 대조한다.
- `observed`에서 이번 관측값을, `verified`에서 같은 회차의 저장값을 확인한다. 종목의 `evidence`에는 출처와 KST 시각, 기본·보완 이유가 들어가며 `field_status`는 미확인 또는 충돌 필드를 표시한다. 발송 적격 여부는 기존 배치 알림 규칙으로 결정한다.
- `src/race_plans.py`의 `PLANS`에 등록 이름, 기본 URL 쌍, 문서 형식, 보완 유형, 승인한 고정 URL 또는 상세 경로 판별기, 배치당 보완 요청 상한을 지정한다. 기존 형식을 쓰면 같은 처리기를 재사용한다. 다른 문서 형식은 실제 공개 표본에 맞는 파서와 거부 사례 테스트를 추가한다. URL을 수집 대상 전체에 일괄 허용하지 않는다.
- 경주 상세 최대 3건, 양평 게시판·상세 합계 최대 4건, 서울하프 공동 주최 요강 1건, 쉬엄쉬엄 모집·요강 합계 2건, 고양 공식 접수처 1건이다. 한 배치에서 같은 주소의 응답과 실패를 기억한다.

기본 fixture 검증은 `python -m src.tritrack --db "$FIXTURE_DB"`를 두 번 실행한 뒤 같은 경로에서 `--show`로 확인한다. 조건별 요청 수와 보완 범위는 `python -m pytest -q tests/test_conditional_sources.py`로 재현한다.

## 운영 배치와 API 대시보드

신규 운영 배치·API 대시보드 UID는 `tritrack-ops-api`다. 기존 Grafana 대시보드 UID `tritrack-operations`를 교체하지 않는다.

배치와 웹에서 `TRITRACK_TELEMETRY_DIR`에 monitoring Compose의 호스트 로그 디렉터리를 지정한다. 기본은 현재 디렉터리의 `logs`이다. 두 프로세스에는 쓰기 권한이, Alloy와 textfile exporter에는 디렉터리 탐색·읽기 권한이 필요하다. 인스턴스당 8040 웹 프로세스 하나가 파일 하나를 원자적으로 갱신한다. exporter에는 호스트 공개 포트가 없다. 대시보드와 공급자 설정은 `infra/monitoring/dashboards/operations.json`과 `dashboard-provider.yml`에 있다.

- Jenkins 수집 작업에서는 아래 FIX01의 직접 빌드 원인 전달 방식을 사용한다. 독립 CLI의 기존 `--trigger` 옵션과 기본값 manual도 유지한다. 예약 모드의 표준 출력에는 수집 보고서를 남기지 않는다. 수동 모드의 기존 JSON 보고서는 터미널 조회용이므로 수집 로그에 리디렉션하지 않는다. `--show`, 가져오기, fixture와 샘플은 운영 실행 수에 포함되지 않는다.
- `operations.log`에는 KST 시각, 생성된 실행 ID, 실행 유형, 이벤트가 한 줄씩 기록된다. 시작·종료 횟수는 선택 기간의 서로 다른 실행 ID 개수이다. 잠금 충돌은 별도 이벤트로 기록한다. 시작만 있는 경우 실행 중 또는 비정상 중단일 수 있다. 대상 결과는 실행 내 순번으로 연결한다. 종료 상태가 completed여도 일부 대상은 실패할 수 있다. 전송 실패·불명확은 delivery_error, 종료 전 예외는 failed로 남긴다. 대상 0건 완료, 대상별 정상 빈 결과(empty), 조회 기간 내 기록 없음은 별도로 표시된다.
- 내부 API의 누적 요청 수는 웹 프로세스 시작 이후 건수, 요청률은 초당 건수, 4xx·5xx 비율은 최근 5분 요청 중 백분율이다. 지연은 요청 파싱 후 DB 조회부터 응답 생성·쓰기까지 측정한다. 원본 버킷 단위는 초이고 화면에서 ms로 변환한다. p50/p95/p99는 버킷에서 추정한다. 최근 5분 표본 수도 스크레이프 간 증가량 추정치라 소수가 될 수 있다. 트래픽이 없으면 지연과 오류율을 산출하지 않는다. exporter 장애는 Prometheus Targets의 tritrack-web 상태를 확인한다. 웹이 중지되면 마지막 파일이 남으므로 무트래픽만으로 웹 가동 여부를 판단할 수 없다.
- 외부 출처의 요청 수와 평균 지연(ms)은 운영 배치의 실제 읽기 시도에서 집계한다. primary/supplement 그룹의 forbidden(403), timeout, ok를 같은 실행 ID·순번으로 대조한다. 로그에는 대상명·주소·헤더·본문을 기록하지 않는다. 실행 ID는 Loki 조회 때만 파싱한다.

### 격리 검증

```bash
scratch=$(mktemp -d)
TRITRACK_TELEMETRY_DIR="$scratch/logs" python -m pytest -q
python -m pytest -q tests/test_observability.py --basetemp="$scratch/cases"
docker compose -f infra/monitoring/docker-compose.yml config --quiet
```

테스트는 임시 등록 목록·실수집 형식 DB와 가짜 수집기를 사용한다. 격리 스택에서 화면을 재현하려면 빈 Grafana/Loki/Prometheus 저장소만 사용하고 위 테스트의 operations.log를 Alloy 입력에 두 번 이어 쓴다. API 테스트의 web.prom은 먼저 동일 시리즈의 카운터·버킷·합을 0으로 둔 파일을 제공하고 스크레이프 후 실제 테스트 파일로 교체한다. Grafana에서 scheduled를 선택하면 시작과 종료 각 1회, 대상 5건(성공 2, 확인 필요 1, 실패 1, 건너뜀 1)이다. manual에는 잠금 충돌과 대상 0건 완료가 보인다. API 표본은 200·404·500 각 1건이며, 외부 구역에는 기본 출처 403과 타임아웃, 보완 출처 성공이 표시된다.

### FIX02 화면 재현

격리 Grafana에서 **TriTrack 운영 배치와 API**를 열고 시간 범위와 실행 유형을 선택한다. 초기 화면은 카드 4개, 작은 배치 소요 시간 그래프와 API 시계열 2개다. 수집 상태 카드는 선택 기간에 운영 종료 기록이 도착했는지 표시한다. 시작만 있거나 샘플 로그만 있으면 종료 기록 없음으로 표시된다.

같은 5분 구간에서 20·200·600ms 요청을 한 번씩 기록하면 평균은 약 273.3ms, 500ms 초과 비율은 약 33.3%다. 정확히 500ms인 요청은 분자에서 제외된다. 요청 증가가 없는 5분 구간에는 두 그래프 모두 빈 구간이 생긴다. 배치 상세에서 시작·종료·중복과 대상 결과·로그를, API 상세에서 p99·오류율·표본 수·요청률을, 외부 상세에서 공식 출처 403·타임아웃을 확인한다. 운영 반영 전에는 동일 UID `tritrack-operations` 대시보드의 기존 구성을 백업하고 프로비저닝 충돌 여부를 확인한다.

### FIX01 Jenkins 결과 파일 이행

기존 KST 09·14·19시 작업의 수집 단계만 다음 방식으로 이행한다. 기존 배치 계정, 작업 잠금, 자격 증명과 승인된 Slack 옵션은 그대로 사용한다. 먼저 기존 결과 파일을 백업하고, 작업 계정만 접근할 수 있는 결과 디렉터리를 지정한다. 결과 파일은 체크아웃·Jenkins 아티팩트·Alloy 수집 디렉터리 밖에 둔다.

기존 stdout 임시 파일 리디렉션과 후속 JSON 검사·이동을 한꺼번에 파일 옵션으로 교체한다. 새 CLI가 동일 디렉터리의 0600 임시 파일에 기록하고 다시 읽어 `targets`, `previews`, `deliveries` 목록을 검증한 뒤, 잠금을 풀기 전에 `latest-result.json`을 교체한다. 기존 리디렉션이나 후속 이동을 함께 실행하면 빈 stdout으로 올바른 파일을 덮을 수 있다.

다음은 기존 수집 Pipeline 단계에 넣을 예시다. `BATCH_PYTHON`, `BATCH_DB`, `RESULT_DIR`은 현재 작업의 가상환경 Python·배치 DB·비공개 결과 디렉터리를 가리킨다. 이미 사용하던 승인된 배치 옵션이 있다면 같은 명령에 유지한다.

```groovy
script {
    // 261206TT004U_FIX01: 상위 작업이나 설명 문구 대신 현재 빌드의 직접 원인 클래스만 넘긴다.
    def causes = currentBuild.getBuildCauses().collect { it._class }.join(',')
    withEnv(["TRITRACK_BUILD_CAUSES=${causes}"]) {
        sh '''
            set +x
            "$BATCH_PYTHON" -m src.tritrack --live --production-db "$BATCH_DB" \
                --jenkins-causes "$TRITRACK_BUILD_CAUSES" \
                --report-file "$RESULT_DIR/latest-result.json"
        '''
    }
}
```

직접 원인이 TimerTriggerCause뿐일 때 scheduled, UI 실행·혼합·기타 원인은 manual로 남는다. 프로세스 실패·발송 미완료·빈 파일·유효하지 않은 JSON은 이전 파일을 유지한다. 정상 종료한 대상 0건은 새 보고서로 교체한다. 일부 대회의 실패를 처리하고 배치가 정상 종료했다면 대상별 실패도 새 보고서의 일부다. 파일 본문을 콘솔에 출력하거나 보관 아티팩트에 추가하지 않는다. 파일 옵션 없는 수동 실행과 `--show`는 기존 JSON stdout을 제공한다.

격리 재현은 `python -m pytest -q tests/test_jenkins_report.py`로 실행한다. 임시 DB의 합성 대상 5개로 타이머·UI·혼합 원인, 비공개 파일, 로그·콘솔 비노출, 정상 0건 교체 및 손상·실패 시 이전 파일 보존을 확인한다.

## 261206TT007U · 등록 대회의 자동 검증과 예약 편입

웹에서 활성 대회를 등록하면 다음 분부터 검증 후보가 된다. 승인된 주소 쌍에 연결된 기존 수집기가 공식 대회·회차·종목의 근거를 반환해야 예약 대상이 된다. 미지원 대회는 외부 조회 없이 사유를 남긴다. 목록과 상세의 예약 상태에서 마지막 검증 시각·재시도 시각을 확인할 수 있다. 웹 수동 검증과 운영 배치의 확정 자료는 각자 기존 저장 경로를 사용한다.

```mermaid
flowchart TD
    W[웹 등록 또는 수정] --> Q[(웹 SQLite · 변경 버전과 검증 상태)]
    M[매분 검증 · 프로세스 잠금] --> Q
    Q -->|활성 · 신규 또는 기한 도래| P[승인된 공식 출처 수집 규칙]
    P -->|일시 장애| R[5분 · 15분 · 60분 후 재시도]
    R --> Q
    P -->|미지원 · 충돌 · 재시도 소진| H[확인 필요]
    P -->|현재 등록 버전과 규칙 일치| A[배치 대상]
    A --> S[09시 · 14시 · 19시 KST 대상 스냅샷]
    S --> B[(기존 배치 SQLite · 확정 자료와 발송 이력)]
    B --> D[기존 승인 채널과 발송 판정]
```

- 웹 DB의 트리거는 원본·대회명·활성 변경마다 버전을 올린다. 기존 웹의 원본 분리 확인으로 새 ID를 만들면 이전 ID의 예약 자격도 철회한다. 수동 이력은 이전 ID에 보존한다.
- 검증기는 작업 파일 잠금을 얻은 후에만 공식 수집기를 호출한다. 잠금 보유 프로세스가 종료되면 다음 실행이 중단 상태를 회수한다. 네트워크 조회 중에는 웹 쓰기를 허용하고, 결과 커밋 시 등록 버전과 규칙 지문을 다시 검사한다. 중단 직전의 읽기 요청은 복구 과정에서 반복될 수 있다.
- 원본 검증은 승인된 계획에서 수집기 이름을 결정한다. 검증기는 등록 URL에 직접 접속하지 않는다. 승인 규칙이나 파서 개정은 코드 지문을 바꾸며 다음 실행이 활성 대회를 다시 검증한다. 미공개 값은 추정하지 않는다.
- 예약 수집은 한 번의 웹 읽기 트랜잭션에서 선택한 ID와 정규화한 주소 쌍을 고정한다. 기존 배치 DB의 다른 ID·원본에 결과를 덧붙이지 않는다. 승인된 새 ID만 등록하고 기존 확정값과 발송 테이블은 원래 배치가 관리한다. 실행 중의 웹 수정은 다음 스냅샷에 반영한다.

### 이행과 복구

1. 별도 승인된 이행 시간에 웹 쓰기와 두 예약 작업을 멈춘다. 현재 배포 SHA, 웹 DB와 배치 DB 경로, 실제 Jenkins 작업 설정 및 최근 비공개 보고서를 기록한다. SQLite backup API 또는 `.backup`으로 일관된 두 백업을 만들고 격리 복사본에서 먼저 반복 이관한다. 아래 경로 변수는 배포 환경의 기존 절대 경로다.
2. 동일한 배포 리비전에서 `"$BATCH_PYTHON" -m src.race_enrollment --registry-db "$REGISTRY_DB" --migrate-from "$BATCH_DB"`를 실행한다. 배치 DB는 읽기 전용으로 열며, 처음 한 번 기존 ID·정규화 원본·승인 규칙이 맞는 활성 행을 웹에 표시한다. 불일치 행은 검증을 거친다. 재실행은 최초 이관 결정을 재사용한다. 운영 데이터를 새로 import하지 않는다.
3. [검증 전용 Pipeline 예시](examples/Jenkinsfile.verify)에 기존 배포 계정·노드·릴리스 경로와 배포 SHA 확인 가드를 적용한다. 파일 잠금이 공유되는 동일 호스트에서 웹 DB에 접근하도록 설정한다. 이 작업에 Slack 자격 증명을 바인딩할 필요가 없다.
4. 운영 작업은 기존 배포 가드와 `TZ=Asia/Seoul`의 `0 9,14,19 * * *`, 자격 증명 바인딩 및 승인 채널을 유지한다. **웹/배치 전체 목록 일치 검사만 제거**하고 기존 수집 명령에 `--registry-db "$REGISTRY_DB"`를 추가한다. 위 FIX01 예시의 직접 원인 전달과 `--report-file "$RESULT_DIR/latest-result.json"` 및 기존 `--send-slack` 인자를 함께 유지한다. 운영 작업이 잘못된 DB나 미이관 목록을 만나면 종료 상태와 기존 보고서를 확인한다. 0건 정상과 DB 오류를 구별한다.
5. 되돌릴 때 먼저 두 예약을 중지하고 현재 DB와 보고서를 추가 백업한다. 새 ID의 수집·발송이 있었다면 과거 DB로 덮어쓰면 발송 판정이 유실된다. 기존 배치 DB를 보존한 채 새 작업을 중지하고, 이전 목록 가드가 통과하는지 복사본에서 검증한 뒤 이전 코드와 작업 설정을 복구한다. 구버전이 신규 행을 수집할 수 있으므로 되돌린 대상 목록과 기존 이벤트 ID·채널·발송 상태를 대조한 후 예약을 재개한다. 이후 수집·발송이 전혀 없었던 경우에만 같은 시점의 백업 쌍을 복원할 수 있다.

### 격리 재현과 확인 결과

```bash
python -m venv /tmp/tritrack-007-venv
. /tmp/tritrack-007-venv/bin/activate
pip install -r requirements.txt playwright
TRITRACK_TELEMETRY_DIR="$(mktemp -d)" python -m pytest -q
# PATH에 chromium이 설치된 환경
python -m tests.manual_web_smoke
```

전체 pytest 115개 통과. 신규 시나리오 네 개가 임시 SQLite와 합성 수집기로 기존 5개·통과 후 6개 각각 1회, 미지원 0회 요청, 정상 0건, 이관 반복, 기존 발송 이력, 동일 등록의 활성 왕복과 주소 변경 중 결과 폐기, 수집 중 대상 변경, 조회 실패 후 다음 대상 진행, 규칙 변경, 빈 큐, 중첩 잠금과 중단 회복을 검사한다. 가상 시계의 0·5·20·80분에만 조회하며 네 번째 실패 뒤 확인 필요가 된다. 별도 Chromium에서 로컬 웹 목록과 상세의 예약·수동 상태, 조작 흐름을 1280px·375px에서 확인한다. 여섯 번째 승인 계획은 테스트 중에만 주입한다.

## 261206TT008U · 활성 등록 대회의 예약 수집

공개 HTTP(S) 요강·공지 주소를 저장한 활성 대회는 즉시 **예약 배치 대상**이다. 저장할 때는 URL과 DNS 목적지만 확인한다. 페이지 요청과 Slack 발송은 예약 수집 경로에서 수행한다. 목록과 상세에서 예약 대상, 최근 수집 결과·시각·사유, 마지막 확정 회차와 값을 각각 확인할 수 있다. 오류나 자료 누락이 있어도 활성 대회는 다음 예약에서 다시 시도한다.

```mermaid
flowchart TD
    A[웹 등록과 수정] --> B[공개 주소 검사와 등록 버전 저장]
    B --> C[정기 실행 시작 시 활성 목록 스냅샷]
    C --> D{기존 맞춤 수집기}
    D -->|있음| E[요강·공지와 승인된 보완 출처]
    D -->|없음| F[등록 요강·공지만 공통 해석]
    E --> G[등록 버전 재확인]
    F --> G
    G -->|일치| H[수집 결과와 확정값 기록 및 기존 알림 판단]
    G -->|변경 또는 삭제| I[이번 관측 폐기]
    H --> J[전송 직전 버전 확인과 기존 발송 기록 사용]
```

공통 수집기는 대회명과 회차, 명시된 일시·종목·참가비·접수 시작과 마감의 근거를 원문별로 기록한다. 서로 다른 회차의 필드를 합치지 않는다. 지원하지 않는 표기나 충돌은 확인 필요로 남긴다. 공개 페이지의 링크를 자동 탐색하지 않는다. 요청마다 모든 DNS 응답을 검사하고 검증한 IP로 연결하며 HTTPS는 원래 호스트명으로 인증한다. 같은 호스트의 리다이렉트도 다시 검사한다. 대회당 최대 20회 요청·45초, 한 번의 조회당 리다이렉트 포함 최대 5회·8초, 각 본문 2,000,000바이트를 적용한다.

수집 중에는 웹 수정이 가능하다. 결과 기록과 전송 시점에는 등록 DB의 쓰기 잠금 안에서 버전을 확인한다. 주소 변경은 확인 절차를 거쳐 같은 ID에 적용하며, 삭제한 등록은 숨기고 확정 회차·수동 이력·발송 기록을 보존한다. 007U에서 이미 교체된 옛 ID는 계속 제외한다.

### 007U 이행과 되돌리기

별도 운영 승인 후 실행 중인 배치와 발송이 끝났는지 확인하고 웹·배치 DB를 일관된 시점에 백업한다. 기존 웹 DB와 배치 DB 및 정기 명령의 `--registry-db` 경로를 유지한다. 웹 앱을 먼저 시작해 추가 테이블을 생성한다. 기존 승인 목록 재작성이나 대상 재가져오기는 필요하지 않다. 09:00·14:00·19:00 KST 예약과 Slack 설정은 그대로 사용한다. 별도 1분 검증 작업은 승인 후 중지한다. 008U의 이전 검증 명령은 수집 없이 종료한다.

되돌릴 때는 정기 실행과 웹 쓰기를 멈추고 008U DB 사본을 보관한 뒤 PR #14의 코드로 전환한다. 007U 웹 등록·배치 DB 백업을 격리 사본에 먼저 복원한다. 전환 이후 저장된 확정값·이력과 실제 발송·불확실 발송 기록을 대조해 보존하고, 새 대상과 변경된 주소의 기존 승인 여부를 다시 검토한다. 이미 보낸 이벤트가 대기 상태로 돌아가는 백업을 그대로 운영에 적용하면 중복 발송될 수 있다. 대조를 마친 뒤 기존 1분 검증과 정기 예약을 재개한다.

### 격리 재현

저장소 루트에서 requirements.txt의 의존성과 Playwright, Chromium이 있는 환경을 사용한다. 테스트는 임시 SQLite, 합성 페이지, 모의 DNS·HTTP와 가짜 Slack 전송을 사용한다.

```sh
pytest -q
python -m tests.manual_web_smoke
```

첫 명령은 기존 맞춤 수집기·보고서·발송 회귀와 첫 예약, 재시도, 중복 및 경합을 검사한다. 두 번째 명령은 루프백 웹 서버를 열어 Chromium 목록과 상세에서 미수집 상태부터 합성 대회의 첫 성공과 마지막 확정 참가비까지 확인한다.

## 261206TT009U 대회 관리 화면

541px 이상에서는 라벤더 배경이 창 전체를 채우고 원본 배너는 중앙에 표시된다. 높이는 창 너비의 13.3%이며 최대 190px이다. 배너 아래 Dashboard 텍스트는 등록 대회 카드의 제목과 왼쪽 시작점을 공유한다. 휴대폰은 그림을 생략한다. 정보 갱신은 종목 칩 오른쪽에, 좁은 화면에서는 칩 아래에 전체 너비로 표시한다. 헤더와 푸터 사이에 대회 목록과 등록·수정 폼을 배치한다. FIX02부터 PC·태블릿은 최초 시안의 워드마크·카툰·물결이 이어진 한 장의 로컬 PNG, 휴대폰은 최초 시안의 중앙 로고 PNG를 비율 그대로 사용한다. 트레일 푸터만 기존 SVG다. 비공개 외부 경유 접속을 사용하는 배포에서는 두 고정 PNG GET 경로의 허용 여부도 별도 점검한다. 800px 이하에서는 목록의 각 행을 세로 카드로 표시한다. 예약 대상과 최근 운영 수집 결과는 각각 별도 배지로 읽을 수 있다.

```mermaid
flowchart TD
    H[전체 너비 배경 · 중앙 원본 PNG] --> N[주 메뉴 · 카드 제목과 왼쪽 정렬]
    N --> F[대회 관리 · 종목 필터와 정보 갱신]
    F --> T[PC 표]
    F --> C[모바일 카드]
    T --> D[대회명 · 상세 및 수정]
    C --> D
    T --> P[선택 건 미리보기]
    C --> P
    P --> S[취소 또는 변경 저장]
    D --> B[트레일 푸터]
    S --> B
```

종목은 웹 등록 DB의 선택 필드다. 기존 행은 미분류로 유지되며 전체 목록에서 볼 수 있다. 필터를 바꾸면 숨겨진 행의 체크가 해제된다. 조회와 저장 사이에는 필터가 잠긴다.

저장소 루트에서 아래 명령으로 전체 테스트와 1280·768·375px Chromium 검증을 재현한다. 브라우저 검증에는 PATH의 Chromium이 필요하다. 임시 SQLite와 fixture 수집기를 사용하며, 브라우저는 루프백 주소에 접속한다.

```sh
python -m pip install -r requirements.txt playwright
python -m pytest -q
python -m tests.manual_web_smoke
```

## 261207TT001U 공식 요강 수집과 항목별 검토

예약 수집은 등록된 공개 주소의 HTTP 실패, 표의 필수 값 누락, 날짜 순서 오류와 공식 값 불일치를 구분한다. 요강 표에서 회차·종목·참가비·일시를 연결하고 신청 기간과 결제 기간을 구분한다. 연도나 시각이 생략된 신청 기간은 원문과 출처를 표시하고 확정 일시는 보류한다.

```mermaid
flowchart TD
    U[등록된 공식 요강·공지] --> P[공개 목적지와 TLS를 검증하는 GET]
    P -->|실패| F[HTTP 상태와 확인 필요 표시]
    P -->|성공| E[회차·종목·표의 행과 열 검증]
    E --> B[배치 SQLite에 값과 근거 기록]
    B --> W[웹 목록의 요약과 상세의 공식 링크]
    W --> D[사용자의 필드별 판단과 사유를 등록 SQLite에 저장]
    D --> N[다음 예약 실행에서 최신 근거 조합 비교]
    N -->|유효한 오기입 결정과 동일한 근거| M[해당 필드 수동 확인]
    N -->|근거 변경·누락 또는 미결정| R[검토 유지]
```

경주 합성 사례는 격리 SQLite 두 개와 가짜 채널을 사용한다. Chromium에서 5K 접수 시작의 두 날짜·링크를 비교하고 요강 값을 선택해 사유를 저장한 후 다음 예약 배치를 실행한다. 운영 자격 증명은 필요하지 않다.

```sh
python -m pip install -r requirements.txt playwright
# Chromium이 PATH에 있으면 해당 실행 파일을 사용한다.
python -m pytest -q tests/test_field_review.py
python -m pytest -q
python -m tests.manual_web_smoke
```

### 261207TT001U_FIX01 공지의 회차와 HTTP 400 확인

공지 표는 제목·본문 열 안에서 대회명과 연도 또는 회차가 함께 적힌 경우에만 회차 근거로 사용한다. 게시일·조회수·작성자를 이어 붙여 회차를 만들지 않는다. 제목 링크 안에 실제 새 회차가 있으면 기존과 같이 보류한다.

```mermaid
flowchart LR
    A[등록된 요강·공지] --> B[검증된 공개 목적지에 GET]
    B -->|HTTP 400| F[HTTP 실패 기록]
    B -->|200| C[제목·본문과 표의 제목 열에서 회차 확인]
    C -->|새 회차 또는 공식 값 충돌| R[확인 필요]
    C -->|같은 회차| V[종목별 근거 보존]
    V -->|접수 연도·시각 부족| U[접수 확정 보류]
```

공통 공개 GET은 제품 식별 헤더 `User-Agent: TriTrack/1.0`을 보낸다. 맥북 격리 검증에서 기존 요청은 요강·공지 모두 400이었고, `Connection: close`만 추가한 요강 요청도 400이었다. 제품 식별 헤더만 추가했을 때 두 주소 모두 200이었다. 같은 검증에서 실제 HTML은 2027 회차·3개 종목·대회일·참가비로 판정됐고, 접수 일정은 확인 필요로 남았다.

`python -m pytest -q tests/test_fix01_notice_http.py`는 모의 소켓에서 직렬화한 GET의 제품 식별값과 요청 대상을 확인하고, 400·403·429·503이 그대로 호출자에게 전달되는지 검증한다.

맥북 격리 체크아웃에서는 아래 코드로 공식 주소별로 공통 GET을 한 번씩 실행한다. 두 응답이 모두 성공하면 받은 HTML을 메모리에서 파싱한다.

```sh
python - <<'PY'
from src.public_http import request
from src.tritrack_public import generic_snapshot

root = "https://daegumarathon.daegu.go.kr/kor/index.do?menu_id="
pair = (root + "00001809", root + "00001824")
pages = {}
for url in pair:
    try:
        pages[url], _ = request(url, 1)
        print("TriTrack", url, 200)
    except (OSError, ValueError) as error:
        print("TriTrack", url, getattr(error, "code", type(error).__name__))
if len(pages) == 2:
    edition, rows, reason, _ = generic_snapshot("대구마라톤", pair, pages.__getitem__)
    print(edition, reason)
    for course, row in rows.items():
        print(course, {k: row.get(k) for k in ("race", "fee", "registration_periods", "start", "close")})
PY
```

### 261207TT001U_FIX02 날짜형 신청기간

공식 표에 접수 시각이 없으면 상세 화면은 차수·대상별 시작일과 마감일, **시각 미공개**를 표시한다. 날짜는 시각형 `start`·`close`와 별도로 `registration_dates`에 저장한다. 원문 기간, 두 날짜의 정밀도, 공식 URL 및 별도 연도 근거가 예약 결과·SQLite·API에 함께 남는다. 기존 원문만 있는 행과 시각형 일정도 읽을 수 있다.

등록된 요강에 연도가 없으면 월·일을 표시하고 **연도 미확인**으로 남긴다. 같은 회차의 등록된 공식 공지에 차수·종목·완전한 시작일이 함께 있으면 대조하고 요일·대회일·날짜 순서를 검증한다. 등록 범위 밖의 자료는 자동 조회하지 않는다. 대구시 체육진흥과가 2026년 9월 21일 발표한 자료는 2027 대회의 종목별 접수 개시일을 10월 12일로 명시한다. 개별 종목의 마감일은 요강의 해당 신청 행에서 확인한다. [대구시 보도자료](https://www.gaok.or.kr/front/viewAritcle.do?bbsId=BBS_0130&nttId=45673)

```mermaid
flowchart LR
    G[등록된 동일 회차 요강] --> P[병합 셀의 차수와 종목별 신청 행]
    P --> D[날짜형 시작·마감과 원문]
    N[등록 공지의 명시적 시작일] --> Y[연도·요일·순서 대조]
    D --> Y
    Y --> O[SQLite에 날짜 또는 월·일과 출처 저장]
    O --> W[API와 웹 상세에 차수별 날짜·시각 미공개 표시]
    O -->|기존 확정 기간과 다름| R[새 관측과 이전 확정값 별도 표시]
```

격리 재현은 `python -m pytest -q tests/test_registration_dates.py`로 실행한다. 테스트는 합성 HTML, 임시 SQLite 두 개, 루프백 웹 서버와 Chromium, 가짜 발송 함수를 사용한다. 전체 회귀는 `python -m pytest -q`, 기존 화면 검증은 `python -m tests.manual_web_smoke`로 실행한다.

The shared hero, heading icons, registration shoe illustration and two memo pin images use the approved mockup crops under `src/race_ui/approved_002c`. See the manifest and validate files with `sha256sum -c SHA256SUMS` inside that directory. The HTTP handler exposes only fixed approved filenames. When testing through the private web proxy, its route policy must separately allow the explicit static assets and the authenticated records routes; do not publicly expose this local-only service.

- **261207TT002C_FIX01, certificate and registration design:** Detail B's ribbon, emblem and medal and Registration C's heading icon are original mockup crops listed in the approved asset manifest. Detail and save preview share the certificate renderer; race metadata and times are real text, never part of the artwork. Check the wordmark ratio, both certificate views, and registration icon at 1280, 768 and 375 CSS pixels using `python -m tests.records_browser_smoke <capture-dir>`.

### 261209TT001U 격리 실수집 검증

웹 등록 성공 후 새 활성 ID 하나를 비동기로 수집한다. 동일 등록의 편집은 다음 예약 수집에서 확인한다. 등록 실패는 공식 대회일 또는 접수기간의 근거가 없을 때 기록한다. 정보 수정 후에는 실패 상태가 해제된다.

테스트 환경에는 별도의 웹 등록 DB, 배치 DB, 테스트 채널과 테스트 봇 토큰을 설정한다. 두 DB 환경변수는 절대 경로다. 아래 초기화는 새 테스트 배치 DB에 한 번만 실행한다. 테스트용 웹 DB는 먼저 웹 관리 화면에서 생성한다.

```sh
python -m src.tritrack --live --test-collection --production-db "$TRITRACK_TEST_BATCH_DB" --import-targets "$TRITRACK_TEST_REGISTRY_DB"
python -m src.race_web --db "$TRITRACK_TEST_REGISTRY_DB" --batch-db "$TRITRACK_TEST_BATCH_DB"
```

테스트 웹 등록과 다음 명령은 같은 수집·저장·발송 코드를 사용한다. 발송에는 `TRITRACK_APPROVED_TEST_CHANNEL`과 `TRITRACK_TEST_SLACK_BOT_TOKEN`을 사용한다. 명령 실행 시 외부 조회 및 테스트 채널 발송이 발생한다.

```sh
python -m src.tritrack --live --test-collection --production-db "$TRITRACK_TEST_BATCH_DB" --registry-db "$TRITRACK_TEST_REGISTRY_DB" --send-slack "$TRITRACK_APPROVED_TEST_CHANNEL"
```

외부 발송 없이 웹 등록부터 전송까지 확인하려면 `python -m pytest -q tests/test_261209.py`를 실행한다. 이 테스트는 공식 응답과 Slack 전송을 대체하고 별도 임시 DB와 로컬 웹 서버를 사용한다.
