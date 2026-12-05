#!/usr/bin/env bash
set -euo pipefail
umask 077
state="$HOME/.tritrack-deploy"
mkdir -p "$state"
mkdir "$state/lock" || { echo "Deployment lock held: $state/lock" >&2; exit 1; }
trap 'rmdir "$state/lock"' EXIT
mode=$(cat "$state/mode" 2>/dev/null || true)
case "${1:-}" in
  jenkins) [[ "$mode" == jenkins ]] || { echo 'Jenkins deployment disabled'; exit 1; } ;;
  fallback)
    [[ "$mode" == fallback ]] || { echo 'Fallback disabled'; exit 0; }
    status=$(docker inspect --format '{{.State.Status}}' tritrack-jenkins)
    [[ "$status" == exited ]] || { echo 'Stop the Jenkins controller first' >&2; exit 1; }
    git fetch origin refs/heads/main:refs/remotes/origin/main
    ;;
  *) exit 2 ;;
esac
[[ "$(uname -s)/$(uname -m)" == Darwin/arm64 ]]
sha=$(git rev-parse refs/remotes/origin/main)
if [[ "$1" == jenkins ]]; then [[ "$(git rev-parse HEAD)" == "$sha" ]]; fi
release="$state/releases/$sha"
if [[ -f "$state/done-$sha" ]]; then echo "Already deployed $sha"; exit 0; fi
if [[ -e "$state/pending" ]]; then echo "Inspect interrupted deployment: $(cat "$state/pending")" >&2; exit 1; fi
umask 022
mkdir -p "$release" "$state/logs"
git archive "$sha" -- . ':(exclude)logs' | tar -x -C "$release"
cd "$release"
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pytest -q
# Compose resolves bind mounts on the host. Keep releases and logs outside Jenkins workspaces.
if [[ ! -L logs ]]; then ln -s "$state/logs" logs; fi
# 261205TT002C_FIX01: 중단되더라도 단계와 서비스를 남기고 샘플을 다시 실행하지 않는다.
stage() {
  echo "$sha $*" > "$state/pending.next"
  mv "$state/pending.next" "$state/pending"
  echo "Deployment: $sha $*"
}
# 261205TT002C_FIX01: 최초 이관 전에는 배포 저널이나 컨테이너를 만들지 않는다.
if [[ ! -s "$state/migration.done" || -e "$state/migration.pending" ]]; then
  echo 'Deployment blocked: migration storage incomplete' >&2
  exit 1
fi
trap 'echo "Deployment failed: $(cat "$state/pending")" >&2' ERR
# 261205TT002C_FIX01: 기존 컨테이너를 교체하기 전에 호스트 기록과 볼륨 표식을 대조한다.
compose=(docker compose -p monitoring -f infra/monitoring/docker-compose.yml)
stage migration storage
"${compose[@]}" run --rm --no-deps -T storage-check python /storage.py check "$(cat "$state/migration.done")"
stage compose monitoring
"${compose[@]}" up -d --wait --wait-timeout 120
# 261205TT002C_FIX01: 내부 네트워크에서 각 서비스의 준비를 확인한 뒤 샘플을 한 번 실행한다.
probe=(docker run --rm -i --network monitoring_default -v "$release/infra/monitoring/probe.py:/probe.py:ro"
       python:3.12-alpine python /probe.py)
for service in grafana loki prometheus pushgateway; do
  stage ready "$service"
  "${probe[@]}" ready "$service" </dev/null
done
stage sample batch
.venv/bin/python -m src.main | tee "$state/sample-$sha.jsonl"
# 261205TT002C_FIX01: 이 샘플의 Loki 로그와 Prometheus 값이 확인된 경우에만 완료로 기록한다.
for service in loki prometheus; do
  stage verify "$service"
  "${probe[@]}" verify "$service" < "$state/sample-$sha.jsonl"
done
mv "$state/pending" "$state/done-$sha"
echo "Deployed $sha"
