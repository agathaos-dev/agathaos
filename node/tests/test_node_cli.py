import subprocess
import sys
from importlib.metadata import entry_points, version

import agatha_core
import agatha_node


def test_version_matches_distribution_metadata() -> None:
    assert agatha_node.__version__ == version("agathaos")


def test_agatha_console_script_is_registered() -> None:
    (entry_point,) = entry_points(group="console_scripts", name="agatha")
    assert entry_point.value == "agatha_node.cli:main"


def test_version_flag_reports_node_and_core() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "agatha_node", "--version"],
        capture_output=True,
        text=True,
        check=True,
    )
    expected = f"agatha {agatha_node.__version__} (core {agatha_core.__version__})"
    assert result.stdout.strip() == expected
