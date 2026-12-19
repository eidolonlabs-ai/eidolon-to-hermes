#!/usr/bin/env python3
"""Convert an Eidolon companion export into a folder for Hermes Agent.

    python eidolon_to_hermes.py companion_export.json --out ./hermes-companion [--transcripts] [--force]

Standard library only. Reads one export file and writes one folder; it never
opens a Hermes home, the network or a model. The same input always produces
the same output. See IMPORT.md in the output folder for the Hermes steps.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

# Hermes built-in memory defaults (memory.user_char_limit / memory.memory_char_limit).
USER_LIMIT = 1375
MEMORY_LIMIT = 2200
# Fill each file to three quarters only. Hermes refuses a save that would go over the limit, so a file
# packed to the brim would stop the agent saving anything new until it deleted an imported entry.
USER_FILL = USER_LIMIT * 3 // 4
MEMORY_FILL = MEMORY_LIMIT * 3 // 4
# Hermes joins memory entries with this (tools/memory_tool_store.py ENTRY_DELIMITER).
ENTRY_DELIMITER = "\n§\n"
ARCHIVE_NOTE = (
    "My Eidolon archive is in the eidolon/ folder of my Hermes home: all facts, my journal, my own goals for our "
    "relationship, my insights. I read it with file tools."
)
# Added only when the export has an overview (top_of_mind_journal); not every companion has one.
OVERVIEW_HINT = " Start with eidolon/overview.md, my summary of the user."
# Facts the companion established about itself may take up to this share of MEMORY.md before other facts.
# The export guide ranks facts about the user and the relationship above them, so they must not crowd those out.
SELF_FACT_SHARE = 3

# Hermes session import limits, with headroom under the real ones
# (500 sessions, 10,000 messages per session, 50,000 messages, 5 MB per session, 25 MB in all).
MAX_SESSIONS_PER_FILE = 500
MAX_MESSAGES_PER_SESSION = 10_000
MAX_MESSAGES_PER_FILE = 50_000
SESSION_BYTE_BUDGET = 4_000_000
FILE_BYTE_BUDGET = 20_000_000
MAX_MESSAGE_CHARS = 500_000
TITLE_MAX = 80

_ROLE_MAP = {"user": "user", "assistant": "assistant", "character": "assistant", "companion": "assistant"}
_ASSISTANT_FIRST_STUB = "(imported conversation begins with an assistant reply)"
_EMPTY_SECTION = "Nothing was exported for this section."

# Hermes refuses these as agent names (hermes_cli/profiles.py _RESERVED_NAMES, _HERMES_SUBCOMMANDS).
_REFUSED_AGENT_NAMES = frozenset({
    "hermes", "default", "test", "tmp", "root", "sudo",
    "chat", "model", "gateway", "setup", "whatsapp", "login", "logout", "status", "cron", "doctor", "dump",
    "config", "pairing", "skills", "tools", "mcp", "connectors", "sessions", "insights", "version", "update",
    "uninstall", "profile", "plugins", "acp",
})
# Hermes cuts the middle out of a SOUL.md longer than this (agent/prompt_builder.py).
SOUL_SOFT_LIMIT = 20_000


# Two routes into Hermes's own session import, both checked on 2026-12-18:
# - the loader below, run against a fresh agent in the official Docker image (30 sessions imported);
# - the "Import sessions" button on the Sessions page of `hermes dashboard` (read in source, not clicked).
# `hermes serve` is headless and `hermes webapp` has no import button.
LOADER = '''"""Import Eidolon chat files into Hermes through the running Hermes gateway.

This makes the same call `hermes sessions import` makes. Run it with the Python that Hermes runs on,
as the user that runs Hermes, with HERMES_HOME set to the agent's home. See IMPORT.md.

    python import_sessions.py sessions/sessions-001.jsonl [more files...]
"""
import json
import sys
import uuid
from pathlib import Path

from hermes_cli.gateway_session_store import session_store

for name in sys.argv[1:]:
    rows = [json.loads(line) for line in Path(name).read_text(encoding="utf-8").splitlines() if line.strip()]
    if not rows:
        continue
    try:
        receipt = session_store().call(
            "session.mutate", session_id=rows[0]["id"], request_id=uuid.uuid4().hex, expected_revision=0,
            operation="import", payload={"sessions": rows})
    except ValueError as exc:
        # Hermes refuses a file whose first chat it already holds: the file went in on an earlier run.
        if str(exc) != "revision_conflict":
            raise
        print(f"{name}: already imported, nothing changed")
        continue
    print(f"{name}: {receipt.get('imported', 0)} imported, {receipt.get('skipped', 0)} already there")
'''


def _chat_import_step(slug: str) -> str:
    return (
        "There are two ways.\n\n"
        "   **With the loader (Hermes's gateway must be running).** Run `import_sessions.py` with the Python "
        "that Hermes runs on, as the user that runs Hermes, with `HERMES_HOME` set to the agent's home. In the "
        "official Docker image, after copying `import_sessions.py` and the `sessions/` folder into the data "
        "folder (running it again on the same file changes nothing and says so):\n\n"
        "   ```bash\n"
        f"   docker exec -u hermes -e HERMES_HOME=/opt/data/profiles/{slug} -w /opt/hermes <container> \\\n"
        "     /opt/hermes/.venv/bin/python /opt/data/import_sessions.py /opt/data/sessions/sessions-001.jsonl\n"
        "   ```\n\n"
        f"   **With the dashboard.** Open it for this agent (`hermes -p {slug} dashboard`; it prints a notice "
        "that the dashboard is being replaced, which is fine), go to the Sessions page, click **Import "
        "sessions** and pick a file from `sessions/`. Do this once per file.")


# ---- small helpers -----------------------------------------------------------------------

def _epoch(value: Any) -> Optional[float]:
    """ISO-8601 text to Unix seconds; a time with no zone is read as UTC."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def _day(value: Any) -> str:
    stamp = _epoch(value)
    return datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y-%m-%d") if stamp is not None else "undated"


def _minute(stamp: Optional[float]) -> str:
    return datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y-%m-%d %H:%M UTC") if stamp is not None else "undated"


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _rows(value: Any) -> list[dict[str, Any]]:
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _section(export: dict[str, Any], key: str) -> dict[str, Any]:
    value = export.get(key)
    return value if isinstance(value, dict) else {}


def _number(value: Any) -> float:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0


def _slug(value: Any, default: str, limit: int = 40) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", _text(value).lower()).strip("-")[:limit].strip("-")
    return slug or default


def _agent_slug(name: Any) -> str:
    """A Hermes agent name for the companion that ``hermes profile create`` accepts."""
    slug = _slug(name, "companion")
    return f"{slug}-companion" if slug in _REFUSED_AGENT_NAMES else slug


def _json_bytes(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False).encode("utf-8"))


# ---- Task 1: personality and memory files ------------------------------------------------

def _is_current(fact: dict[str, Any]) -> bool:
    """The export guide's current-fact test: not replaced, not ended, not historical or disputed."""
    return (fact.get("claim_status") in (None, "current") and not fact.get("superseded_by")
            and not fact.get("resolved_at"))


def _fact_rank(fact: dict[str, Any]) -> int:
    """Names first, then facts the user stated or corrected, then everything else."""
    if fact.get("predicate") == "HAS_NAME":
        return 0
    return 1 if fact.get("evidence_status") == "user_corrected" else 2


def _said_at(fact: dict[str, Any]) -> Optional[float]:
    """When it was said; ``created_at`` is only when Eidolon saved the record."""
    return _epoch(fact.get("asserted_at")) or _epoch(fact.get("created_at"))


def current_facts(export: dict[str, Any]) -> list[dict[str, Any]]:
    """Facts still in force: names and user-confirmed facts first, then by importance, newest, id."""
    facts = [fact for fact in _rows(_section(export, "memories").get("facts"))
             if _text(fact.get("fact")) and _is_current(fact)]
    facts.sort(key=lambda f: str(f.get("id") or ""))
    facts.sort(key=lambda f: _said_at(f) or 0.0, reverse=True)
    facts.sort(key=lambda f: _number(f.get("importance")), reverse=True)
    facts.sort(key=_fact_rank)
    return facts


def _scope(fact: dict[str, Any]) -> str:
    """``user`` (the human and their life), ``shared`` (the relationship) or ``character`` (the companion)."""
    scope = fact.get("scope")
    return scope if scope in ("shared", "character") else "user"


def companion_self_facts(export: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Facts the companion holds about itself: ``(established, mentioned in passing)``.

    ``character_fact_candidates`` holds both. ``active`` entries are established; ``candidate`` entries are
    passing remarks; replaced entries are left out.
    """
    established: list[str] = []
    passing: list[str] = []
    for row in _rows(export.get("character_fact_candidates")):
        if row.get("superseded_by"):
            continue
        pair = ": ".join(filter(None, [_text(row.get("predicate")), _text(row.get("object_value"))]))
        text = _text(row.get("fact")) or pair
        if text and row.get("status") == "active":
            established.append(text)
        elif text and row.get("status") == "candidate":
            passing.append(text)
    return established, passing


def _pack(texts: list[str], limit: int, delimiter: str) -> list[int]:
    """Indexes of the entries that fit, in order. One that does not fit is skipped, never cut."""
    used: list[int] = []
    size = 0
    for index, text in enumerate(texts):
        cost = len(text) + (len(delimiter) if used else 0)
        if text and size + cost <= limit:
            used.append(index)
            size += cost
    return used


def pack_entries(texts: list[str], limit: int, delimiter: str) -> tuple[str, int]:
    used = _pack(texts, limit, delimiter)
    return delimiter.join(texts[i] for i in used), len(used)


def _take(texts: list[str], room: int) -> tuple[list[int], int]:
    """Indexes of the whole entries that fit in ``room``, and what they cost with their delimiters."""
    used: list[int] = []
    cost = 0
    for index, text in enumerate(texts):
        price = len(text) + len(ENTRY_DELIMITER)
        if text and cost + price <= room:
            used.append(index)
            cost += price
    return used, cost


def build_memory_files(export: dict[str, Any]) -> tuple[str, str, dict[str, int]]:
    """``(USER.md, MEMORY.md, stats)``, each filled to three quarters of its Hermes default limit.

    USER.md is Hermes's profile of the user, so only facts about the user go there. MEMORY.md holds the
    archive note, then facts about the relationship and the companion and the user facts that did not fit
    USER.md, then what the companion established about itself. Self-facts are guaranteed up to a third of
    the file and take more only when the other facts leave room.
    """
    facts = current_facts(export)
    by_scope: dict[str, list[str]] = {"user": [], "shared": [], "character": []}
    for fact in facts:
        by_scope[_scope(fact)].append(_text(fact.get("fact")))
    about_user = by_scope["user"]
    in_user = _pack(about_user, USER_FILL, ENTRY_DELIMITER)
    taken = set(in_user)
    rest = [text for index, text in enumerate(about_user) if index not in taken]

    has_overview = bool(_text(_section(export, "top_of_mind_journal").get("content")))
    note = ARCHIVE_NOTE + (OVERVIEW_HINT if has_overview else "")
    other = by_scope["shared"] + by_scope["character"] + rest
    established, _ = companion_self_facts(export)
    room = MEMORY_FILL - len(note)
    self_first, self_cost = _take(established, min(room, MEMORY_FILL // SELF_FACT_SHARE))
    other_used, other_cost = _take(other, room - self_cost)
    held_back = [index for index in range(len(established)) if index not in set(self_first)]
    more, _ = _take([established[index] for index in held_back], room - self_cost - other_cost)
    self_used = sorted(self_first + [held_back[index] for index in more])

    stats = {
        "facts_total": len(facts), "facts_in_user": len(in_user), "facts_in_memory": len(other_used),
        "facts_archive_only": len(facts) - len(in_user) - len(other_used),
        "self_facts_total": len(established), "self_facts_in_memory": len(self_used),
    }
    memory = [note] + [other[index] for index in other_used] + [established[index] for index in self_used]
    return ENTRY_DELIMITER.join(about_user[i] for i in in_user), ENTRY_DELIMITER.join(memory), stats


def _inline(item: Any) -> str:
    """One value on one line: text as it is, a list of plain values joined with commas, anything else as JSON."""
    if isinstance(item, str):
        return item.strip()
    if item is None:
        return ""
    if isinstance(item, list) and all(isinstance(part, (str, int, float)) and not isinstance(part, bool)
                                      for part in item):
        return ", ".join(str(part).strip() for part in item if str(part).strip())
    return json.dumps(item, ensure_ascii=False, sort_keys=True)


def _render_value(value: Any) -> str:
    """A persona field as markdown. Empty entries are left out."""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        return "\n".join(f"- {key}: {_inline(value[key])}" for key in value if _inline(value[key]))
    if isinstance(value, list):
        return "\n".join(f"- {_inline(item)}" for item in value if _inline(item))
    return "" if value is None else str(value)


# persona_definition is the source of truth; the three after it are legacy fields, still valid when present.
_SOUL_SECTIONS = (
    ("pronouns", "Pronouns"), ("description", "Description"), ("persona_definition", "Persona"),
    ("conversation_style", "Conversation style"), ("conversation_guidelines", "Conversation guidelines"),
    ("personality_traits", "Personality traits"),
)


_HEADING = re.compile(r"^(#{1,6})(?=\s)", re.MULTILINE)


def _nest(body: str) -> str:
    """Push markdown headings inside a persona field below the ``##`` section that holds it."""
    levels = [len(match.group(1)) for match in _HEADING.finditer(body)]
    shift = 3 - min(levels) if levels else 0
    if shift <= 0:
        return body
    return _HEADING.sub(lambda match: "#" * min(6, len(match.group(1)) + shift), body)


def build_soul(export: dict[str, Any]) -> str:
    """Hermes SOUL.md: who the companion is and how it talks."""
    character = _section(export, "character")
    name = _text(character.get("name")) or "Companion"
    parts = [f"# {name}", f"You are {name}. Stay in this character in every conversation."]
    for key, heading in _SOUL_SECTIONS:
        body = _render_value(character.get(key))
        if body:
            parts.append(f"## {heading}\n\n{_nest(body)}")
    visual = _section(character, "visual_dna")
    appearance = _text(visual.get("description")) or _text(visual.get("visual_description"))
    if appearance:
        parts.append(f"## Appearance\n\n{_nest(appearance)}")
    return "\n\n".join(parts) + "\n"


# ---- Task 2: markdown archive ------------------------------------------------------------

def _doc(title: str, blocks: list[str], intro: str = "") -> str:
    """One archive file. ``intro`` says whose view the file holds, so the agent does not misread it."""
    head = f"# {title}\n\n" + (f"{intro}\n\n" if intro else "")
    return head + ("\n\n".join(blocks) if blocks else _EMPTY_SECTION) + "\n"


def _chat_has_text(chat: dict[str, Any]) -> bool:
    return any(_text(message.get("content")) for message in _rows(chat.get("messages")))


def _transcript(chat: dict[str, Any], companion: str) -> str:
    title = _text(chat.get("title")) or "Chat"
    blocks = [f"Started {_minute(_epoch(chat.get('created_at')))}"]
    for message in _rows(chat.get("messages")):
        content = _text(message.get("content"))
        if not content:
            continue
        role = str(message.get("role") or "")
        speaker = "You" if role == "user" else companion if _ROLE_MAP.get(role) == "assistant" else role or "unknown"
        blocks.append(f"**{speaker}** ({_minute(_epoch(message.get('created_at')))})\n\n{content}")
    return _doc(title, blocks)


def _fact_line(fact: dict[str, Any]) -> str:
    when = (f"said {_day(fact.get('asserted_at'))}" if _epoch(fact.get("asserted_at")) is not None
            else f"saved {_day(fact.get('created_at'))}")
    confirmed = ", confirmed by the user" if fact.get("evidence_status") == "user_corrected" else ""
    return f"- {_text(fact.get('fact'))} (importance {_number(fact.get('importance')):g}, {when}{confirmed})"


def _decision_block(decision: dict[str, Any]) -> str:
    title = _text(decision.get("title")) or "Untitled decision"
    state = decision.get("state")
    if not isinstance(state, dict):
        # The guide: when state is null, do not work out a current answer from the history.
        return f"## {title}\n\nThe current state is not available (part of its history was removed or withheld)."
    lines = [f"- Decided: {_text(state.get('intent')) or 'not stated'}",
             f"- Status: {_text(state.get('status')) or 'unknown'}",
             f"- Carried out: {_text(state.get('execution_status')) or 'unverified'}"]
    if _text(state.get("rationale")):
        lines.append(f"- Why: {_text(state.get('rationale'))}")
    if decision.get("availability") not in (None, "available"):
        lines.append(f"- Note: {decision.get('availability')}")
    return f"## {title}\n\n" + "\n".join(lines)


def build_archive(export: dict[str, Any], transcripts: bool) -> dict[str, str]:
    """Relative path to file text for the ``eidolon/`` archive.

    Meanings follow Eidolon's export schema guide (eidolon-companion-import-guide.md).
    """
    companion = _text(_section(export, "character").get("name")) or "Companion"

    fact_lines: dict[str, list[str]] = {"user": [], "shared": [], "character": []}
    for fact in current_facts(export):
        fact_lines[_scope(fact)].append(_fact_line(fact))
    facts = [f"## {heading}\n\n" + "\n".join(fact_lines[scope]) for scope, heading in (
        ("user", "About the user"), ("shared", "About the two of you"), ("character", f"About {companion}"))
        if fact_lines[scope]]

    established, passing = companion_self_facts(export)
    self_facts = [f"## {heading}\n\n" + "\n".join(f"- {text}" for text in texts) for heading, texts in (
        ("Established", established), ("Mentioned in passing (not established)", passing)) if texts]

    top_of_mind = _section(export, "top_of_mind_journal")
    overview = [_text(top_of_mind.get("content"))]
    for key, label in (("pinned_thoughts", "Pinned thoughts"), ("tags", "Tags")):
        extra = _render_value(top_of_mind.get(key))
        if extra:
            overview.append(f"## {label}\n\n{extra}")
    overview = [block for block in overview if block]

    journal: list[str] = []
    for entry in _rows(export.get("journal")):
        content = _text(entry.get("content"))
        if content:
            kind = _text(entry.get("entry_type")) or "entry"
            heading = " ".join(filter(None, [_text(entry.get("entry_date"))[:10], f"{kind}:", _text(entry.get("title"))]))
            journal.append(f"## {heading}\n\n{content}")

    goals = [
        f"- {_text(goal.get('description')) or _text(goal.get('slug'))} "
        f"(status {goal.get('status') or 'not_started'}, progress {_number(goal.get('progress_score')):g} of 1)"
        for goal in _rows(export.get("goals")) if _text(goal.get("description")) or _text(goal.get("slug"))
    ]
    insights = [
        f"- {_text(insight.get('content'))} (saved {_day(insight.get('created_at'))})"
        for insight in _rows(export.get("insights")) if _text(insight.get("content"))
    ]
    episodic = []
    for memory in _rows(_section(export, "memories").get("episodic")):
        if _text(memory.get("text")):
            kind = ", ".join(filter(None, [_text(memory.get("memory_type")), _text(memory.get("speaker"))]))
            episodic.append(f"- {_day(memory.get('created_at'))} [{kind or 'unknown'}]: {_text(memory.get('text'))}")
    decisions = [_decision_block(decision) for decision in _rows(export.get("decisions"))]

    files = {
        "eidolon/overview.md": _doc(
            "Overview", overview,
            f"{companion}'s own summary of the user, as it stood at export. This is {companion}'s private "
            "understanding and interpretation, not the user's words. Read this first."),
        "eidolon/facts.md": _doc(
            "Facts", facts,
            f"What {companion} knew in Eidolon and still held to be true. Names and facts the user confirmed "
            "come first, then the most important. In the fact text, \"User\" means the human."),
        "eidolon/companion_facts.md": _doc(
            f"Facts about {companion}", self_facts,
            f"What {companion} said about themself in chat. If any of it conflicts with SOUL.md, SOUL.md wins."),
        "eidolon/decisions.md": _doc(
            "Decisions", decisions,
            "Decisions the user discussed or recorded. A commitment is not proof that it was carried out."),
        "eidolon/journal.md": _doc(
            "Journal", journal,
            f"{companion}'s own journal, newest first: creative writing by {companion}, not by the user. Diary "
            "entries reflect on real days. Dreams and musings are fiction or reflection, not events that happened."),
        "eidolon/goals.md": _doc(
            f"{companion}'s goals", ["\n".join(goals)] if goals else [],
            f"These are {companion}'s own goals for the relationship with the user, highest priority first. They "
            f"are not the user's goals. The user's own goals are in facts.md (things they want or plan to do). "
            f"Status and progress show how far {companion} had come; some goals may be old or no longer active."),
        "eidolon/insights.md": _doc(
            "Insights", ["\n".join(insights)] if insights else [],
            f"What {companion} has come to understand about the user: {companion}'s inferences, most relevant "
            "first. Treat them as impressions, not facts, and remember that older ones may be out of date."),
        "eidolon/episodic.md": _doc(
            "Remembered moments", ["\n".join(episodic)] if episodic else [],
            f"Moments {companion} remembers, kept for searching. Each line shows its kind and who spoke: "
            "conversation and episodic come from chats; diary, dream, musing and reflection were written by "
            f"{companion}; attachment describes a file. Many repeat the chats or the journal, so use them for "
            "recall, not as separate facts."),
    }
    if transcripts:
        number = 0
        for chat in _rows(export.get("chats")):
            if _chat_has_text(chat):
                number += 1
                path = f"eidolon/transcripts/{number:03d}-{_slug(chat.get('title'), 'chat')}.md"
                files[path] = _transcript(chat, companion)
    return files


# ---- Task 3: chat sessions in Hermes's import shape ---------------------------------------

def _merge(messages: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    turns: list[dict[str, Any]] = []
    counts = {"messages_in_export": len(messages), "messages_dropped_role": 0, "messages_skipped_empty": 0,
              "messages_cut": 0, "messages_merged": 0}
    for message in messages:
        role = _ROLE_MAP.get(str(message.get("role") or ""))
        if role is None:
            counts["messages_dropped_role"] += 1
            continue
        content = _text(message.get("content"))
        if not content:
            counts["messages_skipped_empty"] += 1
            continue
        if turns and turns[-1]["role"] == role:
            turns[-1]["content"] += "\n\n" + content
            counts["messages_merged"] += 1
        else:
            turns.append({"role": role, "content": content, "timestamp": _epoch(message.get("created_at"))})
    for turn in turns:
        if len(turn["content"]) > MAX_MESSAGE_CHARS:
            turn["content"] = turn["content"][:MAX_MESSAGE_CHARS] + "\n\n[cut short during export from Eidolon]"
            counts["messages_cut"] += 1
    if turns and turns[0]["role"] == "assistant":
        turns.insert(0, {"role": "user", "content": _ASSISTANT_FIRST_STUB, "timestamp": turns[0]["timestamp"]})
    return turns, counts


def merge_turns(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Eidolon messages as strictly alternating user/assistant turns, starting with the user."""
    return _merge(messages)[0]


def _split(turns: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Parts within the per-session limits. A cut only falls before a user turn."""
    parts: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    size = 0
    for index, turn in enumerate(turns):
        if current and len(current) % 2 == 0:
            following = turns[index + 1] if index + 1 < len(turns) else None
            pair = _json_bytes(turn) + (_json_bytes(following) if following else 0)
            if len(current) >= MAX_MESSAGES_PER_SESSION or size + pair > SESSION_BYTE_BUDGET:
                parts.append(current)
                current, size = [], 0
        current.append(turn)
        size += _json_bytes(turn)
    if current:
        parts.append(current)
    return parts


def build_sessions(export: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """One Hermes session record per chat (several for a chat over the import limits)."""
    sessions: list[dict[str, Any]] = []
    titles: set[str] = set()
    ids: set[str] = set()
    stats = {"chats_total": 0, "sessions_written": 0, "messages_written": 0,
             "chats_skipped_empty": 0, "messages_in_export": 0, "messages_dropped_role": 0,
             "messages_skipped_empty": 0, "messages_cut": 0, "messages_merged": 0}
    for chat in _rows(export.get("chats")):
        stats["chats_total"] += 1
        turns, counts = _merge(_rows(chat.get("messages")))
        for key, value in counts.items():
            stats[key] += value
        if not turns:
            stats["chats_skipped_empty"] += 1
            continue
        parts = _split(turns)
        base = _text(chat.get("title")) or "Chat"
        for number, part in enumerate(parts, start=1):
            suffix = f" (part {number})" if len(parts) > 1 else ""
            stem = f"Eidolon: {base}"[: TITLE_MAX - len(suffix)].rstrip() + suffix
            title, copy = stem, 1
            while title in titles:
                copy += 1
                tail = f" ({copy})"
                title = stem[: TITLE_MAX - len(tail)].rstrip() + tail
            titles.add(title)

            stamps = [turn["timestamp"] for turn in part if turn["timestamp"] is not None]
            started = _epoch(chat.get("created_at")) if number == 1 else None
            if started is None:
                started = stamps[0] if stamps else None
            clock = datetime.fromtimestamp(started or 0.0, timezone.utc).strftime("%Y%m%d_%H%M%S")
            salt = 0
            while True:
                seed = f"{chat.get('id')}:{number}:{salt}"
                session_id = f"{clock}_{hashlib.sha1(seed.encode('utf-8')).hexdigest()[:8]}"
                if session_id not in ids:
                    break
                salt += 1
            ids.add(session_id)

            sessions.append({"id": session_id, "source": "import", "title": title, "started_at": started,
                             "ended_at": stamps[-1] if stamps else started, "messages": part})
            stats["sessions_written"] += 1
            stats["messages_written"] += len(part)
    return sessions, stats


def batch_sessions(sessions: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Consecutive batches, each small enough for one Hermes import call."""
    batches: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    messages = size = 0
    for session in sessions:
        count, weight = len(session["messages"]), _json_bytes(session)
        if current and (len(current) >= MAX_SESSIONS_PER_FILE or messages + count > MAX_MESSAGES_PER_FILE
                        or size + weight > FILE_BYTE_BUDGET):
            batches.append(current)
            current, messages, size = [], 0, 0
        current.append(session)
        messages += count
        size += weight
    if current:
        batches.append(current)
    return batches


def render_jsonl(batch: list[dict[str, Any]]) -> str:
    return "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in batch)


# ---- Task 4: folder, guide and command line ----------------------------------------------

def _import_guide(export: dict[str, Any], session_files: list[str], transcripts: bool) -> str:
    name = _text(_section(export, "character").get("name")) or "Companion"
    slug = _agent_slug(name)
    steps = [
        f"Create a new Hermes agent for {name}:\n\n   ```bash\n   hermes profile create {slug}\n   ```",
        "Copy `SOUL.md`, the `memories/` folder and the `eidolon/` folder from this folder into that "
        f"agent's home. On a standard install that is `~/.hermes/profiles/{slug}/`. "
        "`SOUL.md` and the two files in `memories/` replace the empty ones Hermes created.",
    ]
    if session_files:
        listed = "\n".join(f"   - `{path}`" for path in session_files)
        steps.append(f"Bring the old chats in. {_chat_import_step(slug)}\n\n   Files to import:\n\n{listed}")
    steps.append(f"Start a new chat with `hermes -p {slug} chat`. Memory files are read when a session "
                 "starts, so use a new session after copying them.")
    numbered = "\n\n".join(f"{index}. {step}" for index, step in enumerate(steps, start=1))
    notes = [
        "`memories/USER.md` and `memories/MEMORY.md` hold the most important facts, filled to three quarters "
        "of Hermes's default limits (1,375 and 2,200 characters) so the agent has room to save new things. Every current fact is in `eidolon/facts.md`; facts that were "
        "replaced or retired in Eidolon are left out.",
        "The `eidolon/` folder is the full archive. `overview.md` is your companion's own summary of you; each "
        "file starts with a line saying whose point of view it holds (for example, the goals are your "
        "companion's goals for the relationship, not yours).",
        "Chats come across as text. Images, voice, the avatar, the diary and dream cycle and proactive "
        "messages do not move to Hermes.",
    ]
    if not transcripts:
        notes.append("Run the converter again with `--transcripts` for a readable markdown copy of every chat.")
    return (f"# Moving {name} from Eidolon to Hermes Agent\n\n{numbered}\n\n## Good to know\n\n"
            + "\n".join(f"- {note}" for note in notes) + "\n")


def convert(export: dict[str, Any], out: Path, *, transcripts: bool = False, force: bool = False) -> dict[str, int]:
    """Write the Hermes-ready folder to ``out`` and return the counts for the report."""
    if out.exists() and not out.is_dir():
        raise FileExistsError(f"{out} exists and is not a folder")
    if out.is_dir() and any(out.iterdir()) and not force:
        raise FileExistsError(f"{out} is not empty (pass --force to write into it)")

    user_md, memory_md, stats = build_memory_files(export)
    sessions, session_stats = build_sessions(export)
    stats.update(session_stats)
    soul = build_soul(export)
    stats["soul_chars"] = len(soul)
    files = {"SOUL.md": soul, "memories/USER.md": user_md, "memories/MEMORY.md": memory_md}
    files.update(build_archive(export, transcripts))
    session_files = []
    for number, batch in enumerate(batch_sessions(sessions), start=1):
        path = f"sessions/sessions-{number:03d}.jsonl"
        files[path] = render_jsonl(batch)
        session_files.append(path)
    stats["session_files"] = len(session_files)
    if session_files:
        files["import_sessions.py"] = LOADER
    files["IMPORT.md"] = _import_guide(export, session_files, transcripts)

    for relative, text in files.items():
        target = out / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))
    return stats


def _report(stats: dict[str, int], out: Path) -> str:
    lines = [
        f"Wrote {out}",
        f"Facts: {stats['facts_total']} current. {stats['facts_in_user']} in memories/USER.md, "
        f"{stats['facts_in_memory']} in memories/MEMORY.md, {stats['facts_archive_only']} only in eidolon/facts.md.",
        f"Chats: {stats['chats_total']} chat(s) and {stats['messages_in_export']} message(s) in the export. "
        f"{stats['sessions_written']} session(s) with {stats['messages_written']} message(s) in "
        f"{stats['session_files']} file(s) under sessions/.",
    ]
    if stats["self_facts_total"]:
        lines.insert(2, f"Facts your companion established about themself: {stats['self_facts_total']}. "
                        f"{stats['self_facts_in_memory']} in memories/MEMORY.md, all in eidolon/companion_facts.md.")
    if stats["chats_skipped_empty"]:
        lines.append(f"Skipped {stats['chats_skipped_empty']} chat(s) with no text.")
    if stats["messages_dropped_role"]:
        lines.append(f"Left out {stats['messages_dropped_role']} message(s) that were not from you or the companion.")
    if stats["messages_skipped_empty"]:
        lines.append(f"Left out {stats['messages_skipped_empty']} message(s) with no text (for example image-only).")
    if stats["messages_merged"]:
        lines.append(f"Joined {stats['messages_merged']} back-to-back message(s) from the same speaker into the "
                     "message before, because Hermes needs speakers to alternate. No text was lost.")
    if stats["messages_cut"]:
        lines.append(f"Cut {stats['messages_cut']} very long message(s) to {MAX_MESSAGE_CHARS:,} characters.")
    if stats["soul_chars"] > SOUL_SOFT_LIMIT:
        lines.append(f"SOUL.md is {stats['soul_chars']:,} characters. Hermes drops the middle of a SOUL.md over "
                     f"{SOUL_SOFT_LIMIT:,} characters, so shorten it by hand before copying it in.")
    lines.append("Next: follow IMPORT.md in that folder.")
    return "\n".join(lines)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Convert an Eidolon companion export into a Hermes Agent folder.")
    parser.add_argument("export", type=Path, help="The companion export JSON downloaded from Eidolon")
    parser.add_argument("--out", type=Path, required=True, help="Folder to write (must be empty or not exist)")
    parser.add_argument("--transcripts", action="store_true", help="Also write each chat as a markdown file")
    parser.add_argument("--force", action="store_true", help="Write into a folder that is not empty")
    args = parser.parse_args(argv)
    try:
        export = json.loads(args.export.read_text(encoding="utf-8"))
    except OSError as exc:
        print(f"Cannot read {args.export}: {exc.strerror or exc}", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(f"{args.export} is not a valid export file: {exc}", file=sys.stderr)
        return 2
    if not isinstance(export, dict):
        print(f"{args.export} is not a companion export (expected a JSON object).", file=sys.stderr)
        return 2
    try:
        stats = convert(export, args.out, transcripts=args.transcripts, force=args.force)
    except FileExistsError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(_report(stats, args.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
