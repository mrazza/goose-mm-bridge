from typing import Optional, Tuple

from commands.models import AccessLevel
from commands.models import ChannelScope
from commands.models import CommandContext
from commands.models import CommandResult
from commands.models import CommandSpec

APPROVE_SCOPES = frozenset({"once", "session", "always"})
DENY_SCOPES = frozenset({"once", "always"})


def _parse_permission_args(
    args: Tuple[str, ...],
    valid_scopes: frozenset,
) -> Optional[Tuple[Optional[str], str]]:
    if not args:
        return None, "once"
    if len(args) == 1:
        token = args[0].strip()
        lowered = token.lower()
        if lowered in valid_scopes:
            return None, lowered
        req_id = token.lstrip("#")
        return (req_id, "once") if req_id else None
    if len(args) == 2:
        req_id = args[0].strip().lstrip("#")
        scope = args[1].strip().lower()
        if req_id and scope in valid_scopes:
            return req_id, scope
        return None
    return None


async def _handle_permission_action(
    ctx: CommandContext,
    *,
    action: str,
    valid_scopes: frozenset,
    usage: str,
) -> CommandResult:
    if ctx.permission_broker is None:
        return CommandResult("ℹ️ *Permission handling is not enabled.*")

    parsed = _parse_permission_args(ctx.invocation.args, valid_scopes)
    if parsed is None:
        return CommandResult(f"⚠️ Usage: `{usage}`")

    request_id, scope = parsed
    reply = await ctx.permission_broker.resolve_command(
        root_id=ctx.root_id,
        actor_username=ctx.actor.username,
        effective_user_id=ctx.effective.user_id,
        is_admin=ctx.actor.is_admin,
        action=action,
        scope=scope,
        request_id=request_id,
    )
    if reply:
        return CommandResult(reply)
    return CommandResult()


async def handle_approve(ctx: CommandContext) -> CommandResult:
    """Approves a pending tool permission request in the current thread."""
    return await _handle_permission_action(
        ctx,
        action="approve",
        valid_scopes=APPROVE_SCOPES,
        usage="!approve [id] [once|session|always]",
    )


async def handle_deny(ctx: CommandContext) -> CommandResult:
    """Denies a pending tool permission request in the current thread."""
    return await _handle_permission_action(
        ctx,
        action="deny",
        valid_scopes=DENY_SCOPES,
        usage="!deny [id] [always]",
    )


PERMISSION_COMMAND_SPECS = (
    CommandSpec(
        name="approve",
        handler=handle_approve,
        usage="!approve [id] [once|session|always]",
        description="Approve a pending tool permission request in this thread",
        access=AccessLevel.APPROVED,
        scope=ChannelScope.THREAD_OR_MENTION,
        resolves_impersonation=True,
    ),
    CommandSpec(
        name="deny",
        handler=handle_deny,
        usage="!deny [id] [always]",
        description="Deny a pending tool permission request in this thread",
        access=AccessLevel.APPROVED,
        scope=ChannelScope.THREAD_OR_MENTION,
        resolves_impersonation=True,
    ),
)
