import asyncio
import importlib.util
import sys
from pathlib import Path

base, stage = (Path(value).resolve() for value in sys.argv[1:3])
index = int(sys.argv[3])
assert index in {7, 8, 10}
spec = importlib.util.spec_from_file_location('original_one', base / 'one.py')
original = importlib.util.module_from_spec(spec)
spec.loader.exec_module(original)
original.BASE = stage
assert (base / 'inputs' / original.TASKS[index - 1] / 'environment/docker-compose.yaml').is_file()
assert (stage.parents[1] / 'H0.json').is_file()
asyncio.run(original.run('S', index, False))
