from pathlib import Path

import pytest

from lotbound.cli import main


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.mark.parametrize(
    ("command", "option", "first", "second"),
    [
        ("audit", "--alpha", "0.01", "0.05"),
        ("audit", "--tolerance-count", "4", "5"),
        ("verify", "--alpha", "0.01", "0.05"),
        ("verify", "--tolerance-count", "5", "4"),
        ("assess", "--alpha", "0.05", "0.05"),
        ("assess", "--tolerance-count", "3", "4"),
        ("plan", "--alpha", "0.01", "0.05"),
        ("plan", "--tolerance-count", "3", "4"),
        ("compare", "--alpha", "0.01", "0.05"),
        ("compare", "--tolerance-count", "3", "4"),
    ],
)
def test_repeated_preset_option_is_rejected(command, option, first, second, tmp_path, capsys):
    observations = str(EXAMPLES / "plan.csv")
    design = str(EXAMPLES / "design.csv")
    certificate = str(tmp_path / "existing.json")
    output = tmp_path / "output"
    if command == "verify":
        assert main(["audit", observations, "--tolerance-count", "4", "--certificate", certificate]) == 0
        capsys.readouterr()
    else:
        populations = tmp_path / "populations.csv"
        populations.write_text("stratum,population\nFront,5\nBack,5\n", encoding="utf-8")

    command_args = {
        "audit": [observations, "--design", design, "--certificate", str(output)],
        "verify": [certificate],
        "assess": [design],
        "plan": [str(tmp_path / "populations.csv"), "--design-out", str(output)],
        "compare": [observations, observations, "--report", str(output)],
    }
    args = [command, *command_args[command]]
    if command != "verify":
        if option == "--alpha":
            args += ["--tolerance-count", "4"]
        else:
            args += ["--alpha", "0.01"]

    with pytest.raises(SystemExit) as exc:
        main([*args, option, first, f"{option}={second}"])

    assert exc.value.code == 2
    captured = capsys.readouterr()
    assert f"argument {option}: pass this option only once" in captured.err
    assert captured.out == ""
    assert not output.exists()
