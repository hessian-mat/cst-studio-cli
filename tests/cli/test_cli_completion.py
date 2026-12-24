from __future__ import annotations

from click.shell_completion import BashComplete

from cli_util import run_cli
from cst_studio_cli.cli.build import COMPLETE_VAR, PROG, build_cli
from cst_studio_cli.engine.tools import all_tools


def test_completion_prints_scripts_for_every_shell() -> None:
    for shell in ("bash", "zsh", "fish", "powershell"):
        code, out, err = run_cli(["completion", shell])
        assert code == 0, shell
        assert err == "", shell
        assert out.strip(), shell
        assert '"status"' not in out, shell
        assert COMPLETE_VAR in out or shell == "powershell", shell
        assert PROG in out, shell


def test_completion_rejects_unknown_shell() -> None:
    code, _out, err = run_cli(["completion", "tcsh"])
    assert code == 1
    assert "bash" in err and "powershell" in err


def test_completion_command_completes_shell_names() -> None:
    completer = BashComplete(build_cli(), {}, PROG, COMPLETE_VAR)
    items = completer.get_completions(["completion"], "")
    assert [item.value for item in items] == ["bash", "zsh", "fish", "powershell"]


def test_tool_describe_completes_tool_names() -> None:
    completer = BashComplete(build_cli(), {}, PROG, COMPLETE_VAR)
    expected = [
        tool.name for tool in all_tools() if tool.name.startswith("mesh-")
    ]
    items = completer.get_completions(["tool", "describe", "--tool"], "mesh-")
    assert [item.value for item in items] == expected
    assert all(item.help for item in items)
    assert [item.value for item in completer.get_completions(["tool", "describe", "--tool"], "")] == [
        tool.name for tool in all_tools()
    ]
