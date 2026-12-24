"""Relative tool workdirs resolve against the project workdir, not the launch directory."""
import json
import os

import pytest

from modules.ai_handler import ToolCall
from modules.logger import OrchestratorLogger
from modules.tool_executor import ToolExecutor


@pytest.fixture
def te(tmp_path):
    (tmp_path / "sub").mkdir()
    return ToolExecutor(workdir=str(tmp_path), logger_instance=OrchestratorLogger(name="wd", console_output=False))


def _run(te, *calls):
    outs = te.execute_tools([ToolCall(id=str(i), type=t, args=a) for i, (t, a) in enumerate(calls)])
    return [json.loads(o["output"]) for o in outs]


@pytest.mark.parametrize("args,expected", [
    ({"workdir": "."}, ""),
    ({"workdir": "sub"}, "sub"),
    ({"workdir": ""}, ""),
    ({}, ""),
])
def test_shell_runs_in_project(te, args, expected):
    out, = _run(te, ("shell", {"command": "pwd -P", **args}))
    assert out["output"].strip() == os.path.realpath(os.path.join(te.workdir, expected))


def test_absolute_workdir_is_kept(te, tmp_path_factory):
    other = tmp_path_factory.mktemp("other")
    out, = _run(te, ("shell", {"command": "pwd -P", "workdir": str(other)}))
    assert out["output"].strip() == os.path.realpath(other)


def test_missing_workdir_is_an_error_and_command_does_not_run(te, tmp_path):
    out, = _run(te, ("shell", {"command": f"touch {tmp_path}/ran", "workdir": "nope"}))
    assert out["status"] == "error"
    assert "nope" in out["message"]
    assert not (tmp_path / "ran").exists()


def test_files_and_merged_edits_use_project(te, tmp_path):
    _run(te, ("write_file", {"file_path": "a.txt", "new_content": "1\n2\n3", "workdir": "."}))
    out, = _run(te, ("read_file", {"file_path": "a.txt", "workdir": "."}))
    assert out["status"] == "success"
    # The same directory spelled two ways must still merge into one edit.
    outs = _run(te,
                ("write_file", {"file_path": "a.txt", "new_content": "A\nB", "start_line": 1, "end_line": 1, "workdir": "."}),
                ("write_file", {"file_path": "a.txt", "new_content": "C", "start_line": 3, "end_line": 3, "workdir": str(tmp_path)}))
    assert [o["status"] for o in outs] == ["success", "success"]
    assert (tmp_path / "a.txt").read_text().split() == ["A", "B", "2", "C"]


def test_call_args_are_not_mutated(te):
    call = ToolCall(id="1", type="shell", args={"command": "true", "workdir": "."})
    te.execute_tools([call])
    assert call.args["workdir"] == "."
