"""Run only the local suites in a disposable copy, without .env, logs or bookings."""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUITES = (
    "integration", "consent_and_production", "p0_audio_regression",
    "multilingual_turn_ownership", "multilingual", "appointment_desk_audit",
    "regression_and_100", "phase1", "phase4_ui",
)


def main() -> int:
    env = os.environ.copy()
    for key in ("GEMINI_API_KEY", "GEMINI_MODEL", "HOSPITAL_BOOKING_API_URL", "HOSPITAL_BOOKING_API_KEY"):
        env.pop(key, None)
    env.update(APP_ENV="development", DATABASE_MODE="local", PYTHONUTF8="1")
    failed = []
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        for name in ("server", "tests", "web", "config", "prompts"):
            shutil.copytree(ROOT / name, root / name, ignore=shutil.ignore_patterns("__pycache__"))
        for name in ("data/hospital.json", "docs/DATABASE_AUDIT.md"):
            (root / name).parent.mkdir(exist_ok=True)
            shutil.copyfile(ROOT / name, root / name)
        for suite in SUITES:
            print(f"Running {suite}", flush=True)
            command = [sys.executable, "-B", f"tests/test_{suite}.py"]
            if suite == "multilingual_turn_ownership":
                command.append("--local-only")
            result = subprocess.run(command, cwd=root, env=env)
            if result.returncode:
                failed.append(suite)
    if failed:
        print("Failed suites", failed)
        return 1
    print("All offline suites passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
