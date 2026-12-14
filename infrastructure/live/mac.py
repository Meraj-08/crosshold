"""Run with the project Python, mac.py start | stop | status. Local endpoint file only."""
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import socket
import http.client
import shutil
import signal
import subprocess
import sys
import time

root = Path.home() / "crosshold-live"
state = root / "state"
port = 17860
origin = state / "origin"
endpoint = root / "live-endpoint.json"
pid = state / "supervisor.pid"
ns = "fmqa-sonnet55-full-70ce62d-a71e"
repo = Path(__file__).resolve().parents[2]


def backend_env():
    env = os.environ.copy()
    credentials = Path(env.get("CROSSHOLD_ENV_FILE") or root / ".env")
    for line in credentials.read_text().splitlines():
        match = re.fullmatch(r"""(?:export )?ANTHROPIC_API_KEY=["']?([\w.-]{20,})["']?\s*""", line)
        if match:
            env["ANTHROPIC_API_KEY"] = match[1]
            break
    else:
        raise SystemExit("Missing model credential")
    graph = state / (ns + ".kuzu")
    if not graph.exists():
        temp = graph.with_suffix(".part")
        shutil.copyfile(Path.home() / "crosshold-live-data/graph" / graph.name, temp)
        temp.replace(graph)
    env.update(CROSSHOLD_MODE="live", CROSSHOLD_ORIGINS="http://localhost:5173,http://127.0.0.1:5173", CROSSHOLD_ROOT=str(root / "app"), CROSSHOLD_STATE=str(state),
               CROSSHOLD_LEDGER=str(state / "ledger.json"), CROSSHOLD_NAMESPACE=ns,
               CROSSHOLD_STORE="kuzu:" + str(graph), CROSSHOLD_DAILY_CAP_USD="10",
               CROSSHOLD_RATE_PER_MIN="5", CROSSHOLD_RATE_PER_DAY="30", CROSSHOLD_TRUST_PROXY="0",
               CROSSHOLD_ORIGIN_HOST=origin.read_text(), HF_HUB_OFFLINE="1")
    return env


def healthy():
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        conn.request("GET", "/health", headers={"Host": origin.read_text()})
        response = conn.getresponse()
        return response.status == 200 and json.loads(response.read()).get("ready")
    except (OSError, ValueError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def public_ready(url):
    result = subprocess.run(["curl", "-fs", "--max-time", "5", url + "/health"], capture_output=True)
    try:
        data = json.loads(result.stdout)
        return result.returncode == 0 and data.get("mode") == "live" and data.get("ready") is True
    except (ValueError, AttributeError):
        return False


def stop(proc):
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(8)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def supervise():
    lock = pid.open("a+")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    lock.seek(0)
    lock.truncate()
    lock.write(str(os.getpid()))
    lock.flush()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    api = tunnel = awake = None
    try:
        endpoint.unlink(missing_ok=True)
        listener = socket.socket()
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", port))
        listener.listen()
        origin.write_text(secrets.token_hex(32) + ".invalid")
        env = backend_env()
        awake = subprocess.Popen(["caffeinate", "-dimsu", "-w", str(os.getpid())])
        while True:
            if not api or api.poll() is not None:
                stop(tunnel)
                tunnel = None
                endpoint.unlink(missing_ok=True)
                api = subprocess.Popen([sys.executable, "-m", "uvicorn", "backend.app:app", "--fd",
                                        str(listener.fileno()), "--no-proxy-headers", "--no-access-log"], env=env, cwd=repo, pass_fds=(listener.fileno(),))
            if (not tunnel or tunnel.poll() is not None) and healthy():
                endpoint.unlink(missing_ok=True)
                log = root / "logs/tunnel.log"
                with log.open("w") as out:
                    tunnel = subprocess.Popen(["cloudflared", "tunnel", "--no-autoupdate", "--url",
                                               f"http://127.0.0.1:{port}"],
                                              env={"PATH": os.environ["PATH"], "HOME": str(Path.home()),
                                                   "TUNNEL_HTTP_HOST_HEADER": origin.read_text()}, stdout=out, stderr=subprocess.STDOUT)
            if tunnel and tunnel.poll() is None and not endpoint.exists():
                url = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", log.read_text())
                if url and "Registered tunnel connection" in log.read_text() and public_ready(url[0]):
                    temp = endpoint.with_suffix(".tmp")
                    temp.write_text(json.dumps(dict(api=url[0], updated=int(time.time()))))
                    temp.replace(endpoint)
            time.sleep(3)
    finally:
        for proc in (tunnel, api, awake):
            stop(proc)
        endpoint.unlink(missing_ok=True)
        pid.unlink(missing_ok=True)


if __name__ == "__main__":
    os.umask(0o077)
    command = sys.argv[1]
    if command in ("start", "run"):
        state.mkdir(parents=True, exist_ok=True)
        state.chmod(0o700)
        (root / "logs").mkdir(exist_ok=True)
    if command == "run":
        supervise()
    elif command == "start":
        with (root / "logs/live.log").open("a") as out:
            subprocess.Popen([sys.executable, __file__, "run"], start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
    elif command in ("stop", "status"):
        if not pid.exists():
            sys.exit("Stopped")
        with pid.open() as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                if command == "stop":
                    os.kill(int(handle.read()), signal.SIGTERM)
                else:
                    print("Ready" if healthy() else "Unavailable", endpoint.read_text() if endpoint.exists() else "No tunnel")
            else:
                sys.exit("Stopped")
    else:
        sys.exit("Expected start, status or stop")
