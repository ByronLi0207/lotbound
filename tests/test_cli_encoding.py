import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize(("encoding", "dock"), [("cp1252", r"Dock-\u6771"), ("utf-8", "Dock-\u6771")])
def test_audit_prints_mapped_export_in_console_encoding(tmp_path, encoding, dock):
    header = "Caf\u00e9 Location"
    export = tmp_path / "audit.csv"
    export.write_text(
        f"{header},On Hand Units,Counted Units,Discrepancies\nDock-\u6771,8,3,0\n",
        encoding="utf-8",
    )
    env = dict(os.environ, PYTHONIOENCODING=f"{encoding}:strict", PYTHONUTF8="1",
               PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
    result = subprocess.run(
        [sys.executable, "-m", "lotbound", "audit", export.name, "--columns", f"stratum={header}"],
        cwd=tmp_path, env=env, capture_output=True, encoding=encoding,
    )

    assert result.returncode == 0, result.stderr
    assert "Upper bound: 4 (50%) at 95% nominal confidence" in result.stdout
    assert f"4 exceptions in {dock}, where 3 of 8 units were inspected." in result.stdout
    assert f"Input columns: stratum={header!r}" in result.stdout
