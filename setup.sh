#!/usr/bin/env bash
# FreshOpt one-step setup. Idempotent: safe to re-run.
#
#   ./setup.sh             start SCO CE if needed, then deploy + load + build + verify
#   ./setup.sh --no-start  use an SCO instance that is already running (SCO_WEB, default localhost:52773)
#
# Steps:
#  1. Start SCO Community Edition 2026.1-1.7.3 (official sco-community-setup-example compose) unless running
#  2. Clear the forced password change on SuperUser (fresh CE images set it; REST returns 401 otherwise)
#  3. Fetch the CrunchCo dataset from the official starter repo at a pinned commit (not committed here)
#  4. Python venv + dependencies
#  5. Deploy FreshOpt ObjectScript classes, create the /api/freshopt/v1 web app
#  6. Load the CSVs into SC_Data through the SCO Data API (upsert), reconcile counts/sums
#  7. Weather feed: start the Open-Meteo-compatible mock (docker-compose.yml), attach it to SCO's
#     network as "freshopt-weather", TLS config for the live option, add the Business Service to
#     SCO's production, first poll
#  8. Build SCO + FreshOpt cubes, sync KPI definitions
#  9. Optimizer in IRIS (FreshOpt.Setup.InstallPython): the freshopt package + highspy (--no-deps, IRIS's
#     own numpy) into <mgr>/python (persistent with durable %SYS); first plan stored for the dashboard
#
#  WEATHER=live ./setup.sh   uses https://api.open-meteo.com instead of the mock
#
# Requires: docker (with compose v2), git, python3 >= 3.9. No sudo.
set -euo pipefail
cd "$(dirname "$0")"
ROOT=$(pwd)

SCO_IMAGE="containers.intersystems.com/intersystems/supplychainorchestrator-community:2026.1-1.7.3"
CE_REPO=https://github.com/intersystems-community/sco-community-setup-example.git
CE_COMMIT=6e0119435e209739f59cb325ce68c5f5433b1f76
STARTER_REPO=https://github.com/isc-chlangle/sc-developer-contest-setup.git
STARTER_COMMIT=90f15b90705043aab2cd79092db925acc3604a62
export SCO_WEB=${SCO_WEB:-http://localhost:52773}
export IRIS_USER=${IRIS_USER:-SuperUser}
export IRIS_PASSWORD=${IRIS_PASSWORD:-SYS}
DATASET="$ROOT/vendor/sc-developer-contest-setup/dataset"
START=1
[ "${1:-}" = "--no-start" ] && START=0

# Docker Desktop on macOS may not put the CLI on PATH
if ! command -v docker >/dev/null 2>&1 && [ -x "$HOME/.docker/bin/docker" ]; then export PATH="$HOME/.docker/bin:$PATH"; fi
for c in docker git python3 curl; do command -v $c >/dev/null || { echo "$c is required"; exit 1; }; done

say() { printf '\n== %s\n' "$*"; }

sco_container() { docker ps --filter "ancestor=$SCO_IMAGE" --format '{{.Names}}' | head -1; }

say "1. SCO Community Edition"
C=$(sco_container)
if [ -z "$C" ] && [ $START = 1 ]; then
  [ -d vendor/sco-ce-setup/.git ] || git clone -q "$CE_REPO" vendor/sco-ce-setup
  git -C vendor/sco-ce-setup -c advice.detachedHead=false checkout -q "$CE_COMMIT"
  docker compose -f vendor/sco-ce-setup/docker-compose.yml up -d
  C=$(sco_container)
fi
[ -n "$C" ] || { echo "No running container from $SCO_IMAGE"; exit 1; }
echo "container: $C"
printf 'waiting for IRIS'
for _ in $(seq 1 90); do
  docker exec "$C" iris list IRIS 2>/dev/null | grep -q 'status:.*running' && break
  printf .; sleep 2
done; echo

say "2. SuperUser: clear forced password change (local dev instance only)"
printf '%s\n' 'set p("ChangePassword")=0 set sc=##class(Security.Users).Modify("SuperUser",.p) write "RESULT=",$select(sc=1:"ok",1:$system.Status.GetErrorText(sc)),!' 'halt' \
  | docker exec -i "$C" iris session IRIS -U %SYS | grep RESULT=
printf 'waiting for SCO REST'
for _ in $(seq 1 60); do
  code=$(curl -s -o /dev/null -w '%{http_code}' -u "$IRIS_USER:$IRIS_PASSWORD" "$SCO_WEB/api/SC/scdata/v1/backend-version" || true)
  [ "$code" = 200 ] && break
  printf .; sleep 2
done; echo " HTTP $code"
[ "$code" = 200 ] || { echo "SCO REST not available"; exit 1; }

say "3. CrunchCo dataset (starter repo @ ${STARTER_COMMIT:0:7})"
if [ ! -d vendor/sc-developer-contest-setup/.git ]; then
  git clone "$STARTER_REPO" vendor/sc-developer-contest-setup
fi
git -C vendor/sc-developer-contest-setup -c advice.detachedHead=false checkout -q "$STARTER_COMMIT"
ls "$DATASET"/*.csv | wc -l | xargs echo "csv files:"

say "4. Python environment"
[ -x .venv/bin/python ] || python3 -m venv .venv
.venv/bin/pip install -q -r requirements-host.txt
PY=".venv/bin/python"
export PYTHONPATH="$ROOT/src/python"

say "5. Deploy ObjectScript classes and web app"
$PY -m freshopt.deploy | tail -1
$PY -c "from freshopt.sco_client import SCOClient; print(SCOClient().query(\"SELECT FreshOpt.Setup_CreateWebApp('SC') AS r\")[0]['r'])"

say "6. Load CrunchCo data into SC_Data"
$PY -m freshopt.loader --dataset "$DATASET" --report outputs/load/load_report.json
$PY -m freshopt.reconcile --dataset "$DATASET"

say "7. Weather feed (${WEATHER:-mock})"
sql() { $PY -c "import sys; from freshopt.sco_client import SCOClient; print(SCOClient(timeout=900).query('SELECT '+sys.argv[1]+' AS r')[0]['r'])" "$1"; }
sql "FreshOpt.Setup_InitConfig()"
sql "FreshOpt.Setup_CreateSSLConfig('FreshOptTLS')"
if [ "${WEATHER:-mock}" = "live" ]; then
  sql "FreshOpt.Setup_SetConfig('weather','baseUrl','https://api.open-meteo.com')"
else
  docker compose -f docker-compose.yml up -d weather-mock
  MOCK=$(docker compose -f docker-compose.yml ps -q weather-mock)
  NET=$(docker inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}' "$C" | awk '{print $1}')
  # (re)attach with the alias even if compose already put the mock on this network
  docker network disconnect "$NET" "$MOCK" >/dev/null 2>&1 || true
  docker network connect --alias freshopt-weather "$NET" "$MOCK"
  sql "FreshOpt.Setup_SetConfig('weather','baseUrl','http://freshopt-weather:8080')"
fi
sql "FreshOpt.Setup_AddWeatherService(900,'SC.Core.BP.SCDefaultProduction')"
for i in 1 2 3 4 5; do
  out=$(sql "FreshOpt_Weather.Feed_PollNow('LOC-WARE-001','')")
  case "$out" in *"'error'"*) [ $i = 5 ] && echo "$out" | cut -c1-200; sleep 3 ;; *) echo "$out" | cut -c1-200; break ;; esac
done

say "8. Build cubes and sync KPIs"
$PY -c "from freshopt.sco_client import SCOClient; print(SCOClient(timeout=900).query(\"SELECT FreshOpt.Setup_BuildCubes('') AS r\")[0]['r'])"
$PY -m freshopt.kpi sync

say "9. Optimizer (Embedded Python + HiGHS) and first plan"
docker exec "$C" mkdir -p /tmp/freshopt-src
COPYFILE_DISABLE=1 tar -C src/python -cf - --exclude __pycache__ freshopt \
  | docker exec -i "$C" tar -C /tmp/freshopt-src -xf - 2>/dev/null
sql "FreshOpt.Setup_InstallPython('/tmp/freshopt-src','')"
sql "FreshOpt_Opt.Runner_RunSQL(12, 100)"

say "Done"
cat <<EOF
Management Portal : $SCO_WEB/csp/sys/%25CSP.Portal.Home.zen?\$NAMESPACE=SC   (user $IRIS_USER)
Supplier OTD KPI  : $SCO_WEB/api/SC/scbi/v1/kpi/values/SupplierOnTimeDelivery?expandDimension=supplier
Next-expiring lot : $SCO_WEB/api/freshopt/v1/lots/next-expiring?item=PART003
Humidity status   : $SCO_WEB/api/freshopt/v1/humidity/status
Dashboard (Task 4): $SCO_WEB/freshopt/   (sign in with an SCO user)
Optimizer plan    : $SCO_WEB/api/freshopt/v1/plans/latest   (re-run: POST .../plans/run, or python -m freshopt.opt plan --publish)
Tests             : .venv/bin/python -m pytest -q tests
EOF
