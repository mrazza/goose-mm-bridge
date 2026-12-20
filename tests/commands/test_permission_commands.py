from unittest.mock import AsyncMock
from unittest.mock import MagicMock

import pytest

from acp.pool import AgentClientPool
from commands import AccessLevel
from commands import create_default_registry
from config import Config
from sessions import SessionManager
from user_store import UserStore


def _make_harness(tmp_path, approved_users=None, admin_users=None):
    config = Config(
        mattermost_url="example.com",
        mattermost_token="token",
        approved_users=approved_users if approved_users is not None else [],
        admin_users=admin_users if admin_users is not None else ["admin"],
        user_mapping_file=str(tmp_path / "missing_mapping.json"),
        user_agent_preferences_file=str(tmp_path / "prefs.json"),
        prewarm_config_file=str(tmp_path / "missing_prewarm.json"),
    )
    api = MagicMock()
    api.create_post = AsyncMock(return_value={"id": "reply_1"})
    users = {
        "alice_id": {
            "id": "alice_id",
            "username": "alice"
        },
        "bob_id": {
            "id": "bob_id",
            "username": "bob"
        },
        "admin_id": {
            "id": "admin_id",
            "username": "admin"
        },
    }
    api.get_user = AsyncMock(side_effect=lambda uid: users.get(uid))
    user_store = UserStore(config, api)
    pool = AgentClientPool(config, client_factory=lambda u, a: MagicMock())
    sessions = SessionManager(config, pool)
    registry = create_default_registry()
    broker = MagicMock()
    broker.resolve_command = AsyncMock(return_value="")
    return config, api, user_store, sessions, pool, registry, broker


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "msg,expected_action,expected_req_id,expected_scope",
    [
        ("!approve", "approve", None, "once"),
        ("!approve once", "approve", None, "once"),
        ("!approve session", "approve", None, "session"),
        ("!approve always", "approve", None, "always"),
        ("!approve 3", "approve", "3", "once"),
        ("!approve #3 session", "approve", "3", "session"),
        ("!deny", "deny", None, "once"),
        ("!deny always", "deny", None, "always"),
        ("!deny 2", "deny", "2", "once"),
        ("!deny #2 always", "deny", "2", "always"),
    ],
)
async def test_approve_and_deny_command_parsing(
    tmp_path,
    msg,
    expected_action,
    expected_req_id,
    expected_scope,
):
    config, api, user_store, sessions, pool, registry, broker = _make_harness(
        tmp_path)
    inv = registry.parse(msg, "@bot")
    assert inv is not None
    handled = await registry.dispatch(
        inv,
        post={
            "id": "p1",
            "root_id": "root_1",
            "user_id": "alice_id",
            "channel_id": "dm_1",
            "message": msg,
        },
        is_dm=True,
        is_mentioned=False,
        root_id="root_1",
        config=config,
        api=api,
        user_store=user_store,
        sessions=sessions,
        agent_pool=pool,
        permission_broker=broker,
    )
    assert handled is True
    broker.resolve_command.assert_awaited_once_with(
        root_id="root_1",
        actor_username="alice",
        effective_user_id="alice_id",
        is_admin=False,
        action=expected_action,
        scope=expected_scope,
        request_id=expected_req_id,
    )


@pytest.mark.asyncio
async def test_approve_and_deny_invalid_args_and_access(tmp_path):
    config, api, user_store, sessions, pool, registry, broker = _make_harness(
        tmp_path,
        approved_users=["alice"],
    )
    # Invalid args return usage hint without calling broker
    await registry.dispatch(
        registry.parse("!approve 1 bogus", "@bot"),
        post={
            "id": "p1",
            "user_id": "alice_id",
            "channel_id": "dm_1",
            "message": "!approve 1 bogus",
        },
        is_dm=True,
        is_mentioned=False,
        root_id="root_1",
        config=config,
        api=api,
        user_store=user_store,
        sessions=sessions,
        agent_pool=pool,
        permission_broker=broker,
    )
    broker.resolve_command.assert_not_awaited()
    assert "Usage:" in api.create_post.call_args[0][1]

    # Unapproved user Bob is ignored
    handled = await registry.dispatch(
        registry.parse("!approve", "@bot"),
        post={
            "id": "p2",
            "user_id": "bob_id",
            "channel_id": "dm_1",
            "message": "!approve",
        },
        is_dm=True,
        is_mentioned=False,
        root_id="root_1",
        config=config,
        api=api,
        user_store=user_store,
        sessions=sessions,
        agent_pool=pool,
        permission_broker=broker,
    )
    assert handled is False

    # Check help text and access level annotations
    await registry.dispatch(
        registry.parse("!help", "@bot"),
        post={
            "id": "p3",
            "user_id": "alice_id",
            "channel_id": "dm_1",
            "message": "!help",
        },
        is_dm=True,
        is_mentioned=False,
        root_id="root_1",
        config=config,
        api=api,
        user_store=user_store,
        sessions=sessions,
        agent_pool=pool,
        permission_broker=broker,
    )
    help_text = api.create_post.call_args[0][1]
    assert "!approve" in help_text
    assert "!deny" in help_text
    specs_by_name = {s.name: s for s in registry.specs}
    assert specs_by_name["approve"].access == AccessLevel.APPROVED
    assert specs_by_name["deny"].access == AccessLevel.APPROVED
