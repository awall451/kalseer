#!/usr/bin/env bash
# Kalseer morning-brief pipeline. Deterministic outer shell; headless Claude is
# one replaceable step. Every step is attempted even after a failure so the
# dashboard always redeploys with an honest status banner.
#
# Config (env):
#   KALSEER_DATA_DIR    mutable state: ledger, briefs, logs, public/ JSON
#                       (default: ./data — point it at your private data repo)
#   KALSEER_PORT        local dashboard port for docker compose (default: 8085)
#   KALSEER_DEPLOY      "compose" (default) runs `docker compose up -d`;
#                       "none" skips it (something else serves the dashboard)
#   KALSEER_HEALTH_URL  URL to curl after deploy
#                       (default: http://localhost:$KALSEER_PORT/data/aggregates.json)
#   KALSEER_ALERT_URL   if set, POST a short plain-text alert here when a step
#                       fails (ntfy-compatible: any URL that accepts a text
#                       body works). Also pings once on recovery.
#   KALSEER_ALERT_CMD   if set, run `$KALSEER_ALERT_CMD "<message>"` instead
#                       of / in addition to the URL POST.
#   KALSEER_HEARTBEAT_URL  if set, GET this URL after every green run — a
#                       dead-man's switch (healthchecks.io, Uptime Kuma push,
#                       Cronitor…) that pages when pings STOP, which is the
#                       only way to hear about a run that never started.
#   KALSEER_NO_SELF_UPDATE  if set, skip the fast-forward to origin at start
#                       (pin the checkout while debugging a bad merge).
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export KALSEER_DATA_DIR="$(realpath -m "${KALSEER_DATA_DIR:-$ROOT/data}")"
DATA_DIR="$KALSEER_DATA_DIR"
PORT="${KALSEER_PORT:-8085}"
DEPLOY="${KALSEER_DEPLOY:-compose}"
HEALTH_URL="${KALSEER_HEALTH_URL:-http://localhost:$PORT/data/aggregates.json}"
STATUS_FILE="$DATA_DIR/public/status.json"
LOG_DIR="$DATA_DIR/logs"
mkdir -p "$LOG_DIR" "$DATA_DIR/public"
LOG="$LOG_DIR/daily-$(date +%F).log"
exec >>"$LOG" 2>&1

echo "=== daily run $(date -Is) (data: $DATA_DIR) ==="

FAILED_STEP=""

# A Persistent= catch-up run (host asleep at 08:00) fires the moment the
# machine wakes, sometimes before DNS is up — gap #1 (2026-08-31..09-02)
# burned the whole catch-up run AND its failure alert on name resolution.
# Wait, bounded, before spending the run; if the network never appears,
# continue anyway so status.json still records an honest failure.
echo "--- step: network"
if bash bin/wait-net.sh; then
  echo "--- ok: network"
else
  echo "--- FAILED: network (probe unreachable after ${KALSEER_NET_WAIT:-600}s; proceeding)"
  FAILED_STEP="network"
fi

# Run today's pipeline on today's merged code — the nightly operator merges
# green PRs overnight (operator.sh) but deliberately never touches this
# checkout, so without this pull those PRs never deploy. Safe by construction:
# ff-only, skipped on a dirty tree, and a failed pull continues on old code.
if [ -z "${KALSEER_NO_SELF_UPDATE:-}" ]; then
  bash bin/self-update.sh "$ROOT" bin/daily.sh
  if [ $? -eq 3 ]; then
    echo "--- self-update: daily.sh changed; re-exec"
    KALSEER_NO_SELF_UPDATE=1 exec bash "$0" "$@"
  fi
fi

AUTH_FAILED=""
CLI_OUTDATED=""

alert() { # alert <message> — best-effort push; never fails the pipeline
  # Log the delivery outcome: gap #3 (2026-10-02..10-08) left no record of
  # whether seven FAILED alerts went anywhere. Never log the URL (a secret).
  local msg="$1" sent=""
  if [ -n "${KALSEER_ALERT_CMD:-}" ]; then
    if $KALSEER_ALERT_CMD "$msg"; then sent+=" cmd"
    else echo "--- alert: KALSEER_ALERT_CMD failed"; fi
  fi
  if [ -n "${KALSEER_ALERT_URL:-}" ]; then
    if curl -sf --max-time 15 -H "Title: kalseer" -d "$msg" \
         "$KALSEER_ALERT_URL" >/dev/null; then sent+=" url"
    else echo "--- alert: POST to KALSEER_ALERT_URL failed"; fi
  fi
  if [ -n "$sent" ]; then
    echo "--- alert: sent via${sent}"
  elif [ -z "${KALSEER_ALERT_CMD:-}${KALSEER_ALERT_URL:-}" ]; then
    echo "--- alert: NOT SENT (set KALSEER_ALERT_URL or KALSEER_ALERT_CMD): $msg"
  fi
  return 0
}

heartbeat() { # ping the dead-man's switch; never fails the pipeline
  # alert() can only fire from a run that started. Gap #4 (2026-10-11..10-12,
  # host down) produced no run, no log, and no alert; an external check that
  # expects this ping every day pages on its absence. Never log the URL.
  if [ -z "${KALSEER_HEARTBEAT_URL:-}" ]; then
    echo "--- heartbeat: off (set KALSEER_HEARTBEAT_URL so a run that never starts still pages someone)"
  elif curl -sf --max-time 15 --retry 2 -o /dev/null "$KALSEER_HEARTBEAT_URL"; then
    echo "--- heartbeat: sent"
  else
    echo "--- heartbeat: ping failed"
  fi
  return 0
}

health_check() { # curl the dashboard; on failure say why, never the URL
  # 2026-11-13: every step through push was ok, then "FAILED: health
  # (exit 6)". That's a name-resolution blip, which plain --retry treats as
  # permanent, and -s left the log with only the number.
  curl -sf -o /dev/null --max-time 30 --retry 5 --retry-delay 10 \
    --retry-all-errors "$HEALTH_URL" 2>/dev/null
  local rc=$? why
  [ $rc -eq 0 ] && return 0
  case $rc in
    6) why="could not resolve host" ;;
    7) why="could not connect" ;;
    22) why="HTTP error (4xx/5xx)" ;;
    28) why="timed out" ;;
    35|60) why="TLS/certificate failure" ;;
    *) why="see curl man page" ;;
  esac
  echo "--- health: curl exit $rc ($why) after 6 tries"
  return $rc
}

run_step() { # run_step <name> <cmd...>
  local name="$1"; shift
  echo "--- step: $name"
  if "$@"; then
    echo "--- ok: $name"
  else
    local rc=$?
    echo "--- FAILED: $name (exit $rc)"
    [ -z "$FAILED_STEP" ] && FAILED_STEP="$name"
  fi
}

claude_step() {
  # Wall-clock cap so a hung research session can't stall the pipeline. A
  # normal run finishes in ~8 min; the headroom absorbs upstream web-tool
  # outages, which have cost 10+ min in a single run. Keep this below the
  # unit's TimeoutStartSec.
  local out rc gap
  out="$(mktemp)"
  # A cold-starting session must hear that it is resuming after dead runs,
  # or the scoring owed for the gap days is silently skipped (gap.py).
  gap="$(python3 kalshi/gap.py "$DATA_DIR" 2>/dev/null)"
  # The repo allowlist's Edit(data/**) only matches the default ./data layout;
  # a deployed KALSEER_DATA_DIR lives outside the checkout, so the judgment
  # step could never Edit its journal and every watchlist refresh was a
  # full-file Write rewrite. Grant the file tools on the run's actual data
  # dir instead of hardcoding a host path ("//" = absolute in rule syntax;
  # $DATA_DIR brings the leading slash). Edit rules cover all file-editing
  # tools; a Write(path) rule is never matched and only draws a harness
  # warning into the log (hazard 1f).
  local head="Data directory: $DATA_DIR"
  [ -n "$gap" ] && head+=$'\n'"$gap"
  # A Hormuz week the portwatch step just completed: 11/11's brief still
  # called week 8 unpublished, off its own stale watchlist note.
  local week
  week="$(python3 kalshi/portwatch.py news "$DATA_DIR" 2>/dev/null)"
  [ -n "$week" ] && head+=$'\n'"$week"
  timeout "${KALSEER_CLAUDE_TIMEOUT:-2400}" claude -p "$head
$(cat bin/daily-prompt.md)" \
    --permission-mode default \
    --allowedTools "Read(/$DATA_DIR/**)" "Edit(/$DATA_DIR/**)" 2>&1 | tee "$out"
  rc=${PIPESTATUS[0]}
  # Expired CLI credentials fail every run until a human re-logs-in; name the
  # condition so the alert says what to do (operator item #18 — a silent
  # OAuth expiry cost 12 straight briefs in Sep 2026).
  if grep -qiE "oauth.*(expired|could not be refreshed)|failed to authenticate" "$out"; then
    AUTH_FAILED=1
  fi
  # A CLI too old for the pinned model is the other human-only fix: #42 moved
  # to claude-opus-5-5 on a host CLI that rejected it, and 7 briefs
  # (2026-10-02..10-08) died behind a generic step alert. The fix is
  # `claude update`, not /login.
  if grep -qiE "does not support this model|or newer is required" "$out"; then
    CLI_OUTDATED=1
  fi
  rm -f "$out"
  return "$rc"
}

# Settlement-critical AAA print, captured before anything that can wedge:
# raw page archived first, so a day of the gas/diesel series can never be
# lost to a failed judgment step again (gap #2 cost 12 runs in Sep 2026).
run_step aaa     python3 kalshi/aaa.py
# Hormuz settles on PortWatch's FIRST print, which it later revises; one
# query a day journals both, well before the judgment step spends quota.
run_step portwatch python3 kalshi/portwatch.py archive
# Wholesale RBOB/ULSD settles, journaled with revisions so a day's bar read
# can be cross-checked the next morning (10/17: 10/16 bar "unverified").
run_step futures python3 kalshi/futures.py archive
# Same for the rain/high-temp settlement source: NWS keeps ~7 days of CLI
# reports, and gap #3 (Oct 2026) outlived the 10/1 finals.
run_step wx      python3 kalshi/wx.py archive
# The rain family's mechanical legs (NWS PoP + board mid), frozen before the
# judgment step so a run that skips the grids can't cost a scored day.
run_step rainfreeze python3 kalshi/rainfreeze.py freeze
# Same for KXHIGH: the NWS grid high + bucket board (Santa Ana ledger, 10/17).
run_step highfreeze python3 kalshi/highfreeze.py freeze
# And for the fuel boards: RW/MOM/DRIFT odds per strike off today's AAA print,
# so board-vs-model "divergence datums" are frozen, not hand-logged (10/19).
run_step fuelfreeze python3 kalshi/fuelfreeze.py freeze
# And for RCP approval (unreadable source): RW/EMP bucket odds off Kalshi's
# own settled values vs the board, scored once each day settles (10/26).
run_step approvefreeze python3 kalshi/approvefreeze.py freeze
# And for the payrolls/CPI ladders: the nearest board per series every day,
# so the T-5 -> T-1 board move is journaled, not hand-copied (10/30).
run_step econfreeze python3 kalshi/econfreeze.py freeze

run_step settle  python3 kalshi/paper.py settle
run_step scan    python3 kalshi/scanner.py --days 7 --min-volume 1000
run_step claude  claude_step

# Judgment step must leave a brief for today; if not, that's a failure too.
# A brief that doesn't parse or match the schema counts as missing: every
# reader downstream (publish, speak, the dashboard) trusts its shape.
BRIEF="$DATA_DIR/brief-$(date +%F).json"
if [ ! -f "$BRIEF" ] && [ -z "$FAILED_STEP" ]; then
  echo "--- FAILED: claude (no $BRIEF produced)"
  FAILED_STEP="claude"
elif [ -z "$FAILED_STEP" ] && ! python3 kalshi/brief.py check "$BRIEF"; then
  echo "--- FAILED: claude ($BRIEF is not a valid brief)"
  FAILED_STEP="claude"
fi

# Shadow execution: reconcile resting shadow orders against public prints and
# publish shadow.json (paper vs what real limit orders would have filled).
run_step shadow  python3 kalshi/shadow.py reconcile
run_step publish python3 kalshi/publish.py

# Spoken brief (optional; speak.py no-ops without edge-tts installed).
# Prefer the repo venv when present — edge-tts is the one non-stdlib dep.
SPEAK_PY="python3"
[ -x .venv/bin/python ] && SPEAK_PY=".venv/bin/python"
speak_step() { # speak_step [speak.py args...]
  # The Edge read-aloud endpoint periodically 403s outdated edge-tts clients
  # (2026-10-13: 7.2.8 rejected, 7.3.1 fine). On failure, upgrade edge-tts in
  # the repo venv once and retry, so a stale client heals itself.
  "$SPEAK_PY" kalshi/speak.py "$@" && return 0
  [ -x .venv/bin/pip ] || return 1
  echo "--- speak: failed; upgrading edge-tts and retrying once"
  .venv/bin/pip install -q -U edge-tts || return 1
  "$SPEAK_PY" kalshi/speak.py "$@"
}
run_step speak speak_step
# Wiki pages for listening; only pages whose text changed are re-synthesized.
run_step speak-wiki speak_step --wiki
# Second chance for the Hormuz first prints, minutes after the morning
# archive; it makes no query unless that one skipped on arcgis errors (10/31).
run_step portwatch-late python3 kalshi/portwatch.py archive --late
# Second read of fuel boards the morning freeze caught empty (11/30: the
# diesel daily froze as '<5.6600'); no-op when every binding board is priced.
run_step fuelfreeze-late python3 kalshi/fuelfreeze.py freeze --late
if [ "$DEPLOY" = "compose" ]; then
  run_step deploy docker compose up -d
fi

# Remember the previous run's outcome so a recovery gets one ping.
PREV_OK="$(python3 -c "
import json
try: print(json.load(open('$STATUS_FILE')).get('ok'))
except Exception: print('')
")"

# Write status.json (read by the dashboard banner) BEFORE the data-repo
# commit+push, so the served status reflects this run.
LAST_SUCCESS="$(python3 -c "
import json,sys,datetime
try: prev = json.load(open('$STATUS_FILE'))
except Exception: prev = {}
now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')
ok = '$FAILED_STEP' == ''
json.dump({'ok': ok, 'failed_step': '$FAILED_STEP' or None,
           'finished_at': now,
           'last_success': now if ok else prev.get('last_success')},
          open('$STATUS_FILE','w'))
print('ok' if ok else 'failed')
")"
echo "--- status: $LAST_SUCCESS"

# Commit the day's data (audit trail) even on partial failure — the data dir
# is its own git repo (e.g. a private kalseer-data checkout). Push if it has
# a remote; skip silently if it isn't a repo at all.
if git -C "$DATA_DIR" rev-parse --git-dir >/dev/null 2>&1; then
  OPENED="$(python3 -c "
import json
try: print(len(json.load(open('$BRIEF')).get('trades_opened',[])))
except Exception: print('?')
")"
  PNL="$(python3 -c "
import json
try: print('%+.2f' % json.load(open('$DATA_DIR/public/aggregates.json'))['stats']['total_pnl'])
except Exception: print('?')
")"
  git -C "$DATA_DIR" add -A
  if ! git -C "$DATA_DIR" diff --cached --quiet; then
    git -C "$DATA_DIR" commit -m "brief: $(date +%F) (pnl \$${PNL}, ${OPENED} opened)$(
      [ -n "$FAILED_STEP" ] && echo " [FAILED: $FAILED_STEP]")" || \
      { [ -z "$FAILED_STEP" ] && FAILED_STEP="git"; }
    if git -C "$DATA_DIR" remote get-url origin >/dev/null 2>&1; then
      run_step push git -C "$DATA_DIR" push
    fi
  fi
else
  echo "--- note: $DATA_DIR is not a git repo; skipping audit-trail commit"
fi

# Health last: with a git-synced dashboard the data has to land upstream first.
run_step health health_check

# Alert on any failure (operator item #18); one extra ping on recovery so a
# fixed pipeline confirms itself. Best-effort — never changes the exit code.
if [ -n "$FAILED_STEP" ]; then
  MSG="$(date +%F): pipeline FAILED at step '$FAILED_STEP' (log: $LOG)"
  [ -n "$AUTH_FAILED" ] && \
    MSG="$(date +%F): claude CLI auth EXPIRED — ssh to the pipeline host and run 'claude' to /login, or every brief is lost until then"
  [ -n "$CLI_OUTDATED" ] && \
    MSG="$(date +%F): claude CLI too OLD for the configured model — ssh to the pipeline host and run 'claude update', or every brief is lost until then"
  alert "$MSG"
elif [ "$PREV_OK" = "False" ]; then
  alert "$(date +%F): pipeline recovered — all steps green"
fi
# Green runs only: a withheld ping is what makes the external check page.
[ -z "$FAILED_STEP" ] && heartbeat

echo "=== done $(date -Is) failed_step='${FAILED_STEP}' ==="
[ -z "$FAILED_STEP" ]
