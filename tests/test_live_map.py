"""Lab 3's starting app, and the pieces of its guide that people copy."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

LAB = Path(__file__).parent.parent / "labs/3-agent-team"


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
def test_the_app_passes_its_own_tests() -> None:
    done = subprocess.run(["node", "--test"], cwd=LAB / "live-map", check=False, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout
    assert re.search(r"pass [1-9]", done.stdout)


def test_the_map_library_is_locked_to_one_exact_file() -> None:
    page = (LAB / "live-map/index.html").read_text()
    outside = re.findall(r"<(?:script|link)[^>]*https://[^>]*>", page)
    assert len(outside) == 2
    assert all(re.search(r"@\d+\.\d+\.\d+/", tag) and "integrity=" in tag for tag in outside)
