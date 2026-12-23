"""Run independent fixture suites without touching an existing database."""
import os
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
env = {k: v for k, v in os.environ.items() if not k.startswith("DEALBASKET_") and k != "GOOGLE_APPLICATION_CREDENTIALS"}
env["DEALBASKET_V17_PAUSE_ORDERS"] = "0"
for path in sorted((root / "tests").glob("test_*.py")):
    print(f"=== {path.name} ===", flush=True)
    subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", path.name, "-q"], cwd=root, env=env, check=True)
