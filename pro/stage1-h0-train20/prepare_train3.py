"""Pull and offline-probe SWE-bench Pro V2 train3 images (atomic writes)."""

import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import yaml
from flashrsi.integrations._container_payload import _setup_script

ROOT = Path(__file__).resolve().parent
DATA_ROOT = ROOT / "train3"
BASE = Path("/home/vipuser/swe-step0/pro/baseline42")
NATIVE = Path("/home/vipuser/swe-step0/pro/native-amd64-6urJlLsB")
V2 = Path(
    "/home/vipuser/swe-step0/tmp/hf/flashrsi/upstream/SWE-bench_Pro-os/"
    "66f92766bba642462d4bbe5479e83f91f9211862"
)
TASKS = (ROOT / "train3.txt").read_text().splitlines()

UV = dict(
    UV_PYTHON_INSTALL_DIR="/opt/managed",
    UV_PYTHON_DOWNLOADS="never",
    UV_OFFLINE="1",
    UV_NO_INDEX="1",
    UV_FIND_LINKS="/opt/wheels",
    UV_LINK_MODE="copy",
)

GNU_MOUNTS = [
    f"{BASE}/pkg/bin/uv:/opt/flashrsi-lite/bin/uv:ro",
    f"{NATIVE}/nativepy/python:/opt/managed/cpython-3.12.16-linux-x86_64-gnu:ro",
    f"{BASE}/cache42:/opt/wheels:ro",
]

MUSL_MOUNTS = [
    f"{BASE}/pkg/bin/uv:/opt/flashrsi-lite/bin/uv:ro",
    f"{NATIVE}/nativepy/python:/opt/managed/cpython-3.12.16-linux-x86_64-musl:ro",
    f"{BASE}/cache42:/opt/wheels:ro",
    f"{BASE}/glibc:/lib/x86_64-linux-gnu:ro",
    f"{BASE}/glibc/ld-linux-x86-64.so.2:/lib64/ld-linux-x86-64.so.2:ro",
]


def free_gib(path: Path) -> float:
    return shutil.disk_usage(path).free / (1024 ** 3)


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text)
    tmp.replace(path)


def write_json(path: Path, value: dict) -> None:
    atomic_write(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def prepare_indices(indices):
    assert len(TASKS) == len(set(TASKS)) == 10
    (DATA_ROOT / "images").mkdir(parents=True, exist_ok=True)
    (DATA_ROOT / "inputs").mkdir(parents=True, exist_ok=True)

    probe_script = (
        "cd /opt/flashrsi-lite\n"
        "printf 'PyYAML==6.0.3\\nclaude-agent-sdk==0.2.153\\n' >requirements.txt\n"
        + _setup_script()
        + "\nvenv/bin/python -c 'import claude_agent_sdk, yaml'\n"
        "venv/lib/python3.12/site-packages/claude_agent_sdk/_bundled/claude --version\n"
    )

    for index in indices:
        assert 1 <= index <= 10, f"Invalid index: {index}"
        task = TASKS[index - 1]
        src_dir = V2 / "v2/tasks" / task
        toml = (src_dir / "task.toml").read_text()
        m = re.search(r'^docker_image\s*=\s*"([^"]+)"', toml, re.MULTILINE)
        assert m, f"No docker_image in {src_dir / 'task.toml'}"
        image = m.group(1)
        expected_image = f"ghcr.io/scaleapi/swe-bench_pro-v2:{task}"
        assert image == expected_image, f"Unexpected image {image} != {expected_image}"

        ok_file = DATA_ROOT / "images" / f"{index:02d}.ok"
        probe_file = DATA_ROOT / "images" / f"{index:02d}.probe.ok"

        inspect_rc = subprocess.run(
            ["docker", "image", "inspect", image],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ).returncode

        if inspect_rc != 0:
            avail = free_gib(ROOT)
            if avail < 15.0:
                raise RuntimeError(f"Disk free too low before pulling {index:02d}: {avail:.1f} GiB")
            print(f"[train3 {index:02d}/10] Pulling {image} (free={avail:.1f} GiB)", flush=True)
            for attempt in range(1, 6):
                rc = subprocess.run(["docker", "pull", "--platform", "linux/amd64", image]).returncode
                if rc == 0:
                    break
                if attempt == 5:
                    raise RuntimeError(f"docker pull failed after {attempt} attempts for {image}")
                wait_sec = 10 * attempt
                print(
                    f"[train3 {index:02d}/10] Pull attempt {attempt} failed (rc={rc}), retrying in {wait_sec}s...",
                    flush=True,
                )
                time.sleep(wait_sec)
        else:
            print(f"[train3 {index:02d}/10] Already present: {image}", flush=True)

        info = subprocess.check_output(
            ["docker", "image", "inspect", image, "--format", "{{.Os}}/{{.Architecture}} {{.Size}}"],
            text=True,
        ).strip()
        assert info.startswith("linux/amd64 "), f"Wrong arch for {image}: {info}"

        kind = subprocess.check_output(
            [
                "docker", "run", "--rm", "--pull=never", "--network", "none",
                "--entrypoint", "sh", image, "-ec",
                "test -e /lib/ld-musl-x86_64.so.1 && echo musl || echo gnu",
            ],
            text=True,
        ).strip()
        assert kind in ("gnu", "musl"), f"Unexpected libc detection: {kind}"
        mounts = MUSL_MOUNTS if kind == "musl" else GNU_MOUNTS

        dest_dir = DATA_ROOT / "inputs" / task
        if not dest_dir.exists():
            shutil.copytree(src_dir, dest_dir, symlinks=True)
        compose = {"services": {"main": {"pull_policy": "never", "volumes": mounts}}}
        atomic_write(dest_dir / "environment/docker-compose.yaml", yaml.safe_dump(compose))

        cmd = ["docker", "run", "--rm", "--pull=never", "--network", "none", "--entrypoint", "sh"]
        for mount in mounts:
            cmd.extend(["-v", mount])
        for key, value in UV.items():
            cmd.extend(["-e", f"{key}={value}"])
        out = subprocess.check_output(cmd + [image, "-ec", probe_script], text=True, stderr=subprocess.STDOUT)
        claude_ver = out.strip().splitlines()[-1]
        atomic_write(probe_file, f"{kind} {claude_ver}\n")
        atomic_write(ok_file, info + "\n")
        print(
            f"[train3 {index:02d}/10] OK ({kind}, {info}, claude={claude_ver}, free={free_gib(ROOT):.1f} GiB)",
            flush=True,
        )


def main(indices):
    started = time.monotonic()
    exit_path = DATA_ROOT / "prepare_exit.json"
    DATA_ROOT.mkdir(parents=True, exist_ok=True)
    try:
        prepare_indices(indices)
    except Exception as error:
        state = {
            "status": "stopped",
            "error": str(error),
            "wall_seconds": round(time.monotonic() - started, 2),
        }
        write_json(exit_path, state)
        print(f"PREPARE STOPPED: {error}", flush=True)
        raise
    state = {
        "status": "finished",
        "indices": indices,
        "wall_seconds": round(time.monotonic() - started, 2),
    }
    write_json(exit_path, state)
    print(f"PREPARE FINISHED in {state['wall_seconds']}s", flush=True)


if __name__ == "__main__":
    raw_args = sys.argv[1:]
    idxs = [int(x) for x in raw_args] if raw_args else list(range(1, 11))
    main(idxs)
