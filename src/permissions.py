import asyncio
from dataclasses import dataclass
from dataclasses import field
import difflib
import json
import time
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from logging_config import get_logger

logger = get_logger(__name__)

MAX_PREVIEW_CHARS = 3500
MAX_SUMMARY_CMD_CHARS = 120
APPROVE_EMOJIS = frozenset({"white_check_mark", "+1", "thumbsup"})
DENY_EMOJIS = frozenset({"x", "-1", "thumbsdown"})
SEED_EMOJIS = ("white_check_mark", "x")
CANCELLED_OUTCOME: Dict[str, str] = {"outcome": "cancelled"}


def _opt_id(opt: Dict[str, Any]) -> str:
    return str(opt.get("optionId") or "").strip().lower()


def _opt_kind(opt: Dict[str, Any]) -> str:
    return str(opt.get("kind") or "").strip().lower()


def _pick_first(
    options: List[Dict[str, Any]],
    predicate: Callable[[Dict[str, Any]], bool],
) -> Optional[Dict[str, Any]]:
    for opt in options:
        if not opt.get("optionId"):
            continue
        if predicate(opt):
            return opt
    return None


def _is_allow_option(opt: Dict[str, Any]) -> bool:
    return (_opt_kind(opt).startswith("allow") or "allow" in _opt_id(opt))


def _is_reject_option(opt: Dict[str, Any]) -> bool:
    oid = _opt_id(opt)
    return (_opt_kind(opt).startswith("reject") or "reject" in oid or
            "deny" in oid)


def _select_approve_option(
    options: List[Dict[str, Any]],
    scope: str,
) -> Optional[Dict[str, Any]]:
    if scope == "session":
        checks = (
            lambda o: _opt_id(o) == "allow_session",
            lambda o: "session" in _opt_id(o) and _is_allow_option(o),
            lambda o: _opt_id(o) == "allow_always" or _opt_kind(
                o) == "allow_always",
            lambda o: _opt_id(o) == "allow_once" or _opt_kind(o) ==
            "allow_once",
            lambda o: _opt_kind(o).startswith("allow"),
            _is_allow_option,
        )
    elif scope == "always":
        checks = (
            lambda o: _opt_id(o) == "allow_always",
            lambda o: _opt_kind(o) == "allow_always" and _opt_id(
                o) != "allow_session",
            lambda o: _opt_id(o) == "allow_session" or _opt_kind(
                o) == "allow_always",
            lambda o: _opt_id(o) == "allow_once" or _opt_kind(o) ==
            "allow_once",
            lambda o: _opt_kind(o).startswith("allow"),
            _is_allow_option,
        )
    else:
        checks = (
            lambda o: _opt_id(o) == "allow_once" or _opt_kind(o) ==
            "allow_once",
            lambda o: _opt_kind(o).startswith("allow"),
            _is_allow_option,
        )

    for pred in checks:
        chosen = _pick_first(options, pred)
        if chosen is not None:
            return chosen
    return None


def _select_deny_option(
    options: List[Dict[str, Any]],
    scope: str,
) -> Optional[Dict[str, Any]]:
    if scope == "always":
        checks = (
            lambda o: _opt_kind(o) == "reject_always" or _opt_id(o) in
            ("deny_always", "reject_always"),
            lambda o: _opt_kind(o) == "reject_once" or _opt_id(o) in
            ("deny", "reject_once", "reject"),
            lambda o: _opt_kind(o).startswith("reject"),
            _is_reject_option,
        )
    else:
        checks = (
            lambda o: _opt_kind(o) == "reject_once" or _opt_id(o) in
            ("deny", "reject_once", "reject"),
            lambda o: _opt_kind(o).startswith("reject"),
            _is_reject_option,
        )

    for pred in checks:
        chosen = _pick_first(options, pred)
        if chosen is not None:
            return chosen
    return None


def select_permission_outcome(
    options: List[Dict[str, Any]],
    *,
    action: str,
    scope: str = "once",
) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    """Maps a user action and scope to an ACP permission outcome dict."""
    valid_options = [o for o in options if isinstance(o, dict)]
    if action == "approve":
        chosen = _select_approve_option(valid_options, scope)
    elif action == "deny":
        chosen = _select_deny_option(valid_options, scope)
    else:
        chosen = None

    if chosen is None:
        return dict(CANCELLED_OUTCOME), None
    return {
        "outcome": "selected",
        "optionId": chosen["optionId"],
    }, chosen


def _truncate_text(text: str, limit: int = MAX_PREVIEW_CHARS) -> str:
    if len(text) <= limit:
        return text
    extra = len(text) - limit
    return f"{text[:limit]}\n... (truncated, {extra} more characters)"


def _fenced_block(content: str, lang: str = "") -> str:
    fence = "~~~~" if "```" in content else "```"
    return f"{fence}{lang}\n{content}\n{fence}"


def _extract_command_text(tool_call: Dict[str, Any]) -> Optional[str]:
    raw_input = tool_call.get("rawInput")
    if isinstance(raw_input, dict):
        for key in ("command", "cmd"):
            val = raw_input.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    return None


def _extract_target_path(tool_call: Dict[str, Any]) -> Optional[str]:
    content = tool_call.get("content")
    if isinstance(content, list):
        for item in content:
            if isinstance(item, dict) and item.get("type") == "diff":
                path = item.get("path")
                if path:
                    return str(path)
    locations = tool_call.get("locations")
    if isinstance(locations, list):
        for loc in locations:
            if isinstance(loc, dict) and loc.get("path"):
                return str(loc["path"])
    raw_input = tool_call.get("rawInput")
    if isinstance(raw_input, dict):
        for key in ("path", "file_path", "filename", "file"):
            val = raw_input.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    return None


def format_tool_summary(tool_call: Dict[str, Any]) -> str:
    """Formats a compact single-line summary of a tool permission request."""
    kind = str(tool_call.get("kind") or "").strip()
    title = str(tool_call.get("title") or "tool").strip()
    prefix = f"**[{kind}]** " if kind else ""

    cmd = _extract_command_text(tool_call)
    if cmd:
        short_cmd = (cmd if len(cmd) <= MAX_SUMMARY_CMD_CHARS else
                     f"{cmd[:MAX_SUMMARY_CMD_CHARS]}...")
        short_cmd = short_cmd.replace("\n", " ")
        if title and title != cmd:
            return f"{prefix}`{title}`: `{short_cmd}`"
        return f"{prefix}`{short_cmd}`"

    path = _extract_target_path(tool_call)
    if path and path not in title:
        return f"{prefix}`{title}` (`{path}`)"
    return f"{prefix}`{title}`"


def _render_diff_block(item: Dict[str, Any]) -> str:
    path = str(item.get("path") or "file")
    old_text = item.get("oldText")
    new_text = item.get("newText")
    old_lines = (old_text or "").splitlines()
    new_lines = (new_text or "").splitlines()
    diff_lines = list(
        difflib.unified_diff(
            old_lines,
            new_lines,
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
            lineterm="",
        ))
    if not diff_lines:
        return f"*(no diff changes for `{path}`)*"
    return "\n".join(diff_lines)


def format_tool_preview(
    tool_call: Dict[str, Any],
    max_chars: int = MAX_PREVIEW_CHARS,
) -> str:
    """Formats a bounded diff, content, or raw input preview for a request."""
    content = tool_call.get("content")
    if isinstance(content, list) and content:
        diff_chunks = [
            _render_diff_block(item)
            for item in content
            if isinstance(item, dict) and item.get("type") == "diff"
        ]
        if diff_chunks:
            combined = _truncate_text("\n\n".join(diff_chunks), max_chars)
            return _fenced_block(combined, lang="diff")

        text_chunks: List[str] = []
        for item in content:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "content":
                inner = item.get("content")
                if isinstance(inner, dict) and inner.get("type") == "text":
                    text_chunks.append(str(inner.get("text") or ""))
            elif item.get("type") == "text" and item.get("text") is not None:
                text_chunks.append(str(item["text"]))
        if text_chunks:
            combined = _truncate_text("\n".join(text_chunks), max_chars)
            return _fenced_block(combined)

    cmd = _extract_command_text(tool_call)
    if cmd:
        return _fenced_block(_truncate_text(cmd, max_chars), lang="bash")

    raw_input = tool_call.get("rawInput")
    if raw_input is not None and raw_input != {}:
        if isinstance(raw_input, str):
            rendered = raw_input
            lang = ""
        else:
            rendered = json.dumps(raw_input, indent=2, default=str)
            lang = "json"
        return _fenced_block(_truncate_text(rendered, max_chars), lang=lang)

    return ""


def format_permission_card(
    request_id: str,
    agent_name: Optional[str],
    tool_call: Dict[str, Any],
    options: List[Dict[str, Any]],
    timeout: int,
) -> str:
    """Formats the interactive Mattermost approval card for a request."""
    agent_label = f" (`{agent_name}`)" if agent_name else ""
    summary = format_tool_summary(tool_call)
    lines = [
        f"🔐 **Permission Request #{request_id}**{agent_label}",
        summary,
    ]
    preview = format_tool_preview(tool_call)
    if preview:
        lines.extend(["", preview])

    valid_names = [
        str(o.get("name") or o.get("optionId"))
        for o in options
        if isinstance(o, dict) and (o.get("name") or o.get("optionId"))
    ]
    if valid_names:
        options_str = ", ".join(f"`{name}`" for name in valid_names)
        lines.extend(["", f"Options: {options_str}"])

    lines.extend([
        "",
        f"*React ✅ to approve or ❌ to deny, or reply "
        f"`!approve {request_id} [once|session|always]` / "
        f"`!deny {request_id} [always]`. (Timeout: {timeout}s)*",
    ])
    return "\n".join(lines)


@dataclass
class PendingPermission:
    """Tracks an in-flight ACP permission prompt awaiting user resolution."""

    request_id: str
    rpc_id: Any
    acp_session_id: str
    session_key: str
    channel_id: str
    root_id: str
    owner_user_id: str
    agent_name: Optional[str]
    options: List[Dict[str, Any]]
    tool_call: Dict[str, Any]
    summary: str
    timeout: int
    future: asyncio.Future
    created_at: float
    expires_at: float
    prompt_post_id: Optional[str] = None
    resolution_status: Optional[str] = None
    resolution_detail: Optional[str] = None
    resolved_by: Optional[str] = None
    ignored_reactions: Set[Tuple[str, str]] = field(default_factory=set)


def format_resolved_card(
    pending: PendingPermission,
    status: str,
    detail: Optional[str] = None,
    actor_name: Optional[str] = None,
) -> str:
    """Formats the compact one-line summary replacing a resolved card."""
    req_tag = f"*(Request #{pending.request_id})*"
    if status == "approved":
        detail_part = f" (`{detail}`)" if detail else ""
        actor_part = f" by @{actor_name}" if actor_name else ""
        return (f"✅ **Approved**{detail_part}{actor_part} — "
                f"{pending.summary} {req_tag}")
    if status == "denied":
        actor_part = f" by @{actor_name}" if actor_name else ""
        return f"❌ **Denied**{actor_part} — {pending.summary} {req_tag}"
    if status == "timed_out":
        return (f"⏱️ **Timed out** after {pending.timeout}s (cancelled) — "
                f"{pending.summary} {req_tag}")
    reason = f" ({detail})" if detail else ""
    return f"🛑 **Cancelled**{reason} — {pending.summary} {req_tag}"


class PermissionBroker:
    """Manages pending ACP permission requests, auth, and Mattermost UI."""

    def __init__(
        self,
        *,
        config: Any,
        api: Any,
        user_store: Any,
        sessions: Optional[Any] = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.config = config
        self.api = api
        self.user_store = user_store
        self.sessions = sessions
        self._clock = clock
        self._next_id = 1
        self._pending: Dict[str, PendingPermission] = {}
        self._by_post_id: Dict[str, PendingPermission] = {}
        self._active_handlers: Set[asyncio.Task] = set()
        self.bot_id: Optional[str] = None

    def set_bot_id(self, bot_id: Optional[str]) -> None:
        """Sets the bot's Mattermost user ID for reaction seeding/filtering."""
        self.bot_id = bot_id

    def set_sessions(self, sessions: Any) -> None:
        """Binds the SessionManager used to route ACP session IDs."""
        self.sessions = sessions

    def has_pending(self) -> bool:
        """Returns True if any permission request is awaiting user input."""
        return bool(self._pending)

    def get_pending_for_thread(
        self,
        root_id: str,
        owner_user_id: Optional[str] = None,
    ) -> List[PendingPermission]:
        """Returns pending requests for a thread, optionally scoped by owner."""
        results = [
            p for p in self._pending.values()
            if p.root_id == root_id and not p.future.done() and
            (owner_user_id is None or p.owner_user_id == owner_user_id)
        ]
        results.sort(key=lambda p: p.created_at)
        return results

    def _remove_pending(self, pending: PendingPermission) -> None:
        self._pending.pop(pending.request_id, None)
        if pending.prompt_post_id:
            if self._by_post_id.get(pending.prompt_post_id) is pending:
                self._by_post_id.pop(pending.prompt_post_id, None)

    def _resolve(
        self,
        pending: PendingPermission,
        *,
        outcome: Dict[str, Any],
        status: str,
        detail: Optional[str] = None,
        actor_name: Optional[str] = None,
    ) -> bool:
        if pending.future.done():
            return False
        pending.resolution_status = status
        pending.resolution_detail = detail
        pending.resolved_by = actor_name
        pending.future.set_result(outcome)
        return True

    async def _seed_reactions(
        self,
        post_id: str,
        pending: PendingPermission,
    ) -> None:
        if not self.bot_id or not hasattr(self.api, "add_reaction"):
            return
        for emoji in SEED_EMOJIS:
            if pending.future.done():
                break
            try:
                await self.api.add_reaction(self.bot_id, post_id, emoji)
            except Exception as err:  # pylint: disable=broad-exception-caught
                logger.warning(
                    "Failed to seed reaction '%s' on post %s: %s",
                    emoji,
                    post_id,
                    err,
                )

    async def _update_resolved_post(
        self,
        pending: PendingPermission,
        *,
        shield: bool = False,
    ) -> None:
        if not pending.prompt_post_id:
            return
        status = pending.resolution_status or "cancelled"
        summary_msg = format_resolved_card(
            pending,
            status=status,
            detail=pending.resolution_detail,
            actor_name=pending.resolved_by,
        )
        try:
            coro = self.api.update_post(pending.prompt_post_id, summary_msg)
            if shield:
                await asyncio.shield(coro)
            else:
                await coro
        except (Exception, asyncio.CancelledError) as err:  # pylint: disable=broad-exception-caught
            logger.warning(
                "Failed to update permission post %s: %s",
                pending.prompt_post_id,
                err,
            )

    async def handle_request(
        self,
        acp_session_id: str,
        rpc_id: Any,
        params: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Handles an incoming ACP session/request_permission RPC request."""
        session = (self.sessions.find_by_acp_session_id(acp_session_id)
                   if self.sessions is not None else None)
        if session is None or not session.channel_id:
            logger.warning(
                "No mapped Mattermost session for ACP session '%s'; "
                "cancelling permission request (rpc_id=%s)",
                acp_session_id,
                rpc_id,
            )
            return dict(CANCELLED_OUTCOME)

        user_config = self.user_store.get_user_config(session.linux_user)
        mode = getattr(user_config, "permission_mode", "prompt")
        timeout = getattr(user_config, "permission_timeout", 300)

        options = params.get("options") or []
        tool_call = params.get("toolCall") or {}

        if mode == "auto_approve":
            outcome, _ = select_permission_outcome(
                options,
                action="approve",
                scope="once",
            )
            return outcome

        if mode == "deny":
            outcome, _ = select_permission_outcome(
                options,
                action="deny",
                scope="once",
            )
            return outcome

        request_id = str(self._next_id)
        self._next_id += 1
        now = self._clock()
        future = asyncio.get_running_loop().create_future()
        pending = PendingPermission(
            request_id=request_id,
            rpc_id=rpc_id,
            acp_session_id=acp_session_id,
            session_key=session.session_key,
            channel_id=session.channel_id,
            root_id=session.root_id,
            owner_user_id=session.user_id,
            agent_name=session.agent_name,
            options=list(options),
            tool_call=dict(tool_call),
            summary=format_tool_summary(tool_call),
            timeout=timeout,
            future=future,
            created_at=now,
            expires_at=now + timeout,
        )
        current_task = asyncio.current_task()
        if current_task is not None:
            self._active_handlers.add(current_task)
        self._pending[request_id] = pending

        card_text = format_permission_card(
            request_id,
            session.agent_name,
            tool_call,
            options,
            timeout,
        )
        cancelled_externally = False
        outcome: Dict[str, Any] = dict(CANCELLED_OUTCOME)
        try:
            try:
                post = await self.api.create_post(
                    session.channel_id,
                    card_text,
                    root_id=session.root_id,
                )
            except Exception as err:  # pylint: disable=broad-exception-caught
                logger.error("Failed to post permission card #%s: %s",
                             request_id, err)
                post = None

            if not post or not post.get("id"):
                if post is not None:
                    logger.warning(
                        "Empty post response for permission card #%s; "
                        "cancelling",
                        request_id,
                    )
            else:
                pending.prompt_post_id = post["id"]
                self._by_post_id[post["id"]] = pending
                if not pending.future.done():
                    await self._seed_reactions(post["id"], pending)

                outcome = await asyncio.wait_for(
                    asyncio.shield(pending.future),
                    timeout=timeout,
                )
        except asyncio.TimeoutError:
            self._resolve(
                pending,
                outcome=dict(CANCELLED_OUTCOME),
                status="timed_out",
                detail=f"after {timeout}s",
            )
            outcome = pending.future.result()
        except asyncio.CancelledError:
            cancelled_externally = True
            self._resolve(
                pending,
                outcome=dict(CANCELLED_OUTCOME),
                status="cancelled",
                detail="agent disconnected",
            )
            raise
        finally:
            self._remove_pending(pending)
            await self._update_resolved_post(
                pending,
                shield=cancelled_externally,
            )
            if current_task is not None:
                self._active_handlers.discard(current_task)

        return outcome

    def _locate_command_target(
        self,
        *,
        root_id: str,
        effective_user_id: str,
        is_admin: bool,
        action: str,
        request_id: Optional[str],
    ) -> Tuple[Optional[PendingPermission], str]:
        if request_id is not None:
            pending = self._pending.get(request_id)
            error = ""
            if pending is None:
                error = (f"ℹ️ Permission request `#{request_id}` is not "
                         "pending (already resolved or unknown).")
            elif pending.root_id != root_id and not is_admin:
                error = "⚠️ That permission request belongs to another thread."
            elif effective_user_id != pending.owner_user_id and not is_admin:
                error = ("⚠️ Only the session owner or an administrator can "
                         "approve or deny this request.")
            return (None, error) if error else (pending, "")

        own = self.get_pending_for_thread(
            root_id,
            owner_user_id=effective_user_id,
        )
        candidates = (own if own else (
            self.get_pending_for_thread(root_id) if is_admin else []))
        if not candidates:
            if not is_admin and self.get_pending_for_thread(root_id):
                return None, (
                    "⚠️ Only the session owner or an administrator can "
                    "approve or deny this request.")
            return None, "ℹ️ No pending permission requests in this thread."

        if len(candidates) > 1:
            items = "\n".join(
                f"- `#{p.request_id}` — {p.summary}" for p in candidates)
            return None, (
                f"ℹ️ Multiple permission requests are pending in this "
                f"thread. Specify an ID with `!{action} <id>`:\n"
                f"{items}")
        return candidates[0], ""

    async def resolve_command(
        self,
        *,
        root_id: str,
        actor_username: str,
        effective_user_id: str,
        is_admin: bool,
        action: str,
        scope: str = "once",
        request_id: Optional[str] = None,
    ) -> str:
        """Resolves a pending permission request from !approve/!deny."""
        pending, error = self._locate_command_target(
            root_id=root_id,
            effective_user_id=effective_user_id,
            is_admin=is_admin,
            action=action,
            request_id=request_id,
        )
        if pending is None:
            return error

        outcome, chosen = select_permission_outcome(
            pending.options,
            action=action,
            scope=scope,
        )
        label = (str(chosen.get("name") or chosen.get("optionId"))
                 if chosen else scope)
        if action == "approve" and outcome.get("outcome") == "selected":
            status = "approved"
        elif action == "deny":
            status = "denied"
        else:
            status = "cancelled"

        resolved = self._resolve(
            pending,
            outcome=outcome,
            status=status,
            detail=label,
            actor_name=actor_username,
        )
        if not resolved:
            return (f"ℹ️ Permission request `#{pending.request_id}` was "
                    "already resolved.")
        return ""

    async def poll_reactions(self) -> None:
        """Polls reactions for pending approval posts; no-op when empty."""
        if not self._by_post_id:
            return

        for post_id, pending in list(self._by_post_id.items()):
            if pending.future.done():
                continue
            try:
                reactions = await self.api.get_reactions(post_id)
            except Exception as err:  # pylint: disable=broad-exception-caught
                logger.warning(
                    "Failed to fetch reactions for post %s: %s",
                    post_id,
                    err,
                )
                continue
            if not reactions:
                continue

            filtered = [
                r for r in reactions
                if isinstance(r, dict) and r.get("user_id") != self.bot_id
            ]
            filtered.sort(key=lambda r: r.get("create_at", 0))

            for reaction in filtered:
                emoji = str(reaction.get("emoji_name") or "").strip().lower()
                if emoji in APPROVE_EMOJIS:
                    action = "approve"
                elif emoji in DENY_EMOJIS:
                    action = "deny"
                else:
                    continue

                reactor_id = str(reaction.get("user_id") or "")
                authorized = (reactor_id == pending.owner_user_id or
                              await self.user_store.is_admin(reactor_id))
                if not authorized:
                    key = (reactor_id, emoji)
                    if key not in pending.ignored_reactions:
                        pending.ignored_reactions.add(key)
                        logger.warning(
                            "Ignoring unauthorized reaction '%s' from %s on "
                            "permission #%s",
                            emoji,
                            reactor_id,
                            pending.request_id,
                        )
                    continue

                username = await self.user_store.get_username(reactor_id)
                outcome, chosen = select_permission_outcome(
                    pending.options,
                    action=action,
                    scope="once",
                )
                label = (str(chosen.get("name") or chosen.get("optionId"))
                         if chosen else None)
                if (action == "approve" and
                        outcome.get("outcome") == "selected"):
                    status = "approved"
                elif action == "deny":
                    status = "denied"
                else:
                    status = "cancelled"

                self._resolve(
                    pending,
                    outcome=outcome,
                    status=status,
                    detail=label,
                    actor_name=username,
                )
                break

    async def cancel_session(
        self,
        acp_session_id: str,
        reason: str = "cancelled",
    ) -> int:
        """Cancels all pending permission requests for an ACP session."""
        count = 0
        for pending in list(self._pending.values()):
            if pending.acp_session_id == acp_session_id:
                if self._resolve(
                        pending,
                        outcome=dict(CANCELLED_OUTCOME),
                        status="cancelled",
                        detail=reason,
                ):
                    count += 1
        return count

    async def cancel_all(
        self,
        reason: str = "Bridge shutting down",
        drain_timeout: float = 2.0,
    ) -> int:
        """Cancels all pending permissions and briefly drains handlers."""
        current = asyncio.current_task()
        handlers = [
            t for t in self._active_handlers
            if t is not current and not t.done()
        ]
        count = 0
        for pending in list(self._pending.values()):
            if self._resolve(
                    pending,
                    outcome=dict(CANCELLED_OUTCOME),
                    status="cancelled",
                    detail=reason,
            ):
                count += 1
        if handlers and drain_timeout > 0:
            await asyncio.wait(handlers, timeout=drain_timeout)
        return count
