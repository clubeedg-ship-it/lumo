"""The public wrapper must execute commands from any working directory."""
import json
from pathlib import Path
import subprocess

OPS = Path(__file__).resolve().parents[1]


def test_wrapper_forwards_cli_arguments_from_other_directory(tmp_path):
    result = subprocess.run(
        [str(OPS / 'ce.sh'), '--store', str(tmp_path / 'store'),
         'project', 'list'], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == []
