#!/usr/bin/env bash
# Unreal editor loop helpers for any project (Git Bash on Windows, bash on macOS). See SKILL.md next to this file.
#   ue.sh info                       project, engine, target, log, MCP port that the script found
#   ue.sh build [Target] [Config]    build (default <Project>Editor Development). The editor must be closed
#   ue.sh running                    editor processes; exit 1 when none
#   ue.sh launch [/Game/Map]         start the editor on the project (and a map)
#   ue.sh wait-mcp [seconds]         wait until the Unreal MCP server answers
#   ue.sh wait-log <regex> [seconds] wait for a NEW log line that matches (counts lines at the start)
#   ue.sh log <regex> [n]            last n matching log lines, timestamps cut
#   ue.sh live-result [seconds]      wait for the result of LiveCoding.Compile
#   ue.sh command <text> <start> <done> [seconds] submit once and require execution acknowledgment
#   ue.sh play [/Game/Map]           start Play (load the map first when given and not open); wait for the play world
#   ue.sh stop                       end Play
#   ue.sh console <command...>       run a console command (Play world during Play), print the log lines it wrote
#   ue.sh state [--json]             editor, MCP, map, Play, seconds since the activity files changed (a human plays)
#   ue.sh cycle [/Game/Map] [--force] [-- <command>...]  close (refused while a human plays), build, launch, Play, commands
# Overrides: UE_PROJECT (.uproject path), UE_ENGINE (engine root, the folder that has Engine/), UE_MCP_PORT (8000),
#   UE_ACTIVITY_DIR (Saved/Playtest), UE_ACTIVITY_GLOB (*.jsonl), UE_ACTIVE_SECONDS (30),
#   UE_ACTIVITY_PATTERN (unset: a changed file is a human; set: a regex for a line only a person's input writes, which
#   must be in the last UE_ACTIVITY_WINDOW (60) s of the newest file, by its "time" ms field).
#   An activity file with a .agent sibling (x.agent next to x.jsonl) is an agent's run: it never counts.
set -u

find_uproject() {
  if [ -n "${UE_PROJECT:-}" ]; then echo "$UE_PROJECT"; return; fi
  local dir="$PWD"
  while [ -n "$dir" ] && [ "$dir" != "/" ]; do
    local hit; hit=$(ls "$dir"/*.uproject 2>/dev/null | head -1)
    if [ -n "$hit" ]; then echo "$hit"; return; fi
    dir=$(dirname "$dir")
  done
}

find_engine() {
  if [ -n "${UE_ENGINE:-}" ]; then echo "$UE_ENGINE"; return; fi
  local assoc; assoc=$(sed -n 's/.*"EngineAssociation" *: *"\([^"]*\)".*/\1/p' "$UPROJECT" | head -1)
  case "$(uname -s)" in
    MINGW*|MSYS*|CYGWIN*)
      # a GUID (or any custom name) is a registered build; a version is a Launcher install
      local reg; reg=$(reg query "HKCU\\Software\\Epic Games\\Unreal Engine\\Builds" 2>/dev/null | tr -d '\r' \
        | grep -F -- "$assoc" | sed -n 's/.*REG_SZ *//p' | head -1)
      if [ -n "$reg" ]; then echo "$reg"; return; fi
      local dat="C:/ProgramData/Epic/UnrealEngineLauncher/LauncherInstalled.dat"
      if [ -f "$dat" ]; then
        local loc; loc=$(python -c "import json,sys;d=json.load(open(sys.argv[1]));print(next((i['InstallLocation'] for i in d['InstallationList'] if i['AppName']=='UE_'+sys.argv[2]),''))" "$dat" "$assoc" 2>/dev/null)
        if [ -n "$loc" ]; then echo "$loc"; return; fi
      fi
      echo "C:/Program Files/Epic Games/UE_$assoc" ;;
    Darwin)
      local plist="$HOME/Library/Application Support/Epic/UnrealEngine/Install.ini"
      if [ -f "$plist" ] && grep -q "^$assoc=" "$plist"; then grep "^$assoc=" "$plist" | cut -d= -f2-; return; fi
      echo "/Users/Shared/Epic Games/UE_$assoc" ;;
    *) echo "$HOME/UnrealEngine" ;;
  esac
}

UPROJECT=$(find_uproject)
if [ -z "$UPROJECT" ]; then echo "no .uproject in this folder or above (set UE_PROJECT)"; exit 2; fi
# the Windows form (C:/...) on Git Bash: the engine tools take Windows paths
PROJECT_DIR=$(cd "$(dirname "$UPROJECT")" && { pwd -W 2>/dev/null || pwd; })
NAME=$(basename "$UPROJECT" .uproject)
UPROJECT="$PROJECT_DIR/$NAME.uproject"
ENGINE=$(find_engine)
LOG="$PROJECT_DIR/Saved/Logs/$NAME.log"
PORT="${UE_MCP_PORT:-8000}"
case "$(uname -s)" in
  Darwin) PLATFORM=Mac; BUILD="$ENGINE/Engine/Build/BatchFiles/Mac/Build.sh"
          EDITOR="$ENGINE/Engine/Binaries/Mac/UnrealEditor.app/Contents/MacOS/UnrealEditor" ;;
  MINGW*|MSYS*|CYGWIN*) PLATFORM=Win64; BUILD="$ENGINE/Engine/Build/BatchFiles/Build.bat"
          EDITOR="$ENGINE/Engine/Binaries/Win64/UnrealEditor.exe" ;;
  *) PLATFORM=Linux; BUILD="$ENGINE/Engine/Build/BatchFiles/Linux/Build.sh"
     EDITOR="$ENGINE/Engine/Binaries/Linux/UnrealEditor" ;;
esac
cut_ts() { sed 's/^\[[^]]*\]\[[^]]*\]//'; }
HERE=$(cd "$(dirname "$0")" && pwd)
ACTIVITY_DIR="${UE_ACTIVITY_DIR:-$PROJECT_DIR/Saved/Playtest}"
ACTIVITY_GLOB="${UE_ACTIVITY_GLOB:-*.jsonl}"
ACTIVE_SECONDS="${UE_ACTIVE_SECONDS:-30}"
PLAY_UP="Bringing up level for play took"
PLAY_START="Creating play world package"
PLAY_DOWN="Shutting down PIE online subsystems"

find_python() {
  # -I ignores Python environment settings. Enable UTF-8 with the interpreter flag.
  for candidate in python3 python; do
    if "$candidate" -X utf8 -I -c 'import sys; sys.exit(sys.version_info < (3, 9))' >/dev/null 2>&1; then
      echo "$candidate"; return 0
    fi
  done
  printf 'No Python 3.9+ interpreter found.\n' >&2; return 1
}

# the PIDs of this project's editors: not the editor of another project or worktree, not a headless -game run
# (-like is case-insensitive; the command line can have backslashes)
editor_pids() {
  powershell.exe -NoProfile -Command "(Get-CimInstance Win32_Process -Filter \"Name='UnrealEditor.exe'\" | Where-Object { \$c = ([string]\$_.CommandLine).Replace('\\','/'); \$c -like '*$UPROJECT*' -and \$c -notlike '* -game*' }).ProcessId" 2>/dev/null | tr -d '\r' | grep .
}

editor_running() {
  if [ "$PLATFORM" = Win64 ]; then editor_pids
  else pgrep -fl UnrealEditor; fi
}

mcp_up() {
  curl -s -m 3 -X POST "http://127.0.0.1:$PORT/mcp" -H "Content-Type: application/json" \
    -H "Accept: application/json, text/event-stream" \
    -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"probe","version":"1"}}}' \
    | grep -q '"result"'
}

count() { local n; n=$(grep -acE "$1" "$LOG" 2>/dev/null); echo "${n:-0}"; }

# wait_new <regex> <seconds> <matches before>: print the matching lines that came after
wait_new() {
  local start="$3" now t
  for ((t = 0; t < $2; t += 3)); do
    now=$(count "$1")
    # a new log file (editor restart) has fewer lines: take every match
    if [ "$now" -lt "$start" ]; then start=0; fi
    if [ "$now" -gt "$start" ]; then grep -aE "$1" "$LOG" | tail -n $((now - start)) | cut_ts; return 0; fi
    sleep 3
  done
  echo "timeout: no new line for /$1/ in $2s"; return 1
}

# the editor map: the last `MAP LOAD` of the log, else the map of the command line, else EditorStartupMap
current_map() {
  local line; line=$(grep -aE 'LogInit: Command Line:|Cmd: MAP LOAD FILE=' "$LOG" 2>/dev/null | tail -1)
  case "$line" in
    # shortcut: a plugin map shows as /Game/...; read the log line when the map is in a plugin
    *"MAP LOAD FILE="*) echo "$line" | sed -n 's|.*/Content/\(.*\)\.umap".*|/Game/\1|p'; return ;;
    *"Command Line:"*) line=$(echo "${line#*Command Line:}" | tr ' ' '\n' | grep -m1 '^/') ;;
  esac
  [ -n "$line" ] || line=$(sed -n 's/^EditorStartupMap=\([^.]*\).*/\1/p' "$PROJECT_DIR/Config/DefaultEngine.ini" 2>/dev/null | tr -d '\r' | head -1)
  echo "${line:-unknown}"
}

# sets RUNNING MCP PLAYING MAP AGE ACTIVE. Play state from the log: the last PIE start or end line
read_state() {
  RUNNING=false; MCP=false; PLAYING=false
  if editor_running >/dev/null; then
    RUNNING=true
    if mcp_up; then MCP=true; fi
    case "$(grep -aE "$PLAY_START|$PLAY_DOWN" "$LOG" 2>/dev/null | tail -1)" in *"$PLAY_START"*) PLAYING=true ;; esac
  fi
  MAP=$(current_map)
  AGE=$("$PY" -X utf8 -I -c 'import glob, os, sys, time
m = [os.path.getmtime(f) for f in glob.glob(os.path.join(sys.argv[1], sys.argv[2])) if not os.path.exists(os.path.splitext(f)[0] + ".agent")]
print(max(0, int(time.time() - max(m))) if m else "")' "$ACTIVITY_DIR" "$ACTIVITY_GLOB")
  ACTIVE=false
  if [ -n "$AGE" ] && [ "$AGE" -lt "$ACTIVE_SECONDS" ]; then ACTIVE=true; fi
  # any Play can write the files: with UE_ACTIVITY_PATTERN, only a line that matches it (a row that a person's input
  # writes) in the last UE_ACTIVITY_WINDOW s of the newest file counts. Window by the "time" field (ms) of the rows
  if $ACTIVE && [ -n "${UE_ACTIVITY_PATTERN:-}" ]; then
    INPUT=$("$PY" -X utf8 -I -c 'import glob, os, re, sys
p = max((f for f in glob.glob(os.path.join(sys.argv[1], sys.argv[2])) if not os.path.exists(os.path.splitext(f)[0] + ".agent")), key=os.path.getmtime)
with open(p, "rb") as f:
    f.seek(max(0, os.path.getsize(p) - 1048576))
    lines = f.read().decode("utf-8", "replace").splitlines()
pat, tm = re.compile(sys.argv[3]), re.compile(r"\"time\":([0-9]+)")
rows = [(int(m.group(1)) if m else None, bool(pat.search(l))) for l in lines for m in [tm.search(l)]]
end = max((t for t, _ in rows if t is not None), default=None)
print("yes" if any(h and (t is None or end is None or t >= end - float(sys.argv[4]) * 1000) for t, h in rows) else "")' \
      "$ACTIVITY_DIR" "$ACTIVITY_GLOB" "$UE_ACTIVITY_PATTERN" "${UE_ACTIVITY_WINDOW:-60}")
    [ -n "$INPUT" ] || ACTIVE=false
  fi
}

case "${1:-}" in
  info)
    printf 'project  %s\nengine   %s\ntarget   %sEditor %s\nlog      %s\nmcp      http://127.0.0.1:%s/mcp\n' \
      "$UPROJECT" "$ENGINE" "$NAME" "$PLATFORM" "$LOG" "$PORT"
    [ -f "$BUILD" ] || echo "WARNING: no build script at $BUILD (set UE_ENGINE)"
    ;;
  build)
    if [ "$PLATFORM" = Win64 ]; then
      # Git Bash cannot run a .bat whose path has spaces (cmd stops at "C:\Program"): go through PowerShell
      powershell.exe -NoProfile -Command "& '$BUILD' '${2:-${NAME}Editor}' $PLATFORM '${3:-Development}' '-Project=$UPROJECT' -WaitMutex" 2>&1
    else
      "$BUILD" "${2:-${NAME}Editor}" "$PLATFORM" "${3:-Development}" "-Project=$UPROJECT" -WaitMutex 2>&1
    fi | grep -E "error|warning C|Result:|Total execution|BUILD (SUCCESSFUL|FAILED)|not recognized" | tail -40
    ;;
  running)
    editor_running || exit 1
    ;;
  launch)
    if editor_running >/dev/null; then echo "already running"; exit 1; fi
    if [ "$PLATFORM" = Win64 ]; then
      # Start-Process detaches the editor from this shell. Its working folder is Engine/Binaries/Win64:
      # give py commands absolute paths
      powershell.exe -NoProfile -Command "Start-Process '$EDITOR' -ArgumentList '\"$UPROJECT\"'${2:+,'$2'}" \
        && echo "launched $NAME ${2:-}"
    else
      nohup "$EDITOR" "$UPROJECT" ${2:+"$2"} >/dev/null 2>&1 & echo "launched $NAME ${2:-}"
    fi
    ;;
  wait-mcp)
    LIMIT="${2:-450}"
    for ((t = 0; t < LIMIT; t += 5)); do
      if mcp_up; then echo "MCP up after ${t}s"; exit 0; fi
      sleep 5
    done
    echo "MCP timeout after ${LIMIT}s"; exit 1
    ;;
  command)
    PYTHON=$(find_python) || exit 1
    # a project runner that sends the command in one call with no keyboard focus (UE_EXEC, or Scripts/ue_exec.py of
    # the project): the Cmd box path below needs a fresh Slate snapshot after each editor start
    EXEC="${UE_EXEC:-$(dirname "$UPROJECT")/Scripts/ue_exec.py}"
    # Scripts/ue_exec.py always uses port 8000
    if [ -f "$EXEC" ] && [ "$PORT" = 8000 ]; then "$PYTHON" -X utf8 -I "$EXEC" "${2:?command required}"; exit $?; fi
    "$PYTHON" -X utf8 -I "$HERE/run_command.py" "${2:?command required}" --log "$LOG" --port "$PORT" --project "$UPROJECT" \
      --start-marker "${3:?start marker required}" --done-marker "${4:?completion marker required}" --timeout "${5:-120}"
    ;;
  wait-log)
    wait_new "$2" "${3:-300}" "$(count "$2")"
    ;;
  log)
    grep -aE "$2" "$LOG" | tail -n "${3:-20}" | cut_ts
    ;;
  live-result)
    "$0" wait-log "Live coding succeeded|Live coding failed|error C[0-9]+|No changes" "${2:-240}"
    ;;
  play)
    BEFORE=$(count "$PLAY_UP")
    OUT=$("$0" command "py \"$HERE/pie_start.py\"${2:+ $2}" "PIE_START: begin" "PIE_START: done" 120) || { echo "$OUT"; exit 1; }
    RESULT=$(grep -aE "PIE_START: (play requested|already playing|map )" "$LOG" | tail -1 | cut_ts); echo "$RESULT"
    case "$RESULT" in *"play requested"*) ;; *"already playing"*) exit 0 ;; *) exit 1 ;; esac
    wait_new "$PLAY_UP" 120 "$BEFORE" | tail -1
    exit "${PIPESTATUS[0]}"
    ;;
  stop)
    BEFORE=$(count "$PLAY_DOWN")
    OUT=$("$0" command "py \"$HERE/pie_stop.py\"" "PIE_STOP: begin" "PIE_STOP: done" 60) || { echo "$OUT"; exit 1; }
    RESULT=$(grep -aE "PIE_STOP: (stop requested|not playing)" "$LOG" | tail -1 | cut_ts); echo "$RESULT"
    case "$RESULT" in *"not playing"*) exit 0 ;; esac
    wait_new "$PLAY_DOWN" 60 "$BEFORE" | tail -1
    exit "${PIPESTATUS[0]}"
    ;;
  console)
    shift; [ $# -gt 0 ] || { echo "console command required"; exit 2; }
    TAG="c$$x$RANDOM"
    OUT=$("$0" command "py \"$HERE/console.py\" $TAG $*" "UE_CONSOLE: begin $TAG" "UE_CONSOLE: done $TAG" "${UE_CONSOLE_TIMEOUT:-120}")
    RC=$?
    [ $RC = 0 ] || echo "$OUT"
    tail -n 20000 "$LOG" | awk -v b="UE_CONSOLE: begin $TAG" -v d="UE_CONSOLE: done $TAG" \
      'index($0, d) {exit} p {print} index($0, b) {p = 1}' | cut_ts
    exit $RC
    ;;
  state)
    PY=$(find_python) || exit 1
    read_state
    if [ "${2:-}" = --json ]; then
      printf '{"editor": %s, "mcp": %s, "map": "%s", "play": %s, "activity_seconds": %s, "human_active": %s}\n' \
        "$RUNNING" "$MCP" "$MAP" "$PLAYING" "${AGE:-null}" "$ACTIVE"
    else
      printf 'editor   %s\nmcp      %s\nmap      %s\nplay     %s\nactivity %s\n' "$RUNNING" "$MCP" "$MAP" "$PLAYING" \
        "$([ -n "$AGE" ] && echo "${AGE}s ago, human active: $ACTIVE" || echo "no $ACTIVITY_GLOB in $ACTIVITY_DIR")"
    fi
    ;;
  cycle)
    shift; FORCE=0; CYCLE_MAP=""; CMDS=()
    while [ $# -gt 0 ]; do
      case "$1" in --force) FORCE=1 ;; --) shift; CMDS=("$@"); break ;; *) CYCLE_MAP="$1" ;; esac
      shift
    done
    PY=$(find_python) || exit 1
    read_state
    # no map given: come back to the open map
    [ -n "$CYCLE_MAP" ] || [ "$MAP" = unknown ] || CYCLE_MAP="$MAP"
    if $ACTIVE && [ $FORCE = 0 ]; then
      echo "refused: $ACTIVITY_DIR changed ${AGE}s ago, a human may be playing. Wait or ask. --force when the Play is yours"
      exit 3
    fi
    if $RUNNING; then
      # QUIT_EDITOR first: a WM_CLOSE (taskkill) left the editor open for 90 s twice in a row, while QUIT_EDITOR closed
      # the same editor at once (2026-12-08)
      t=0
      if $MCP; then "$0" command QUIT_EDITOR "Cmd: QUIT_EDITOR" "Engine exit requested" 15 >/dev/null 2>&1
        for ((; t < 60; t += 3)); do editor_running >/dev/null || break; sleep 3; done; fi
      if editor_running >/dev/null; then
        # a polite close: the editor can stop on a save dialog, and then this script never kills it
        if [ "$PLATFORM" = Win64 ]; then for pid in $(editor_pids); do taskkill //PID "$pid" >/dev/null 2>&1; done
        else pkill -x UnrealEditor; fi
        for ((t = 0; t < 90; t += 3)); do editor_running >/dev/null || break; sleep 3; done
      fi
      if editor_running >/dev/null; then echo "the editor did not close in 90 s (a save dialog?). Nothing was killed"; exit 4; fi
      echo "editor closed after ${t}s"
    fi
    # shortcut: the time limit stops this script, not a build already started; GNU timeout only (gtimeout on macOS)
    TIMEOUT=$(command -v timeout || command -v gtimeout || true)
    BUILD_OUT=$(${TIMEOUT:+$TIMEOUT 1800} "$0" build)
    if ! grep -q "Result: Succeeded" <<<"$BUILD_OUT"; then
      echo "build failed:"; grep -E "error|FAILED|Result:|not recognized" <<<"$BUILD_OUT" | head -15; exit 5
    fi
    grep -E "Result:|Total execution" <<<"$BUILD_OUT"
    "$0" launch ${CYCLE_MAP:+"$CYCLE_MAP"} || exit 6
    "$0" wait-mcp 450 || exit 6
    "$0" play || exit 7
    for c in ${CMDS[@]+"${CMDS[@]}"}; do
      echo "> $c"; "$0" console "$c" || exit 8
    done
    ;;
  *)
    sed -n '2,21p' "$0"; exit 2
    ;;
esac
