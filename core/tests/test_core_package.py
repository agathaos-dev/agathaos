from importlib.metadata import version

import agatha_core


def test_version_matches_distribution_metadata() -> None:
    assert agatha_core.__version__ == version("agathaos-core")
