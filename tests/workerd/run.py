"""Run the real Worker fetch implementation with a local service replacing the internet."""
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import tomllib

HERE = Path(__file__).resolve().parent
WORKER = HERE.parents[1] / "watchdog"


def main() -> None:
    config = tomllib.loads((WORKER / "wrangler.toml.example").read_text(encoding="utf-8"))
    date = json.dumps(config["compatibility_date"])
    flags = json.dumps(config.get("compatibility_flags", []))
    crons = json.dumps(json.dumps(config["triggers"]["crons"]))
    local = WORKER / "node_modules" / ".bin" / ("workerd.cmd" if os.name == "nt" else "workerd")
    binary = str(local) if local.is_file() else shutil.which("workerd")
    if not binary:
        raise SystemExit("Install the runtime with npm ci --prefix watchdog --ignore-scripts")
    command = [binary]
    with TemporaryDirectory() as tmp:
        for source in (HERE / "check.mjs", HERE / "mock.mjs", WORKER / "github.mjs"):
            shutil.copy(source, tmp)
        shutil.copy(WORKER / config["main"], Path(tmp) / "worker.mjs")
        # Replacing the built-in "internet" service keeps native fetch/redirect
        # validation intact, but even an unexpected request stays inside workerd.
        (Path(tmp) / "test.capnp").write_text(f"""
using Workerd = import "/workerd/workerd.capnp";
const config :Workerd.Config = (services = [
  (name = "watchdog", worker = (
    compatibilityDate = {date}, compatibilityFlags = {flags},
    bindings = [(name = "CRONS", json = {crons})],
    modules = [(name = "check.mjs", esModule = embed "check.mjs"),
               (name = "worker.mjs", esModule = embed "worker.mjs"),
               (name = "github.mjs", esModule = embed "github.mjs")])),
  (name = "internet", worker = (compatibilityDate = {date},
    modules = [(name = "mock.mjs", esModule = embed "mock.mjs")]))
]);
""", encoding="utf-8")
        subprocess.run([*command, "test", "test.capnp"], cwd=tmp, check=True, timeout=120)


if __name__ == "__main__":
    main()
