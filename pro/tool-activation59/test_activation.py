"""Offline checks against the prepared candidates and five historical results."""
import asyncio
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch, AsyncMock
from urllib.parse import urlsplit

import activation as a


class PilotTest(unittest.TestCase):
    def test_manifest(self):
        jobs = list(a.trials())
        self.assertEqual(len(set(jobs)), 64)
        new = [j for j in jobs if not j.old]
        self.assertEqual(Counter(j.branch for j in new), {"T": 11, "P": 16, "T+P": 16, "T+E": 16})
        self.assertEqual(Counter(j.model for j in new), {"flash": 29, "plus": 30})
        for job in jobs:
            cfg, name = a.settings(job, "offline")
            self.assertIn(job.index, range(1, 5))
            self.assertEqual(urlsplit(cfg.agent.llm.base_url).hostname, "dashscope.aliyuncs.com")
            self.assertEqual(cfg.agent.llm.model_name, a.base.MODELS[job.model]["model_name"])
            self.assertTrue(Path(cfg.agent.harbor.artifacts_dir).is_relative_to(a.ROOT))
            if job.old:
                row = a.base.read(job.out / "cell.json")
                self.assertEqual(row["task"], "swebench-pro/" + name)
                self.assertEqual(row["model"], cfg.agent.llm.model_name)
                self.assertIsNone(row["issue"])
                self.assertIsInstance(row["official_resolved"], bool)
                self.assertEqual(row["snapshot"], a.prev.load_check(job.folder)["snapshot"])
            else:
                self.assertTrue(job.out.is_relative_to(a.ROOT))

    def test_only_the_prompt_changes(self):
        for model in a.prev.ROLES:
            for arm in a.ARMS:
                job = a.Trial(model, arm, *a.prev.FIRST)
                candidate = a.base.Snapshot.load(job.folder / "snapshot.json")
                original, runtime = a.prev.candidate(model, "H0" if arm == "P" else "T-L")
                self.assertEqual(a.base.read(job.folder / "target-runtime.json"), runtime)
                self.assertEqual(original.changed_paths(candidate), () if arm == "T" else ("CLAUDE.md",))
                if arm in a.TEXT:
                    self.assertEqual(candidate.files["CLAUDE.md"].content.decode().strip(), a.TEXT[arm])
                check = a.prev.load_check(job.folder)
                self.assertEqual(check["status"], "passed")
                self.assertFalse(check["plugin_errors"])
                self.assertEqual(check["loaded"].get("tool", False), arm != "P")
                self.assertEqual(check["loaded"].get("prompt", False), arm != "T")

    def test_independent_lanes(self):
        sample = [j for j in a.trials() if not j.old]
        with patch.object(a.run22, "pending", side_effect=list), patch.object(a.run22, "log"), \
             patch.object(asyncio, "create_subprocess_exec", new_callable=AsyncMock) as launch:
            launch.return_value.wait.return_value = 0
            asyncio.run(a.dispatch(sample, 2))
            launched = [p.args[-4:] for p in launch.call_args_list]
        self.assertCountEqual(launched, [tuple(map(str, job)) for job in sample])


if __name__ == "__main__":
    unittest.main()
