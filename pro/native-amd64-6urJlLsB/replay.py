from pathlib import Path
import asyncio, json, time
from harbor.models.trial.config import AgentConfig, EnvironmentConfig, TaskConfig, TrialConfig
from harbor.trial.trial import Trial

async def main():
    root = Path.cwd()
    task = next((root/"v2/tasks").glob("instance_ansible__*"))
    for role, trial_name in [("S", "trial-m502zx43"), ("L", "trial-u6acyn8n")]:
        src = root.parent/"artifacts"/role/trial_name
        metadata = json.loads((src/"result.json").read_text())
        assert metadata["task_name"].split("/")[-1] == task.name
        source = root/"source"/role
        old = source/metadata["trial_name"]
        if not old.exists():
            old.mkdir(parents=True)
            (old/"agent").mkdir()
            (old/"agent/model.patch").write_bytes((src/"agent/model.patch").read_bytes())
            (old/"result.json").write_text(json.dumps({"task_name": metadata["task_name"]}))
        patch = old/"agent/model.patch"
        assert patch.stat().st_size and patch.read_bytes() == (src/"agent/model.patch").read_bytes()
        out = root/"scores"/role
        if (out/"completed.json").exists():
            continue
        print("START", role, time.ctime(), flush=True)
        start=time.monotonic()
        replay = await Trial.create(TrialConfig(
            task=TaskConfig(path=task), trials_dir=out,
            agent=AgentConfig(import_path="patch_replay:PatchReplayAgent", model_name="replay",
                              kwargs={"source_job":str(source)}),
            environment=EnvironmentConfig(type="docker", delete=True, force_build=False)))
        result=await replay.run()
        if result.exception_info is not None:
            raise RuntimeError(result.exception_info.exception_message)
        record=json.loads((replay.paths.agent_dir/"replay.json").read_text())
        assert record["apply_rc"]==0 and record["patch"]==str(patch)
        reward=result.verifier_result.rewards["reward"]
        assert reward in (0,1)
        summary=dict(role=role, apply_rc=record["apply_rc"], reward=reward, resolved=bool(reward),
                     seconds=round(time.monotonic()-start,2), trial=replay.paths.agent_dir.parent.name)
        print(summary,flush=True)
        (out/"completed.json").write_text(json.dumps(summary,indent=2))
asyncio.run(main())
