#!/usr/bin/env bash
# Launch one local synthetic scenario. Use only the child PIDs we own on exit.
set -eu
cd "$(dirname "$0")"
pids=()
cleanup() {
    trap - EXIT INT TERM
    for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done
    for pid in "${pids[@]}"; do wait "$pid" 2>/dev/null || true; done
}
trap cleanup EXIT
trap 'exit 0' INT TERM

# Never reuse (or stop) a different team's mock or data service.
data_port=$(python3 - <<'PY'
import socket, sys
for port in (8902, 8801, 8802, 8803, 8804, 8788):
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            if port != 8788:
                sys.exit(f"Port {port} is busy. No demo services started.")
            sock.bind(("127.0.0.1", 0))
            print("Port 8788 is busy. Use the alternate data API URL below.", file=sys.stderr)
        if port == 8788:
            print(sock.getsockname()[1])
PY
)
export MOCK_API=http://127.0.0.1:8902
export QWELL_DATA_API="http://127.0.0.1:$data_port"
# Run deterministic templates even on a developer laptop with a key configured.
unset ANTHROPIC_API_KEY
start() {
    local url=$1 pid
    shift
    python3 "$@" >/dev/null &
    pid=$!
    pids+=("$pid")
    python3 - "$url" "$pid" <<'PY'
import os, sys, time, urllib.request
url, pid = sys.argv[1:]
for _ in range(100):
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        break
    try:
        with urllib.request.urlopen(url, timeout=2) as r:
            r.read()
            sys.exit(0)
    except OSError:
        time.sleep(.1)
sys.exit("Startup failed at " + url)
PY
}
start "$MOCK_API/health" mock-api/server.py --port 8902
start "$QWELL_DATA_API/health" -m app.api --reload --port "$data_port" --mock "$MOCK_API"
start http://127.0.0.1:8801/api/state prototypes/gift-notice/app.py
start http://127.0.0.1:8802/ prototypes/next-step-board/app.py --mock "$MOCK_API"
start http://127.0.0.1:8803/api/state prototypes/alex-companion/app.py --api "$MOCK_API"
start http://127.0.0.1:8804/ prototypes/monday-digest/digest.py --serve --api "$MOCK_API"
cat <<EOF

QWELL • synthetic demo                   Ctrl-C stops all six services
Gift notice       http://127.0.0.1:8801/
Next-step board   http://127.0.0.1:8802/
Alex companion    http://127.0.0.1:8803/
Monday digest     http://127.0.0.1:8804/
Data API          $QWELL_DATA_API/
Mock (internal)   $MOCK_API/health

EOF
wait
