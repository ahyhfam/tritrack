#!/usr/bin/env bash
set -euo pipefail
umask 077
repo=$(cd "$(dirname "$0")/.." && pwd -P)
services=(grafana loki prometheus)
# 261205TT002C_FIX01: 기본 호출은 변경 없이 원본과 대상만 표시한다.
if [[ $# == 0 ]]; then
  echo 'Plan only: stopped Grafana /var/lib/grafana, Loki /loki and Prometheus /prometheus backups'
  for name in "${services[@]}"; do echo "$name.tar -> tritrack-$name-data"; done
  exit 0
fi
[[ $# == 3 && "$1" == --apply && "$3" =~ ^[a-f0-9]{64}$ ]] || { echo 'Expected --apply BACKUP_DIR MANIFEST_SHA256' >&2; exit 2; }
backup=$(cd "$2" && pwd -P)
state="$HOME/.tritrack-deploy"
# 261205TT002C_FIX01: 배포와 같은 잠금 및 영구 저널로 중복·부분 이관을 차단한다.
mkdir -p "$state"
mkdir "$state/lock"
trap 'rmdir "$state/lock"' EXIT
for file in pending migration.pending migration.done; do
  [[ ! -e "$state/$file" ]] || { echo "Inspect $file before migration" >&2; exit 1; }
done
running=$(docker ps -q --filter label=com.docker.compose.project=monitoring)
[[ -z "$running" ]] || { echo 'Stop the monitoring project before migration' >&2; exit 1; }
echo "$3" > "$state/migration.pending"
mounts=()
# 261205TT002C_FIX01: 볼륨 사용자를 확인하고 검증된 백업만 오프라인 복원한다.
for name in "${services[@]}"; do
  vol="tritrack-$name-data"
  users=$(docker ps -q --filter "volume=$vol")
  [[ -z "$users" ]] || { echo "$vol is in use" >&2; exit 1; }
  docker volume create "$vol" >/dev/null
  mounts+=(-v "$vol:/data/$name")
done
docker run --rm --network none -v "$backup:/backup:ro" \
  -v "$repo/infra/monitoring/storage.py:/storage.py:ro" "${mounts[@]}" \
  python:3.12-alpine python /storage.py restore "$3"
mv "$state/migration.pending" "$state/migration.done"
