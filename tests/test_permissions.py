import asyncio
from unittest.mock import AsyncMock
from unittest.mock import MagicMock

import pytest

from acp.pool import AgentClientPool
from config import Config
from permissions import format_permission_card
from permissions import format_tool_preview
from permissions import format_tool_summary
from permissions import PermissionBroker
from permissions import select_permission_outcome
from sessions import SessionManager
from user_store import UserStore

HERMES_OPTIONS = [
    {
        "optionId": "allow_once",
        "name": "Allow once",
        "kind": "allow_once",
    },
    {
        "optionId": "allow_session",
        "name": "Allow for session",
        "kind": "allow_always",
    },
    {
        "optionId": "allow_always",
        "name": "Allow always",
        "kind": "allow_always",
    },
    {
        "optionId": "deny",
        "name": "Deny",
        "kind": "reject_once",
    },
    {
        "optionId": "deny_always",
        "name": "Deny always",
        "kind": "reject_always",
    },
]


def _make_broker(
    tmp_path,
    *,
    permission_mode="prompt",
    permission_timeout=5,
    admin_users=None,
    user_env_text=None,
):
    user_configs_dir = tmp_path / "user_configs"
    user_configs_dir.mkdir(exist_ok=True)
    if user_env_text is not None:
        (user_configs_dir / "linux_alice.env").write_text(user_env_text)

    config = Config(
        mattermost_url="example.com",
        mattermost_token="token",
        permission_mode=permission_mode,
        permission_timeout=permission_timeout,
        admin_users=admin_users if admin_users is not None else ["admin"],
        user_configs_dir=str(user_configs_dir),
        user_mapping_file=str(tmp_path / "missing_mapping.json"),
        user_agent_preferences_file=str(tmp_path / "prefs.json"),
        prewarm_config_file=str(tmp_path / "missing_prewarm.json"),
    )
    api = MagicMock()
    post_counter = [0]

    async def create_post(channel_id, message, root_id=None, **kwargs):
        post_counter[0] += 1
        return {"id": f"perm_post_{post_counter[0]}"}

    api.create_post = AsyncMock(side_effect=create_post)
    api.update_post = AsyncMock(return_value={"id": "updated"})
    api.add_reaction = AsyncMock(return_value={"ok": True})
    api.get_reactions = AsyncMock(return_value=[])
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
    broker = PermissionBroker(config=config, api=api, user_store=user_store)
    broker.set_bot_id("bot_id")
    sessions = SessionManager(config, pool, permission_broker=broker)
    broker.set_sessions(sessions)
    sessions.activate(
        "alice_id",
        "root_1",
        "acp_sid_1",
        "linux_alice",
        "hermes",
        None,
        channel_id="chan_1",
    )
    return config, api, user_store, sessions, broker


def test_select_permission_outcome_scopes_and_fallbacks():
    outcome, opt = select_permission_outcome(
        HERMES_OPTIONS,
        action="approve",
        scope="once",
    )
    assert outcome == {"outcome": "selected", "optionId": "allow_once"}
    assert opt["name"] == "Allow once"

    outcome, _ = select_permission_outcome(
        HERMES_OPTIONS,
        action="approve",
        scope="session",
    )
    assert outcome == {"outcome": "selected", "optionId": "allow_session"}

    outcome, _ = select_permission_outcome(
        HERMES_OPTIONS,
        action="approve",
        scope="always",
    )
    assert outcome == {"outcome": "selected", "optionId": "allow_always"}

    outcome, _ = select_permission_outcome(
        HERMES_OPTIONS,
        action="deny",
        scope="once",
    )
    assert outcome == {"outcome": "selected", "optionId": "deny"}

    outcome, _ = select_permission_outcome(
        HERMES_OPTIONS,
        action="deny",
        scope="always",
    )
    assert outcome == {"outcome": "selected", "optionId": "deny_always"}

    # Fallback when allow_session is absent -> allow_always
    no_session = [o for o in HERMES_OPTIONS if o["optionId"] != "allow_session"]
    outcome, _ = select_permission_outcome(
        no_session,
        action="approve",
        scope="session",
    )
    assert outcome == {"outcome": "selected", "optionId": "allow_always"}

    # Fallback when allow_once is absent -> first allow*
    only_always = [{
        "optionId": "perm_allow",
        "name": "Permit",
        "kind": "allow_always",
    }]
    outcome, _ = select_permission_outcome(
        only_always,
        action="approve",
        scope="once",
    )
    assert outcome == {"outcome": "selected", "optionId": "perm_allow"}

    # Fallback when deny_always absent -> deny / reject_once
    no_deny_always = [
        o for o in HERMES_OPTIONS if o["optionId"] != "deny_always"
    ]
    outcome, _ = select_permission_outcome(
        no_deny_always,
        action="deny",
        scope="always",
    )
    assert outcome == {"outcome": "selected", "optionId": "deny"}

    # Empty options -> cancelled
    outcome, opt = select_permission_outcome([], action="approve", scope="once")
    assert outcome == {"outcome": "cancelled"}
    assert opt is None
    outcome, opt = select_permission_outcome([], action="deny", scope="once")
    assert outcome == {"outcome": "cancelled"}
    assert opt is None


def test_formatting_diff_new_file_command_truncation_and_fences():
    diff_tool = {
        "kind":
            "edit",
        "title":
            "write_file",
        "content": [{
            "type": "diff",
            "path": "src/new.py",
            "oldText": None,
            "newText": "print('```hi```')\n",
        }],
    }
    preview = format_tool_preview(diff_tool)
    assert preview.startswith("~~~~diff\n")
    assert "+++ b/src/new.py" in preview
    assert "+print('```hi```')" in preview
    summary = format_tool_summary(diff_tool)
    assert summary == "**[edit]** `write_file` (`src/new.py`)"

    # Large raw input truncation
    large_tool = {
        "kind": "execute",
        "title": "terminal",
        "rawInput": {
            "command": "echo " + ("x" * 500)
        },
    }
    preview_trunc = format_tool_preview(large_tool, max_chars=50)
    assert "truncated" in preview_trunc
    assert "more characters" in preview_trunc

    # Full card includes header, options, and instructions
    card = format_permission_card("1", "hermes", diff_tool, HERMES_OPTIONS, 300)
    assert "Permission Request #1" in card
    assert "`hermes`" in card
    assert "!approve 1 [once|session|always]" in card
    assert "!deny 1 [always]" in card
    assert "Timeout: 300s" in card


@pytest.mark.asyncio
async def test_auto_approve_and_deny_modes_do_not_post(tmp_path):
    _, api, _, _, broker_auto = _make_broker(
        tmp_path,
        permission_mode="auto_approve",
    )
    outcome = await broker_auto.handle_request(
        "acp_sid_1",
        1,
        {
            "options": HERMES_OPTIONS,
            "toolCall": {
                "title": "write_file"
            }
        },
    )
    assert outcome == {"outcome": "selected", "optionId": "allow_once"}
    api.create_post.assert_not_awaited()

    # deny mode selects reject_once when offered, falls back to cancelled
    _, api_deny, _, _, broker_deny = _make_broker(
        tmp_path,
        permission_mode="deny",
    )
    outcome_deny = await broker_deny.handle_request(
        "acp_sid_1",
        2,
        {
            "options": HERMES_OPTIONS,
            "toolCall": {
                "title": "terminal"
            }
        },
    )
    assert outcome_deny == {"outcome": "selected", "optionId": "deny"}
    api_deny.create_post.assert_not_awaited()

    outcome_fallback = await broker_deny.handle_request(
        "acp_sid_1",
        3,
        {
            "options": [{
                "optionId": "allow_once",
                "kind": "allow_once"
            }],
            "toolCall": {
                "title": "terminal"
            },
        },
    )
    assert outcome_fallback == {"outcome": "cancelled"}
    api_deny.create_post.assert_not_awaited()


@pytest.mark.asyncio
async def test_per_user_config_overrides_permission_mode(tmp_path):
    _, api, _, _, broker = _make_broker(
        tmp_path,
        permission_mode="prompt",
        user_env_text="PERMISSION_MODE=auto_approve\n",
    )
    outcome = await broker.handle_request(
        "acp_sid_1",
        1,
        {
            "options": HERMES_OPTIONS,
            "toolCall": {
                "title": "write_file"
            }
        },
    )
    assert outcome == {"outcome": "selected", "optionId": "allow_once"}
    api.create_post.assert_not_awaited()


@pytest.mark.asyncio
async def test_unmapped_session_cancels_without_posting(tmp_path):
    _, api, _, _, broker = _make_broker(tmp_path)
    outcome = await broker.handle_request(
        "unknown_sid",
        1,
        {
            "options": HERMES_OPTIONS,
            "toolCall": {
                "title": "write_file"
            }
        },
    )
    assert outcome == {"outcome": "cancelled"}
    api.create_post.assert_not_awaited()


@pytest.mark.asyncio
async def test_prompt_mode_command_resolution_and_compact_card_update(tmp_path):
    _, api, _, _, broker = _make_broker(tmp_path)
    # Reaction seeding failure must not abort prompt
    api.add_reaction = AsyncMock(side_effect=RuntimeError("no reaction perm"))

    task = asyncio.create_task(
        broker.handle_request(
            "acp_sid_1",
            10,
            {
                "options": HERMES_OPTIONS,
                "toolCall": {
                    "kind": "edit",
                    "title": "write_file",
                    "rawInput": {
                        "path": "src/app.py"
                    },
                },
            },
        ))
    await asyncio.sleep(0.02)

    assert broker.has_pending()
    assert api.add_reaction.await_count == 2

    reply = await broker.resolve_command(
        root_id="root_1",
        actor_username="alice",
        effective_user_id="alice_id",
        is_admin=False,
        action="approve",
        scope="session",
    )
    assert reply == ""
    outcome = await task
    assert outcome == {"outcome": "selected", "optionId": "allow_session"}
    assert not broker.has_pending()

    # Option B compact one-line resolved summary
    updated_msg = api.update_post.call_args[0][1]
    assert updated_msg == (
        "✅ **Approved** (`Allow for session`) by @alice — "
        "**[edit]** `write_file` (`src/app.py`) *(Request #1)*")


@pytest.mark.asyncio
async def test_prompt_mode_reaction_polling_auth_and_bot_filter(tmp_path):
    _, api, _, _, broker = _make_broker(tmp_path)
    task = asyncio.create_task(
        broker.handle_request(
            "acp_sid_1",
            11,
            {
                "options": HERMES_OPTIONS,
                "toolCall": {
                    "kind": "execute",
                    "title": "terminal",
                    "rawInput": {
                        "command": "rm -rf /tmp/build"
                    },
                },
            },
        ))
    await asyncio.sleep(0.02)

    # Bot's own seed reactions + unauthorized Bob reaction are ignored
    api.get_reactions = AsyncMock(return_value=[
        {
            "user_id": "bot_id",
            "emoji_name": "white_check_mark",
            "create_at": 1,
        },
        {
            "user_id": "bob_id",
            "emoji_name": "white_check_mark",
            "create_at": 2,
        },
    ])
    await broker.poll_reactions()
    await broker.poll_reactions()
    assert not task.done()
    assert broker.has_pending()

    # Owner Alice reacts with 'x' -> denies
    api.get_reactions = AsyncMock(return_value=[
        {
            "user_id": "bob_id",
            "emoji_name": "white_check_mark",
            "create_at": 2,
        },
        {
            "user_id": "alice_id",
            "emoji_name": "x",
            "create_at": 3,
        },
    ])
    await broker.poll_reactions()
    outcome = await task
    assert outcome == {"outcome": "selected", "optionId": "deny"}
    updated_msg = api.update_post.call_args[0][1]
    assert "❌ **Denied** by @alice" in updated_msg
    assert "rm -rf /tmp/build" in updated_msg


@pytest.mark.asyncio
async def test_command_auth_and_multi_request_disambiguation(tmp_path):
    _, api, _, _, broker = _make_broker(tmp_path)
    t1 = asyncio.create_task(
        broker.handle_request(
            "acp_sid_1",
            1,
            {
                "options": HERMES_OPTIONS,
                "toolCall": {
                    "title": "write_a"
                }
            },
        ))
    t2 = asyncio.create_task(
        broker.handle_request(
            "acp_sid_1",
            2,
            {
                "options": HERMES_OPTIONS,
                "toolCall": {
                    "title": "write_b"
                }
            },
        ))
    await asyncio.sleep(0.02)

    # Unauthorized non-admin Bob is rejected (both bare and explicit ID)
    err_bare = await broker.resolve_command(
        root_id="root_1",
        actor_username="bob",
        effective_user_id="bob_id",
        is_admin=False,
        action="approve",
    )
    assert "Only the session owner or an administrator" in err_bare
    err_id = await broker.resolve_command(
        root_id="root_1",
        actor_username="bob",
        effective_user_id="bob_id",
        is_admin=False,
        action="approve",
        request_id="1",
    )
    assert "Only the session owner or an administrator" in err_id

    # Multiple pending requests require explicit ID
    ambiguous = await broker.resolve_command(
        root_id="root_1",
        actor_username="alice",
        effective_user_id="alice_id",
        is_admin=False,
        action="approve",
    )
    assert "Multiple permission requests" in ambiguous
    assert "#1" in ambiguous and "#2" in ambiguous

    # Admin resolves #2 directly; owner resolves #1
    assert await broker.resolve_command(
        root_id="root_1",
        actor_username="admin",
        effective_user_id="admin_id",
        is_admin=True,
        action="deny",
        scope="always",
        request_id="2",
    ) == ""
    assert await broker.resolve_command(
        root_id="root_1",
        actor_username="alice",
        effective_user_id="alice_id",
        is_admin=False,
        action="approve",
        scope="once",
        request_id="1",
    ) == ""

    assert await t1 == {"outcome": "selected", "optionId": "allow_once"}
    assert await t2 == {"outcome": "selected", "optionId": "deny_always"}

    # Late command reports already resolved
    late = await broker.resolve_command(
        root_id="root_1",
        actor_username="alice",
        effective_user_id="alice_id",
        is_admin=False,
        action="approve",
        request_id="1",
    )
    assert "not pending" in late


@pytest.mark.asyncio
async def test_prompt_timeout_cancel_session_and_disconnect(tmp_path):
    # 1. Timeout
    _, api, _, _, broker = _make_broker(tmp_path, permission_timeout=0.05)
    outcome = await broker.handle_request(
        "acp_sid_1",
        1,
        {
            "options": HERMES_OPTIONS,
            "toolCall": {
                "title": "slow_op"
            }
        },
    )
    assert outcome == {"outcome": "cancelled"}
    assert "Timed out" in api.update_post.call_args[0][1]

    # 2. cancel_session (!stop / close)
    _, api2, _, _, broker2 = _make_broker(tmp_path)
    task = asyncio.create_task(
        broker2.handle_request(
            "acp_sid_1",
            2,
            {
                "options": HERMES_OPTIONS,
                "toolCall": {
                    "title": "stopped_op"
                }
            },
        ))
    await asyncio.sleep(0.02)
    cancelled = await broker2.cancel_session(
        "acp_sid_1",
        reason="Stopped by user",
    )
    assert cancelled == 1
    assert await task == {"outcome": "cancelled"}
    assert "Stopped by user" in api2.update_post.call_args[0][1]

    # 3. External task cancellation (agent crash / EOF)
    _, api3, _, _, broker3 = _make_broker(tmp_path)
    task3 = asyncio.create_task(
        broker3.handle_request(
            "acp_sid_1",
            3,
            {
                "options": HERMES_OPTIONS,
                "toolCall": {
                    "title": "crash_op"
                }
            },
        ))
    await asyncio.sleep(0.02)
    task3.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task3
    assert not broker3.has_pending()
    assert "agent disconnected" in api3.update_post.call_args[0][1]


@pytest.mark.asyncio
async def test_cancel_during_create_post_and_seed_reactions_cleans_up(tmp_path):
    # 1. Cancel while create_post() is in flight -> no leak, no update_post
    _, api1, _, _, broker1 = _make_broker(tmp_path)
    started_post = asyncio.Event()
    never = asyncio.Event()

    async def slow_create_post(*args, **kwargs):
        started_post.set()
        await never.wait()

    api1.create_post = AsyncMock(side_effect=slow_create_post)
    task1 = asyncio.create_task(
        broker1.handle_request(
            "acp_sid_1",
            101,
            {
                "options": HERMES_OPTIONS,
                "toolCall": {
                    "title": "cancel_in_create"
                }
            },
        ))
    await started_post.wait()
    assert broker1.has_pending()
    task1.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task1
    assert not broker1.has_pending()
    assert broker1._by_post_id == {}
    api1.update_post.assert_not_awaited()

    # 2. Cancel while _seed_reactions() is in flight -> cleans up & edits card
    _, api2, _, _, broker2 = _make_broker(tmp_path)
    started_seed = asyncio.Event()
    seeded = []

    async def slow_add_reaction(user_id, post_id, emoji):
        seeded.append(emoji)
        started_seed.set()
        await never.wait()

    api2.add_reaction = AsyncMock(side_effect=slow_add_reaction)
    task2 = asyncio.create_task(
        broker2.handle_request(
            "acp_sid_1",
            102,
            {
                "options": HERMES_OPTIONS,
                "toolCall": {
                    "title": "cancel_in_seed"
                }
            },
        ))
    await started_seed.wait()
    task2.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task2
    assert not broker2.has_pending()
    assert broker2._by_post_id == {}
    assert seeded == ["white_check_mark"]
    assert "agent disconnected" in api2.update_post.call_args[0][1]


@pytest.mark.asyncio
async def test_cancel_all_drains_with_timeout(tmp_path):
    _, api, _, _, broker = _make_broker(tmp_path)
    never = asyncio.Event()

    async def hung_update(*args, **kwargs):
        await never.wait()

    api.update_post = AsyncMock(side_effect=hung_update)
    task = asyncio.create_task(
        broker.handle_request(
            "acp_sid_1",
            201,
            {
                "options": HERMES_OPTIONS,
                "toolCall": {
                    "title": "hung_update_op"
                }
            },
        ))
    await asyncio.sleep(0.02)
    cancelled = await broker.cancel_all(
        reason="Bridge shutting down",
        drain_timeout=0.05,
    )
    assert cancelled == 1
    assert not broker.has_pending()
    assert not task.done()
    task.cancel()
    assert await task == {"outcome": "cancelled"}
