"""No-model HTTPS probe in Harbor's native agent phase."""
import asyncio
import shlex
from pathlib import Path
from tempfile import TemporaryDirectory

from harbor.agents.nop import NopAgent
from flashrsi.integrations.swe_bench_pro import (
    AgentConfig, EnvironmentConfig, HarborTask, TaskConfig, Trial, TrialConfig,
    VerifierConfig, _PROXY_ENV, _docker_environment_import,
)
from one import BASE, TASKS, UV


class TLSProbe(NopAgent):
    async def run(self, instruction, environment, context):
        with environment.scoped_exec_env({
            **dict.fromkeys(_PROXY_ENV, ""), "NO_PROXY": "*", "no_proxy": "*"
        }):
            python = "/opt/managed/cpython-3.12.16-linux-x86_64-gnu/bin/python3"
            code = Path("s810-tls.py").read_text()
            command = shlex.join([python, "-c", code])
            result = await environment.exec(command, timeout_sec=35)
            print(result.stdout.strip(), flush=True)
            if result.return_code:
                raise RuntimeError("Model-free TLS probe failed")


async def main():
    with TemporaryDirectory(prefix="s810-tls-") as root:
        for i in (8, 10):
            task = BASE / "inputs" / TASKS[i - 1]
            native = HarborTask(task)
            trial = await Trial.create(TrialConfig(
                task=TaskConfig(path=task),
                trials_dir=Path(root),
                agent=AgentConfig(
                    import_path="s810_harbor_tls:TLSProbe",
                    override_timeout_sec=45,
                    extra_allowed_hosts=["dashscope.aliyuncs.com"],
                ),
                environment=EnvironmentConfig(
                    type="docker", delete=True,
                    import_path=_docker_environment_import(native, False), env=UV,
                ),
                verifier=VerifierConfig(disable=True),
            ))
            print(f"S{i:02} Harbor TLS", flush=True)
            result = await trial.run()
            if result.exception_info is not None:
                raise RuntimeError(result.exception_info.exception_type)


if __name__ == "__main__":
    asyncio.run(main())

