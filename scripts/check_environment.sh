#!/usr/bin/env bash
# FreshOpt - environment check for the SCO Community Edition contest stack.
# Read-only: it never starts, stops, or reconfigures anything.
#
#   scripts/check_environment.sh
#
# Env overrides:
#   SCO_CONTAINER   (default: auto-detect the container running the SCO CE image)
#   SCO_WEB         (default: http://localhost:52773)
#   SCO_NAMESPACE   (default: SC)
#   IRIS_USER / IRIS_PASSWORD   credentials for the REST probe (default SuperUser / SYS,
#                               the starter repo's documented local-dev defaults)
#   WORKBENCH_URL   (default: http://localhost:3000)
# Exit code = number of FAIL checks.

set -u
EXPECTED_IMAGE="containers.intersystems.com/intersystems/supplychainorchestrator-community:2026.1-1.7.3"
SCO_WEB=${SCO_WEB:-http://localhost:52773}
NS=${SCO_NAMESPACE:-SC}
IRIS_USER=${IRIS_USER:-SuperUser}
IRIS_PASSWORD=${IRIS_PASSWORD:-SYS}
WORKBENCH_URL=${WORKBENCH_URL:-http://localhost:3000}
FAILS=0; WARNS=0
pass() { printf '  [PASS] %s\n' "$1"; }
warn() { printf '  [WARN] %s\n' "$1"; WARNS=$((WARNS+1)); }
fail() { printf '  [FAIL] %s\n' "$1"; FAILS=$((FAILS+1)); }

# Docker Desktop on macOS installs the CLI in ~/.docker/bin, which may not be on PATH.
if ! command -v docker >/dev/null 2>&1; then
  for d in "$HOME/.docker/bin" /Applications/Docker.app/Contents/Resources/bin /usr/local/bin; do
    [ -x "$d/docker" ] && export PATH="$d:$PATH" && break
  done
fi

echo "== Tooling"
command -v git >/dev/null && pass "git $(git --version | awk '{print $3}')" || fail "git not found"
if command -v docker >/dev/null; then
  pass "docker CLI at $(command -v docker)"
  if docker info >/dev/null 2>&1; then
    pass "docker daemon reachable (server $(docker version --format '{{.Server.Version}}' 2>/dev/null))"
  else
    fail "docker daemon not reachable - start Docker Desktop"
  fi
else
  fail "docker CLI not found (install Docker Desktop)"
fi
command -v python3 >/dev/null && pass "python3 $(python3 -c 'import platform;print(platform.python_version())')" || fail "python3 not found"

echo "== SCO Community Edition container"
C=${SCO_CONTAINER:-$(docker ps --filter "ancestor=$EXPECTED_IMAGE" --format '{{.Names}}' 2>/dev/null | head -1)}
if [ -z "$C" ]; then
  other=$(docker ps --format '{{.Names}} {{.Image}}' 2>/dev/null | grep -i supplychainorchestrator | head -1)
  if [ -n "$other" ]; then fail "SCO container running with a different image: $other (need $EXPECTED_IMAGE)"
  else fail "no running container from $EXPECTED_IMAGE (run the starter repo's ./setup.sh)"; fi
else
  pass "container '$C' runs $EXPECTED_IMAGE"
  st=$(docker exec "$C" iris list IRIS 2>/dev/null | grep -i 'status:' | head -1 | sed 's/^ *//')
  [ -n "$st" ] && pass "IRIS instance: $st" || warn "could not read 'iris list' inside $C"
  # OS-authenticated session inside the container: no password needed, read-only queries.
  out=$(printf '%s\n' \
    'write "VER=",$zv,!' \
    "write \"PROD=\",##class(Ens.Director).GetActiveProductionName(),!" \
    'set r=##class(%SQL.Statement).%ExecDirect(,"SELECT COUNT(*) FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA='"'"'SC_Data'"'"'") do r.%Next() write "TABLES=",r.%GetData(1),!' \
    'set n=0 for t="Product","ProductInventory","PurchaseOrder","SupplyShipment","SalesOrder","Issue" { set r=##class(%SQL.Statement).%ExecDirect(,"SELECT COUNT(*) FROM SC_Data."_t) do r.%Next() write "ROWS_",t,"=",r.%GetData(1),! }' \
    'halt' | docker exec -i "$C" iris session IRIS -U "$NS" 2>&1)
  if echo "$out" | grep -q '^TABLES='; then
    pass "namespace $NS reachable: $(echo "$out" | grep '^VER=' | cut -c5-80)"
    pass "SC_Data tables: $(echo "$out" | grep '^TABLES=' | cut -d= -f2)"
    prod=$(echo "$out" | grep '^PROD=' | cut -d= -f2)
    [ -n "$prod" ] && pass "active production: $prod" || warn "no active interoperability production in $NS"
    rows=$(echo "$out" | grep '^ROWS_' | sed 's/^ROWS_//' | tr '\n' ' ')
    if echo "$out" | grep -q '^ROWS_ProductInventory=0'; then
      warn "CrunchCo data not loaded yet: $rows"
    else
      pass "SC_Data row counts: $rows"
    fi
  else
    fail "could not open namespace $NS via iris session: $(echo "$out" | tail -2 | tr '\n' ' ')"
  fi
fi

echo "== HTTP endpoints"
code=$(curl -s -o /dev/null -w '%{http_code}' "$SCO_WEB/csp/sys/UtilHome.csp")
[ "$code" = 200 ] && pass "Management Portal $SCO_WEB/csp/sys/ -> 200" || fail "Management Portal -> HTTP $code"
code=$(curl -s -o /dev/null -w '%{http_code}' -u "$IRIS_USER:$IRIS_PASSWORD" "$SCO_WEB/api/$NS/scdata/v1/backend-version")
case "$code" in
  200) pass "SCO REST /api/$NS/scdata/v1/backend-version -> 200 ($(curl -s -u "$IRIS_USER:$IRIS_PASSWORD" "$SCO_WEB/api/$NS/scdata/v1/backend-version"))";;
  401) fail "SCO REST -> 401 for user '$IRIS_USER'. Fresh CE images force a password change on first login (Security.Users ChangePassword=1); log in once at the Management Portal or set IRIS_USER/IRIS_PASSWORD";;
  *)   fail "SCO REST /api/$NS/scdata/v1/backend-version -> HTTP $code";;
esac
code=$(curl -s -o /dev/null -w '%{http_code}' "$WORKBENCH_URL/")
[ "$code" = 200 ] && pass "SCO Workbench $WORKBENCH_URL -> 200" || warn "SCO Workbench $WORKBENCH_URL -> HTTP $code (optional)"

echo "== Python analysis stack"
PY=${PYTHON:-python3}
[ -x "$(dirname "$0")/../.venv/bin/python" ] && PY="$(dirname "$0")/../.venv/bin/python"
for m in pandas numpy highspy matplotlib pytest; do
  v=$("$PY" -c "import importlib.metadata as m;print(m.version('$m'))" 2>/dev/null) && pass "$m $v" || warn "python package $m missing (pip install -r requirements-host.txt)"
done

echo "== Summary: $FAILS fail, $WARNS warn"
exit "$FAILS"
