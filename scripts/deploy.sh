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
echo "$sha compose" > "$state/pending"
docker compose -p monitoring -f infra/monitoring/docker-compose.yml up -d --wait
curl --retry 20 --retry-connrefused --retry-delay 1 -fsS http://localhost:9091/-/ready
echo "$sha sample" > "$state/pending"
.venv/bin/python -m src.main
mv "$state/pending" "$state/done-$sha"
echo "Deployed $sha"
