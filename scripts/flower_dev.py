#!/usr/bin/env python3
"""
flower_dev.py — Start Flower for local dev without pulling the mher/flower image.

Works on macOS and Windows.

What it does:
  1. Checks that Docker and the compose stack are running.
  2. Installs flower + celery via pip if missing.
  3. Starts a temporary Docker container (rabbit-fwd) that bridges
     localhost:5672 → rabbitmq:5672 inside the compose network,
     using the already-cached rabbitmq:3-management-alpine image.
  4. Starts Flower natively (pip) on port 5555.
  5. On Ctrl-C (or any exit), kills Flower and removes the bridge container.

Usage:
  python3 scripts/flower_dev.py
  FLOWER_USER=admin FLOWER_PASSWORD=secret python3 scripts/flower_dev.py

Override any default via environment variable:
  RABBITMQ_USER, RABBITMQ_PASS, RABBITMQ_VHOST
  REDIS_HOST, REDIS_PORT
  FLOWER_USER, FLOWER_PASSWORD, FLOWER_PORT
  COMPOSE_NETWORK, BRIDGE_CONTAINER
"""

import os
import signal
import socket
import subprocess
import sys
import time

# ── Config ────────────────────────────────────────────────────────────────────
RABBITMQ_USER    = os.environ.get("RABBITMQ_USER",    "ct_user")
RABBITMQ_PASS    = os.environ.get("RABBITMQ_PASS",    "ct_pass")
RABBITMQ_VHOST   = os.environ.get("RABBITMQ_VHOST",   "ct_vhost")
REDIS_HOST       = os.environ.get("REDIS_HOST",       "localhost")
REDIS_PORT       = int(os.environ.get("REDIS_PORT",   "6379"))
FLOWER_USER      = os.environ.get("FLOWER_USER",      "admin")
FLOWER_PASSWORD  = os.environ.get("FLOWER_PASSWORD",  "admin")
FLOWER_PORT      = int(os.environ.get("FLOWER_PORT",  "5555"))
COMPOSE_NETWORK  = os.environ.get("COMPOSE_NETWORK",  "platform_appnet")
BRIDGE_CONTAINER = os.environ.get("BRIDGE_CONTAINER", "rabbit-fwd")
BROKER_HOST      = "localhost"
BROKER_PORT      = 5672

# ── Helpers ───────────────────────────────────────────────────────────────────

def run(cmd: list[str], check=True, capture=False) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        check=check,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
    )


def port_open(host: str, port: int, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def wait_for_port(host: str, port: int, timeout_s: int = 15, label: str = "") -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if port_open(host, port):
            return True
        time.sleep(1)
    return False


def docker(*args, check=True, capture=False) -> subprocess.CompletedProcess:
    return run(["docker", *args], check=check, capture=capture)


def kill_port(port: int) -> None:
    """Kill whatever process is listening on *port* (cross-platform)."""
    if sys.platform == "win32":
        try:
            result = run(
                ["netstat", "-ano"],
                capture=True, check=False,
            )
            for line in result.stdout.decode(errors="replace").splitlines():
                if f":{port} " in line and "LISTENING" in line:
                    pid = line.strip().split()[-1]
                    run(["taskkill", "/F", "/PID", pid], check=False)
        except Exception:
            pass
    else:
        try:
            result = run(
                ["lsof", "-ti", f":{port}"],
                capture=True, check=False,
            )
            for pid in result.stdout.decode().split():
                os.kill(int(pid), signal.SIGTERM)
        except Exception:
            pass


# ── Globals for cleanup ───────────────────────────────────────────────────────
flower_proc: subprocess.Popen | None = None


def cleanup() -> None:
    print("\n→ Stopping Flower...", flush=True)
    if flower_proc and flower_proc.poll() is None:
        flower_proc.terminate()
        try:
            flower_proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            flower_proc.kill()

    print("→ Removing port-bridge container...", flush=True)
    docker("rm", "-f", BRIDGE_CONTAINER, check=False, capture=True)
    print("✓ Done.", flush=True)


def handle_signal(sig, frame):  # noqa: ARG001
    cleanup()
    sys.exit(0)


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    global flower_proc

    signal.signal(signal.SIGINT,  handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    # 1. Docker running?
    result = docker("info", check=False, capture=True)
    if result.returncode != 0:
        sys.exit("✗ Docker is not running. Start Docker Desktop first.")

    # 2. Compose network exists?
    result = docker("network", "inspect", COMPOSE_NETWORK, check=False, capture=True)
    if result.returncode != 0:
        sys.exit(
            f"✗ Compose network '{COMPOSE_NETWORK}' not found.\n"
            "  Start the stack first:\n"
            "  docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d"
        )

    # 3. rabbitmq container running?
    result = docker("inspect", "rabbitmq", check=False, capture=True)
    if result.returncode != 0:
        sys.exit(
            "✗ rabbitmq container is not running.\n"
            "  Start the stack first:\n"
            "  docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d"
        )

    # 4. Install flower + celery if missing
    try:
        import celery    # noqa: F401
        import flower    # noqa: F401
    except ImportError:
        print("→ Installing flower + celery via pip...", flush=True)
        run([sys.executable, "-m", "pip", "install", "--quiet", "flower", "celery"])

    # 5. Start port-bridge container
    docker("rm", "-f", BRIDGE_CONTAINER, check=False, capture=True)
    print(f"→ Starting port bridge: localhost:{BROKER_PORT} → rabbitmq:5672 ...", flush=True)
    docker(
        "run", "--rm", "-d",
        "--name", BRIDGE_CONTAINER,
        "--network", COMPOSE_NETWORK,
        f"-p{BROKER_PORT}:{BROKER_PORT}",
        "rabbitmq:3-management-alpine",
        "sh", "-c",
        f"apk add --no-cache socat -q && socat TCP-LISTEN:{BROKER_PORT},fork,reuseaddr TCP:rabbitmq:5672",
    )

    if not wait_for_port(BROKER_HOST, BROKER_PORT, timeout_s=20, label="broker"):
        cleanup()
        sys.exit(f"✗ Port bridge failed to open localhost:{BROKER_PORT} after 20s.")
    print(f"  ✓ Broker reachable at localhost:{BROKER_PORT}", flush=True)

    # 6. Redis reachability check (non-fatal)
    if not port_open(REDIS_HOST, REDIS_PORT):
        print(f"⚠ Redis not reachable at {REDIS_HOST}:{REDIS_PORT} — result backend may be unavailable.", flush=True)

    # 7. Kill anything already on FLOWER_PORT
    kill_port(FLOWER_PORT)

    # 8. Start Flower
    print(f"→ Starting Flower on port {FLOWER_PORT}...", flush=True)
    broker_url        = f"amqp://{RABBITMQ_USER}:{RABBITMQ_PASS}@{BROKER_HOST}:{BROKER_PORT}/{RABBITMQ_VHOST}"
    result_backend    = f"redis://{REDIS_HOST}:{REDIS_PORT}/0"

    flower_proc = subprocess.Popen(
        [
            sys.executable, "-m", "celery",
            "--broker", broker_url,
            "--result-backend", result_backend,
            "flower",
            f"--port={FLOWER_PORT}",
            f"--basic_auth={FLOWER_USER}:{FLOWER_PASSWORD}",
        ],
    )

    if not wait_for_port("localhost", FLOWER_PORT, timeout_s=15, label="flower"):
        cleanup()
        sys.exit(f"✗ Flower did not start on port {FLOWER_PORT} after 15s.")

    border = "─" * 54
    print(f"\n┌{border}┐")
    print(f"│  Flower is running at http://localhost:{FLOWER_PORT:<15}│")
    print(f"│  Login : {FLOWER_USER} / {FLOWER_PASSWORD:<41}│")
    print(f"│  Press Ctrl-C to stop and clean up.              │")
    print(f"└{border}┘\n")

    # Keep alive until Flower exits or Ctrl-C
    flower_proc.wait()
    cleanup()


if __name__ == "__main__":
    main()
