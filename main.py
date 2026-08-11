# main.py at repo root
import os
import subprocess
import sys

ROOT = os.path.abspath(os.path.dirname(__file__))

# Copy the current environment
env = os.environ.copy()

# backend/ contains all application code (including shared/)
env["PYTHONPATH"] = os.path.join(ROOT, "backend")

# print("*" * 50)
# print(env)


def run_backend():
    # Start uvicorn with proper module path
    subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "api.app:app", "--reload"],
        cwd=ROOT,
        env=env,
    )


def run_frontend():
    subprocess.Popen(
        ["npm", "run", "dev"], cwd=os.path.join(ROOT, "frontend"), env=env
    )


if __name__ == "__main__":
    run_backend()
    run_frontend()
