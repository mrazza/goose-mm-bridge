import os
from unittest.mock import patch

from config import Config


def test_config_defaults():
    config = Config(mattermost_url="example.com", mattermost_token="token")
    assert config.mattermost_url == "example.com"
    assert config.mattermost_token == "token"
    assert config.mattermost_scheme == "https"
    assert config.poll_interval == 1


def test_config_approved_users():
    with patch.dict(os.environ, {"APPROVED_USERS": "user1, user2"}):
        # We pass None to trigger the __post_init__ logic that reads from env
        config = Config(approved_users=None)
        assert config.approved_users == ["user1", "user2"]


def test_config_admin_users():
    with patch.dict(os.environ, {"ADMIN_USERS": "admin1, admin2"}):
        config = Config(admin_users=None)
        assert config.admin_users == ["admin1", "admin2"]


def test_config_initialization():
    config = Config(mattermost_url="test.com",
                    mattermost_token="secret",
                    mattermost_scheme="http",
                    mattermost_port="80",
                    poll_interval=5,
                    debug=True,
                    rpc_timeout=30,
                    max_sessions=10,
                    require_user_mapping=True,
                    mcp_enabled=False)
    assert config.mattermost_url == "test.com"
    assert config.mattermost_token == "secret"
    assert config.mattermost_scheme == "http"
    assert config.mattermost_port == "80"
    assert config.poll_interval == 5
    assert config.debug is True
    assert config.rpc_timeout == 30
    assert config.max_sessions == 10
    assert config.require_user_mapping is True
    assert config.mcp_enabled is False


def test_config_approved_users_empty():
    with patch.dict(os.environ, {"APPROVED_USERS": ""}):
        config = Config(approved_users=None)
        assert config.approved_users == []


def test_config_goose_extensions_and_mcps():
    env = {
        "GOOSE_BUILTIN_EXTENSIONS": "developer, summarize",
        "GOOSE_MCP_SERVERS": '[{"name": "test", "type": "stdio"}]'
    }
    with patch.dict(os.environ, env):
        config = Config(goose_builtin_extensions=None, goose_mcp_servers=None)
        assert config.goose_builtin_extensions == ["developer", "summarize"]
        assert len(config.goose_mcp_servers) == 1
        assert config.goose_mcp_servers[0]["name"] == "test"


def test_config_goose_env_vars():
    env = {"GOOSE_PROVIDER": "openai", "OPENAI_API_KEY": "sk-test"}
    with patch.dict(os.environ, env):
        config = Config(goose_provider=None, goose_openai_api_key=None)
        assert config.goose_provider == "openai"
        assert config.goose_openai_api_key == "sk-test"


def test_load_user_config_no_file():
    from config import load_user_config
    config = Config()
    config.user_configs_dir = "/nonexistent_dir"
    loaded = load_user_config("nonexistent_user", config)
    assert loaded is config


def test_load_user_config_with_file(tmp_path):
    from config import load_user_config
    user_dir = tmp_path / "user_configs"
    user_dir.mkdir()
    user_file = user_dir / "test_user.env"
    user_file.write_text(
        "GOOSE_PROVIDER=anthropic\n"
        "GOOSE_MODEL=claude-3-5-sonnet\n"
        "OPENAI_API_KEY=sk-user-test\n"
        "RPC_TIMEOUT=120\n"
        "DEBUG=true\n"
        "GOOSE_BUILTIN_EXTENSIONS=developer,web_scrape\n"
        "GOOSE_MCP_SERVERS=[{\"name\": \"user-mcp\", \"type\": \"stdio\"}]\n"
        "CUSTOM_VAR=custom_val\n")

    config = Config()
    config.user_configs_dir = str(user_dir)
    loaded = load_user_config("test_user", config)

    assert loaded.goose_provider == "anthropic"
    assert loaded.goose_model == "claude-3-5-sonnet"
    assert loaded.goose_openai_api_key == "sk-user-test"
    assert loaded.rpc_timeout == 120
    assert loaded.debug is True
    assert loaded.goose_builtin_extensions == ["developer", "web_scrape"]
    assert len(loaded.goose_mcp_servers) == 1
    assert loaded.goose_mcp_servers[0]["name"] == "user-mcp"
    assert loaded.user_env_vars == {
        "GOOSE_PROVIDER": "anthropic",
        "GOOSE_MODEL": "claude-3-5-sonnet",
        "OPENAI_API_KEY": "sk-user-test",
        "RPC_TIMEOUT": "120",
        "DEBUG": "true",
        "GOOSE_BUILTIN_EXTENSIONS": "developer,web_scrape",
        "GOOSE_MCP_SERVERS": '[{"name": "user-mcp", "type": "stdio"}]',
        "CUSTOM_VAR": "custom_val"
    }


def test_config_hermes_env_vars():
    env = {
        "HERMES_PROVIDER":
            "openrouter",
        "HERMES_MODEL":
            "nousresearch/hermes-3-llama-3.1-405b",
        "HERMES_INFERENCE_PROVIDER":
            "together",
        "HERMES_INFERENCE_MODEL":
            "meta-llama/Meta-Llama-3.1-405B-Instruct-Turbo",
        "HERMES_YOLO_MODE":
            "true"
    }
    with patch.dict(os.environ, env):
        config = Config(hermes_provider=None,
                        hermes_model=None,
                        hermes_inference_provider=None,
                        hermes_inference_model=None,
                        hermes_yolo_mode=None)
        assert config.hermes_provider == "openrouter"
        assert config.hermes_model == "nousresearch/hermes-3-llama-3.1-405b"
        assert config.hermes_inference_provider == "together"
        assert config.hermes_inference_model == "meta-llama/Meta-Llama-3.1-405B-Instruct-Turbo"
        assert config.hermes_yolo_mode == "true"


def test_config_thinking_trace_env_vars():
    import importlib

    import config
    env = {"THINKING_TRACE": "false", "THINKING_TRACE_SIMPLIFIED": "false"}
    with patch.dict(os.environ, env):
        importlib.reload(config)
        cfg = config.Config()
        assert cfg.goose_thinking_trace is False
        assert cfg.goose_thinking_trace_simplified is False
    importlib.reload(config)


def test_load_user_config_with_hermes(tmp_path):
    from config import load_user_config
    user_dir = tmp_path / "user_configs"
    user_dir.mkdir()
    user_file = user_dir / "hermes_user.env"
    user_file.write_text("HERMES_PROVIDER=openrouter\n"
                         "HERMES_MODEL=nousresearch/hermes-3-llama-3.1-405b\n"
                         "THINKING_TRACE=false\n")

    config = Config()
    config.user_configs_dir = str(user_dir)
    loaded = load_user_config("hermes_user", config)

    assert loaded.hermes_provider == "openrouter"
    assert loaded.hermes_model == "nousresearch/hermes-3-llama-3.1-405b"
    assert loaded.goose_thinking_trace is False


def test_config_prewarm_defaults():
    config = Config()
    assert config.prewarm_config_file == "prewarm_config.json"
    assert config.prewarm_users is None


def test_config_prewarm_env():
    env = {
        "PREWARM_CONFIG_FILE": "custom_prewarm.json",
        "PREWARM_USERS": "alice:hermes,bob:goose"
    }
    with patch.dict(os.environ, env):
        config = Config(prewarm_config_file=os.getenv("PREWARM_CONFIG_FILE",
                                                      ""),
                        prewarm_users=os.getenv("PREWARM_USERS"))
        assert config.prewarm_config_file == "custom_prewarm.json"
        assert config.prewarm_users == "alice:hermes,bob:goose"


def test_load_user_config_with_prewarm(tmp_path):
    from config import load_user_config
    user_dir = tmp_path / "user_configs"
    user_dir.mkdir()
    user_file = user_dir / "user.env"
    user_file.write_text("PREWARM_CONFIG_FILE=user_prewarm.json\n"
                         "PREWARM_USERS=user:hermes\n")

    config = Config()
    config.user_configs_dir = str(user_dir)
    loaded = load_user_config("user", config)

    assert loaded.prewarm_config_file == "user_prewarm.json"
    assert loaded.prewarm_users == "user:hermes"


def test_config_model_control_defaults():
    config = Config()
    assert config.allow_model_control is True
    assert config.model_control_users is None


def test_config_model_control_env():
    env = {
        "ALLOW_MODEL_CONTROL": "false",
        "MODEL_CONTROL_USERS": "user1, user2"
    }
    with patch.dict(os.environ, env):
        config = Config(allow_model_control=os.getenv("ALLOW_MODEL_CONTROL",
                                                      "true").lower() == "true",
                        model_control_users=None)
        assert config.allow_model_control is False
        assert config.model_control_users == ["user1", "user2"]


def test_load_user_config_with_model_control(tmp_path):
    from config import load_user_config
    user_dir = tmp_path / "user_configs"
    user_dir.mkdir()
    user_file = user_dir / "locked_user.env"
    user_file.write_text("ALLOW_MODEL_CONTROL=false\n"
                         "MODEL_CONTROL_USERS=admin1,admin2\n")

    config = Config()
    config.user_configs_dir = str(user_dir)
    loaded = load_user_config("locked_user", config)

    assert loaded.allow_model_control is False
    assert loaded.model_control_users == ["admin1", "admin2"]


def test_load_user_config_empty_model_control_users(tmp_path):
    from config import load_user_config
    user_dir = tmp_path / "user_configs"
    user_dir.mkdir()
    user_file = user_dir / "user.env"
    user_file.write_text("MODEL_CONTROL_USERS=\n")

    config = Config()
    config.user_configs_dir = str(user_dir)
    loaded = load_user_config("user", config)

    assert loaded.model_control_users is None


def test_config_http_and_ssl_defaults_and_runtime_env():
    with patch.dict(os.environ, {}, clear=True):
        defaults = Config(mattermost_url="example.com", mattermost_token="tok")
        assert defaults.mattermost_ssl_verify is False
        assert defaults.mattermost_http_timeout == 30

    # Config() resolves env vars dynamically at instantiation, not import time
    with patch.dict(
            os.environ, {
                "MATTERMOST_SSL_VERIFY": "true",
                "MATTERMOST_HTTP_TIMEOUT": "15",
                "POLL_INTERVAL": "7",
            }):
        dynamic = Config()
        assert dynamic.mattermost_ssl_verify is True
        assert dynamic.mattermost_http_timeout == 15
        assert dynamic.poll_interval == 7


def test_config_get_agent_default_model():
    with patch.dict(os.environ, {"HERMES_MODEL": ""}, clear=True):
        config = Config(
            goose_model="claude-3-5-sonnet",
            hermes_model=None,
            hermes_inference_model="nous/hermes-3",
            agents={
                "goose": {
                    "command": "goose",
                    "model_env": ["GOOSE_MODEL"]
                },
                "hermes": {
                    "command": "hermes",
                    "model_env": ["HERMES_MODEL", "HERMES_INFERENCE_MODEL"]
                },
                "custom": {
                    "command": "custom-cli",
                    "env": {
                        "CUSTOM_MODEL": "custom-1"
                    },
                },
            },
        )
        assert config.get_agent_default_model("goose") == "claude-3-5-sonnet"
        assert config.get_agent_default_model("hermes") == "nous/hermes-3"
        assert config.get_agent_default_model("custom") == "custom-1"

        config.user_env_vars = {"HERMES_MODEL": "user-hermes-override"}
        assert config.get_agent_default_model(
            "hermes") == "user-hermes-override"


def test_config_permission_defaults_and_env(caplog):
    with patch.dict(os.environ, {}, clear=True):
        defaults = Config()
        assert defaults.permission_mode == "prompt"
        assert defaults.permission_timeout == 300
        assert defaults.acp_session_mode is None

    with patch.dict(
            os.environ, {
                "PERMISSION_MODE": "AUTO_APPROVE",
                "PERMISSION_TIMEOUT": "120",
                "ACP_SESSION_MODE": "dont_ask",
            }):
        cfg = Config()
        assert cfg.permission_mode == "auto_approve"
        assert cfg.permission_timeout == 120
        assert cfg.acp_session_mode == "dont_ask"

    # Invalid values log warnings and fall back safely
    with patch.dict(os.environ, {
            "PERMISSION_MODE": "auto-approve",
            "PERMISSION_TIMEOUT": "-5",
    }):
        fallback = Config()
        assert fallback.permission_mode == "prompt"
        assert fallback.permission_timeout == 300
        assert "Invalid PERMISSION_MODE" in caplog.text
        assert "Invalid PERMISSION_TIMEOUT" in caplog.text


def test_load_user_config_permission_overrides_and_clear_session_mode(tmp_path):
    from config import load_user_config
    user_dir = tmp_path / "user_configs"
    user_dir.mkdir()
    (user_dir / "alice.env").write_text("PERMISSION_MODE=deny\n"
                                        "PERMISSION_TIMEOUT=60\n"
                                        "ACP_SESSION_MODE=\n")

    with patch.dict(os.environ, {"ACP_SESSION_MODE": "dont_ask"}):
        base = Config(user_configs_dir=str(user_dir))
        assert base.acp_session_mode == "dont_ask"
        loaded = load_user_config("alice", base)
        assert loaded.permission_mode == "deny"
        assert loaded.permission_timeout == 60
        assert loaded.acp_session_mode is None
