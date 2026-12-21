import stat
import tomllib
from pathlib import Path

import pytest
from agatha_core.crypto import ed25519_public_key, sign_ed25519, verify_ed25519
from agatha_core.encoding import b64url_decode
from agatha_node import tomlw
from agatha_node.config import Config, ConfigError, Home, TeamConfig, default_home, key_id_for


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_home_defaults_to_agatha_home_or_dot_agatha(tmp_path: Path) -> None:
    assert default_home({"AGATHA_HOME": str(tmp_path)}) == tmp_path
    assert default_home({}) == Path.home() / ".agatha"


def test_init_writes_a_private_key_and_config(tmp_path: Path) -> None:
    home = Home(tmp_path / "home")
    config = home.init("n_luis_mac")
    assert config.node == "n_luis_mac"
    assert config.key == key_id_for("n_luis_mac") == "k_luis_mac"
    assert len(config.api_token) >= 40
    assert mode(home.config_path) == 0o600
    assert mode(home.key_path("n_luis_mac")) == 0o600
    assert home.load() == config


def test_init_generates_a_node_name_and_never_overwrites(tmp_path: Path) -> None:
    home = Home(tmp_path)
    config = home.init()
    assert config.node.startswith("n_") and len(config.node) == 14
    with pytest.raises(ConfigError, match="already exists"):
        home.init()


@pytest.mark.parametrize("name", ["luis", "n_", "n_Luis", "n_a b", "n_" + "x" * 62])
def test_init_rejects_bad_node_names(tmp_path: Path, name: str) -> None:
    with pytest.raises(ConfigError, match="node name"):
        Home(tmp_path).init(name)


def test_node_key_signs_events_verifiable_with_its_public_key(tmp_path: Path) -> None:
    home = Home(tmp_path)
    config = home.init("n_a")
    event = {"format": "agatha/v0", "team": "tm_x", "type": "step.recorded", "data": {}}
    signed = sign_ed25519(event, home.private_key(config), config.key)
    public = ed25519_public_key(b64url_decode(home.public_key(config)))
    assert verify_ed25519(signed, public)


def test_keys_and_config_readable_by_others_are_refused(tmp_path: Path) -> None:
    home = Home(tmp_path)
    config = home.init("n_a")
    home.key_path("n_a").chmod(0o644)
    with pytest.raises(ConfigError, match="readable by others"):
        home.private_key(config)
    home.config_path.chmod(0o640)
    with pytest.raises(ConfigError, match="readable by others"):
        home.load()


def test_load_without_init_explains_what_to_do(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="agatha init"):
        Home(tmp_path).load()


def test_config_with_teams_round_trips(tmp_path: Path) -> None:
    home = Home(tmp_path)
    config = home.init("n_a")
    config.teams["tm_x"] = TeamConfig("git@github.com:acme/log.git", "p_ana", ["/src/a", "/s b"])
    home.save(config)
    assert home.load() == config
    assert mode(home.config_path) == 0o600


def test_team_selection(tmp_path: Path) -> None:
    config = Config("n_a", "k_a", "t")
    with pytest.raises(ConfigError, match="none"):
        config.team(None)
    config.teams["tm_x"] = TeamConfig("r", "p_a")
    assert config.team(None) == ("tm_x", config.teams["tm_x"])
    config.teams["tm_y"] = TeamConfig("r", "p_a")
    with pytest.raises(ConfigError, match="tm_x, tm_y"):
        config.team(None)
    with pytest.raises(ConfigError, match="team join"):
        config.team("tm_z")


def test_malformed_config_is_a_config_error(tmp_path: Path) -> None:
    home = Home(tmp_path)
    home.init("n_a")
    home.config_path.write_text('node = "n_a"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="key"):
        home.load()
    home.config_path.write_text("node = \n", encoding="utf-8")
    with pytest.raises(ConfigError):
        home.load()


def test_toml_writer_round_trips_through_tomllib() -> None:
    doc = {
        "a": "plain",
        "b": 'quote " backslash \\ newline \n tab \t del \x7f ñ 🙂',
        "n": -42,
        "t": True,
        "f": False,
        "list": ["x", "y z"],
        "empty": [],
        "teams": {"tm_x": {"person": "p_a", "repos": []}, "odd key": {"v": 1}},
        "solo": {},
    }
    assert tomllib.loads(tomlw.dumps(doc)) == doc


@pytest.mark.parametrize("value", [1.5, None, [1, 2], {"a": [{"b": 1}]}])
def test_toml_writer_refuses_unsupported_values(value: object) -> None:
    with pytest.raises(TypeError):
        tomlw.dumps({"v": value})


def test_passkey_credentials_round_trip(tmp_path: Path) -> None:
    from agatha_node.config import Credential

    home = Home(tmp_path / "h")
    config = home.init("n_luis_mac")
    config.credentials["-AbC_123"] = Credential(key="k_luis_1", person="p_luis", public_key="BAAA")
    home.save(config)
    assert home.load().credentials == config.credentials
