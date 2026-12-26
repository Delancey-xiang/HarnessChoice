"""Pull and offline-probe all 10 SWE-bench Pro V2 train2 Docker images."""

from pathlib import Path
import re
import shutil
import subprocess
import sys

import yaml
from flashrsi.integrations._container_payload import _setup_script

ROOT = Path(__file__).resolve().parent
BASE = Path("/home/vipuser/swe-step0/pro/baseline42")
NATIVE = Path("/home/vipuser/swe-step0/pro/native-amd64-6urJlLsB")
V2 = Path("/home/vipuser/swe-step0/tmp/hf/flashrsi/upstream/SWE-bench_Pro-os/66f92766bba642462d4bbe5479e83f91f9211862")
TASKS = (ROOT / "train2.txt").read_text().splitlines()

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


def main():
    assert len(TASKS) == len(set(TASKS)) == 10
    (ROOT / "images").mkdir(exist_ok=True)
    (ROOT / "inputs").mkdir(exist_ok=True)

    probe_script = (
        "cd /opt/flashrsi-lite\n"
        "printf 'PyYAML==6.0.3\\nclaude-agent-sdk==0.2.153\\n' >requirements.txt\n"
        + _setup_script()
        + "\nvenv/bin/python -c 'import claude_agent_sdk, yaml'\n"
        "venv/lib/python3.12/site-packages/claude_agent_sdk/_bundled/claude --version\n"
    )

    for index, task in enumerate(TASKS, 1):
        src_dir = V2 / "v2/tasks" / task
        toml = (src_dir / "task.toml").read_text()
        m = re.search(r'^docker_image\s*=\s*"([^"]+)"', toml, re.MULTILINE)
        assert m, f"No docker_image in {src_dir / 'task.toml'}"
        image = m.group(1)
        expected_image = f"ghcr.io/scaleapi/swe-bench_pro-v2:{task}"
        assert image == expected_image, f"Unexpected image {image} != {expected_image}"

        ok_file = ROOT / "images" / f"{index:02d}.ok"
        probe_file = ROOT / "images" / f"{index:02d}.probe.ok"

        inspect_rc = subprocess.run(
            ["docker", "image", "inspect", image],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ).returncode

        if inspect_rc != 0:
            avail = free_gib(ROOT)
            if avail < 15.0:
                raise RuntimeError(f"Disk free too low before pulling {index:02d}: {avail:.1f} GiB")
            print(f"[{index:02d}/10] Pulling {image} (free={avail:.1f} GiB)", flush=True)
            subprocess.run(["docker", "pull", "--platform", "linux/amd64", image], check=True)
        else:
            print(f"[{index:02d}/10] Already present: {image}", flush=True)

        info = subprocess.check_output(
            ["docker", "image", "inspect", image, "--format", "{{.Os}}/{{.Architecture}} {{.Size}}"],
            text=True,
        ).strip()
        assert info.startswith("linux/amd64 "), f"Wrong arch for {image}: {info}"
        ok_file.write_text(info + "\n")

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

        dest_dir = ROOT / "inputs" / task
        if not dest_dir.exists():
            shutil.copytree(src_dir, dest_dir, symlinks=True)
        compose = {"services": {"main": {"pull_policy": "never", "volumes": mounts}}}
        (dest_dir / "environment/docker-compose.yaml").write_text(yaml.safe_dump(compose))

        cmd = ["docker", "run", "--rm", "--pull=never", "--network", "none", "--entrypoint", "sh"]
        for mount in mounts:
            cmd.extend(["-v", mount])
        for key, value in UV.items():
            cmd.extend(["-e", f"{key}={value}"])
        out = subprocess.check_output(cmd + [image, "-ec", probe_script], text=True, stderr=subprocess.STDOUT)
        claude_ver = out.strip().splitlines()[-1]
        probe_file.write_text(f"{kind} {claude_ver}\n")
        print(f"[{index:02d}/10] OK ({kind}, {info}, claude={claude_ver}, free={free_gib(ROOT):.1f} GiB)", flush=True)

    print(f"All 10 train2 images pulled and probed. Free disk: {free_gib(ROOT):.1f} GiB", flush=True)


if __name__ == "__main__":
    main()
