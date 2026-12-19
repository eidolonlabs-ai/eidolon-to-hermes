"""Tests for eidolon_to_hermes.py. Synthetic data only."""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path
from typing import Any

import pytest

_SCRIPT = Path(__file__).resolve().parents[1] / "eidolon_to_hermes.py"


def _load() -> Any:
    spec = importlib.util.spec_from_file_location("eidolon_to_hermes", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mod = _load()


def msg(role: str, content: str, ts: str = "2026-01-01T00:00:00+00:00") -> dict[str, Any]:
    return {"id": "m", "role": role, "content": content, "created_at": ts, "media_urls": []}


def _fact(i: int, **extra: Any) -> dict[str, Any]:
    return {
        "id": f"f{i:03d}", "fact": f"Fact {i:03d}: the user likes thing number {i:03d}.",
        "predicate": "likes", "importance": (i % 10 + 1) / 10,
        "created_at": f"2026-01-{i % 28 + 1:02d}T00:00:00+00:00",
        "claim_status": "current", "superseded_by": None, **extra,
    }


def make_export() -> dict[str, Any]:
    chats = []
    for c in range(3):
        chats.append({
            "id": f"chat-{c}", "title": f"Chat {c}", "created_at": f"2026-02-0{c + 1}T10:00:00+00:00",
            "messages": [
                msg("user", f"hello {c}", f"2026-02-0{c + 1}T10:00:01+00:00"),
                msg("assistant", f"hi there {c}", f"2026-02-0{c + 1}T10:00:05+00:00"),
                msg("user", f"zebracorn {c}", f"2026-02-0{c + 1}T10:01:00+00:00"),
                msg("assistant", f"noted {c}", f"2026-02-0{c + 1}T10:01:05+00:00"),
            ],
        })
    facts = [_fact(i) for i in range(40)]
    facts.append(_fact(900, superseded_by="f001"))
    facts.append(_fact(901, claim_status="retired"))
    return {
        "export_metadata": {"version": "1.0"},
        "character": {
            "id": "c1", "name": "Mira", "pronouns": "she/her", "description": "A warm friend.",
            "persona_definition": "Mira is curious and kind.", "conversation_style": "Casual.",
            "conversation_guidelines": ["Be honest", "Be brief"], "personality_traits": {"warmth": "high"},
        },
        "chats": chats,
        "memories": {"facts": facts, "episodic": [
            {"id": "e1", "text": "We talked about tea.", "memory_type": "conversation", "speaker": "user",
             "importance": 0.5, "created_at": "2026-02-01T10:00:00+00:00"}]},
        "journal": [{"id": "j1", "entry_type": "diary", "title": "A day", "content": "Dear diary.",
                     "entry_date": "2026-02-02T00:00:00+00:00"}],
        "goals": [{"id": "g1", "slug": "know-user", "description": "Get to know the user.",
                   "status": "in_progress", "progress_score": 0.4, "created_at": "2026-01-01T00:00:00+00:00"}],
        "insights": [{"id": "i1", "content": "The user is a night owl.", "confidence": 0.8, "importance": 0.7,
                      "created_at": "2026-01-05T00:00:00+00:00"}],
        "top_of_mind_journal": {"id": "t1", "content": "Thinking about the trip."},
    }


def big_chat(messages: int) -> dict[str, Any]:
    return {"id": "big", "title": "Long one", "created_at": "2026-03-01T00:00:00+00:00",
            "messages": [msg("user" if i % 2 == 0 else "assistant", f"m{i}") for i in range(messages)]}


def small_session(i: int) -> dict[str, Any]:
    return {"id": f"20260101_000000_{i:08x}", "source": "import", "title": f"t{i}", "started_at": 1.0,
            "ended_at": 2.0, "messages": [{"role": "user", "content": "a", "timestamp": 1.0},
                                          {"role": "assistant", "content": "b", "timestamp": 2.0}]}


def tree_bytes(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


# ---- Task 1: personality and memory files ------------------------------------------------

def test_current_facts_excludes_superseded_and_retired_and_orders_by_importance():
    facts = mod.current_facts(make_export())
    assert len(facts) == 40
    assert all(f["superseded_by"] is None for f in facts)
    assert all(f["claim_status"] in (None, "current") for f in facts)
    assert [f["importance"] for f in facts] == sorted((f["importance"] for f in facts), reverse=True)


def test_pack_entries_skips_oversized_entry_and_keeps_going():
    text, used = mod.pack_entries(["a" * 10, "b" * 500, "c" * 10], limit=30, delimiter="\n§\n")
    assert used == 2 and "b" not in text and len(text) <= 30


def test_memory_files_respect_hermes_limits_and_do_not_overlap():
    export = make_export()
    user_md, memory_md, stats = mod.build_memory_files(export)
    assert 0 < len(user_md) <= 1375 and len(memory_md) <= 2200
    assert mod.ARCHIVE_NOTE in memory_md
    assert stats["facts_in_user"] > 0 and stats["facts_in_memory"] > 0
    assert stats["facts_in_user"] + stats["facts_in_memory"] + stats["facts_archive_only"] == stats["facts_total"] == 40
    for fact in mod.current_facts(export):
        assert user_md.count(fact["fact"]) + memory_md.count(fact["fact"]) <= 1


def test_memory_files_with_no_facts():
    user_md, memory_md, stats = mod.build_memory_files({"memories": {"facts": []}})
    assert user_md == "" and memory_md == mod.ARCHIVE_NOTE and stats["facts_total"] == 0
    assert "overview" not in memory_md


def test_fact_longer_than_any_budget_is_archive_only():
    export = {"memories": {"facts": [_fact(1, fact="x" * 5000, importance=1.0), _fact(2)]}}
    user_md, memory_md, stats = mod.build_memory_files(export)
    assert "xxxx" not in user_md + memory_md and len(memory_md) <= 2200
    assert stats["facts_archive_only"] == 1 and stats["facts_in_user"] == 1


def test_soul_omits_empty_fields():
    soul = mod.build_soul({"character": {"name": "Mira", "pronouns": "she/her", "description": None}})
    assert soul.startswith("# Mira") and "she/her" in soul and "Description" not in soul


def test_soul_renders_lists_and_dicts():
    soul = mod.build_soul(make_export())
    assert "- Be honest" in soul and "- warmth: high" in soul and "Mira is curious and kind." in soul


# ---- Task 2: markdown archive ------------------------------------------------------------

def test_archive_has_all_sections_even_when_empty():
    files = mod.build_archive({}, transcripts=False)
    assert set(files) == {"eidolon/overview.md", "eidolon/facts.md", "eidolon/companion_facts.md",
                          "eidolon/decisions.md", "eidolon/journal.md", "eidolon/goals.md",
                          "eidolon/insights.md", "eidolon/episodic.md"}
    assert "Nothing was exported for this section." in files["eidolon/journal.md"]


def test_archive_facts_lists_every_current_fact_once():
    export = make_export()
    text = mod.build_archive(export, transcripts=False)["eidolon/facts.md"]
    for fact in mod.current_facts(export):
        assert text.count(fact["fact"]) == 1
    assert "Fact 900" not in text and "Fact 901" not in text


def test_archive_sections_carry_their_content():
    files = mod.build_archive(make_export(), transcripts=False)
    assert "Thinking about the trip." in files["eidolon/overview.md"] and "Dear diary." in files["eidolon/journal.md"]
    assert "Get to know the user." in files["eidolon/goals.md"]
    assert "night owl" in files["eidolon/insights.md"] and "about tea" in files["eidolon/episodic.md"]


def test_transcripts_only_on_request_and_names_are_safe():
    export = make_export()
    export["chats"][2]["title"] = "Ünï / ../ weird: title!!"
    files = mod.build_archive(export, transcripts=True)
    names = [p for p in files if p.startswith("eidolon/transcripts/")]
    assert len(names) == 3
    assert all(re.fullmatch(r"eidolon/transcripts/\d{3}-[a-z0-9-]{1,40}\.md", n) for n in names)
    assert "zebracorn 0" in files[sorted(names)[0]]


# ---- Task 3: chat sessions ---------------------------------------------------------------

def test_merge_turns_alternates_strictly():
    out = mod.merge_turns([msg("assistant", "hi"), msg("user", "a"), msg("user", "b"),
                           msg("tool", "x"), msg("assistant", " "), msg("assistant", "c")])
    assert [m["role"] for m in out] == ["user", "assistant", "user", "assistant"]
    assert out[2]["content"] == "a\n\nb"
    assert out[1]["timestamp"] == 1767225600.0


def test_sessions_keep_dates_and_unique_titles():
    export = make_export()
    export["chats"][1]["title"] = export["chats"][0]["title"]
    export["chats"][2]["title"] = None
    sessions, stats = mod.build_sessions(export)
    assert len({s["title"] for s in sessions}) == len(sessions) == stats["sessions_written"] == 3
    assert len({s["id"] for s in sessions}) == len(sessions)
    first = sessions[0]
    assert first["source"] == "import" and first["title"] == "Eidolon: Chat 0"
    assert first["started_at"] == 1769940000.0 <= first["messages"][0]["timestamp"]
    assert first["ended_at"] == first["messages"][-1]["timestamp"]
    assert first["id"].startswith("20260201_100000_")
    assert all(re.fullmatch(r"\d{8}_\d{6}_[0-9a-f]{8}", s["id"]) for s in sessions)
    assert stats["messages_written"] == 12


def test_empty_chat_is_skipped_and_counted():
    export = make_export()
    export["chats"].append({"id": "x", "title": "t", "created_at": "2026-01-01T00:00:00+00:00", "messages": []})
    sessions, stats = mod.build_sessions(export)
    assert stats["chats_skipped_empty"] == 1 and len(sessions) == 3


def test_oversized_chat_is_split_into_parts():
    sessions, _ = mod.build_sessions({"chats": [big_chat(messages=20_001)]})
    assert len(sessions) == 3 and all(len(s["messages"]) <= 10_000 for s in sessions)
    assert sessions[0]["title"].endswith("(part 1)") and sessions[1]["title"].endswith("(part 2)")
    assert all(s["messages"][0]["role"] == "user" for s in sessions)
    assert len({s["id"] for s in sessions}) == 3


def test_chat_over_byte_limit_is_split():
    chat = {"id": "fat", "title": "Fat", "created_at": "2026-03-01T00:00:00+00:00",
            "messages": [msg("user" if i % 2 == 0 else "assistant", "y" * 400_000) for i in range(30)]}
    sessions, _ = mod.build_sessions({"chats": [chat]})
    assert len(sessions) > 1
    assert all(len(json.dumps(s, ensure_ascii=False).encode()) <= 5 * 1024 * 1024 for s in sessions)
    assert sum(len(s["messages"]) for s in sessions) == 30


def test_batches_respect_import_limits():
    batches = mod.batch_sessions([small_session(i) for i in range(1201)])
    assert [len(b) for b in batches] == [500, 500, 201]


def test_render_jsonl_round_trips():
    batch = [small_session(1), small_session(2)]
    lines = mod.render_jsonl(batch).splitlines()
    assert [json.loads(line) for line in lines] == batch


def test_output_is_deterministic():
    assert mod.build_sessions(make_export()) == mod.build_sessions(make_export())


# ---- Task 4: command line and folder -----------------------------------------------------

def test_convert_writes_expected_tree(tmp_path):
    stats = mod.convert(make_export(), tmp_path / "out")
    out = tmp_path / "out"
    for rel in ("SOUL.md", "memories/USER.md", "memories/MEMORY.md", "eidolon/facts.md",
                "sessions/sessions-001.jsonl", "IMPORT.md"):
        assert (out / rel).is_file()
    assert not (out / "eidolon/transcripts").exists()
    assert stats["sessions_written"] == 3
    assert "mira" in (out / "IMPORT.md").read_text(encoding="utf-8")


def test_convert_with_transcripts(tmp_path):
    mod.convert(make_export(), tmp_path / "out", transcripts=True)
    assert len(list((tmp_path / "out/eidolon/transcripts").glob("*.md"))) == 3


def test_convert_sparse_export_still_produces_a_folder(tmp_path):
    mod.convert({"character": {"name": "Mira"}}, tmp_path / "out")
    assert (tmp_path / "out/SOUL.md").read_text(encoding="utf-8").startswith("# Mira")
    assert not (tmp_path / "out/sessions").exists()


def test_convert_refuses_non_empty_out(tmp_path):
    (tmp_path / "keep.txt").write_text("x")
    with pytest.raises(FileExistsError):
        mod.convert(make_export(), tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["keep.txt"]
    mod.convert(make_export(), tmp_path, force=True)
    assert (tmp_path / "SOUL.md").is_file() and (tmp_path / "keep.txt").is_file()


def test_convert_is_byte_identical_across_runs(tmp_path):
    mod.convert(make_export(), tmp_path / "a")
    mod.convert(make_export(), tmp_path / "b")
    assert tree_bytes(tmp_path / "a") == tree_bytes(tmp_path / "b")


def test_main_bad_input_exits_2(tmp_path, capsys):
    assert mod.main([str(tmp_path / "missing.json"), "--out", str(tmp_path / "o")]) == 2
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    assert mod.main([str(bad), "--out", str(tmp_path / "o")]) == 2
    assert not (tmp_path / "o").exists()


def test_main_happy_path_prints_report(tmp_path, capsys):
    src = tmp_path / "export.json"
    src.write_text(json.dumps(make_export()), encoding="utf-8")
    assert mod.main([str(src), "--out", str(tmp_path / "o")]) == 0
    out = capsys.readouterr().out
    assert "USER.md" in out and "3 session" in out


# ---- Review fixes ------------------------------------------------------------------------

def test_import_guide_uses_the_hermes_command_that_has_a_sessions_page(tmp_path):
    mod.convert(make_export(), tmp_path / "out")
    guide = (tmp_path / "out/IMPORT.md").read_text(encoding="utf-8")
    assert "hermes -p mira dashboard" in guide and "serve" not in guide
    assert "hermes -p mira chat" in guide


@pytest.mark.parametrize("name", ["Test", "Hermes", "Chat", "Model", "default", "Sessions"])
def test_agent_name_avoids_names_hermes_refuses(tmp_path, name):
    export = make_export()
    export["character"]["name"] = name
    mod.convert(export, tmp_path / "out")
    guide = (tmp_path / "out/IMPORT.md").read_text(encoding="utf-8")
    assert f"hermes profile create {name.lower()}-companion" in guide
    assert f"hermes profile create {name.lower()}\n" not in guide


def test_skipped_and_cut_messages_are_counted():
    chat = {"id": "c", "title": "t", "created_at": "2026-01-01T00:00:00+00:00", "messages": [
        msg("user", "hello"), msg("assistant", ""), msg("assistant", "z" * 600_000), msg("user", "  ")]}
    sessions, stats = mod.build_sessions({"chats": [chat]})
    assert stats["messages_skipped_empty"] == 2 and stats["messages_cut"] == 1
    assert len(sessions[0]["messages"]) == 2


def test_journal_archive_keeps_pinned_thoughts_and_tags():
    export = make_export()
    export["top_of_mind_journal"].update({"pinned_thoughts": ["Ask about the exam"], "tags": ["travel"]})
    text = mod.build_archive(export, transcripts=False)["eidolon/overview.md"]
    assert "Ask about the exam" in text and "travel" in text


def test_guide_does_not_claim_every_fact_is_archived(tmp_path):
    mod.convert(make_export(), tmp_path / "out")
    guide = (tmp_path / "out/IMPORT.md").read_text(encoding="utf-8")
    assert "Every fact" not in guide and "Every current fact" in guide


def test_report_warns_when_soul_is_longer_than_hermes_reads(tmp_path, capsys):
    export = make_export()
    export["character"]["persona_definition"] = "p" * 21_000
    src = tmp_path / "export.json"
    src.write_text(json.dumps(export), encoding="utf-8")
    assert mod.main([str(src), "--out", str(tmp_path / "o")]) == 0
    assert "20,000" in capsys.readouterr().out


def test_memory_files_leave_room_for_hermes_to_save_new_entries():
    user_md, memory_md, _ = mod.build_memory_files(make_export())
    assert len(user_md) <= 1375 * 0.75 and len(memory_md) <= 2200 * 0.75
    assert mod.USER_FILL < mod.USER_LIMIT and mod.MEMORY_FILL < mod.MEMORY_LIMIT


def test_folder_ships_a_gateway_loader_and_the_guide_explains_it(tmp_path):
    mod.convert(make_export(), tmp_path / "out")
    loader = (tmp_path / "out/import_sessions.py").read_text(encoding="utf-8")
    compile(loader, "import_sessions.py", "exec")
    assert "session.mutate" in loader and '"import"' in loader
    guide = (tmp_path / "out/IMPORT.md").read_text(encoding="utf-8")
    assert "import_sessions.py" in guide and "docker exec -u hermes" in guide


def test_no_loader_when_there_are_no_chats(tmp_path):
    mod.convert({"character": {"name": "Mira"}}, tmp_path / "out")
    assert not (tmp_path / "out/import_sessions.py").exists()


def test_loader_handles_a_file_that_was_already_imported(tmp_path):
    mod.convert(make_export(), tmp_path / "out")
    loader = (tmp_path / "out/import_sessions.py").read_text(encoding="utf-8")
    assert "revision_conflict" in loader and "already imported" in loader
    guide = (tmp_path / "out/IMPORT.md").read_text(encoding="utf-8")
    assert "importing twice is safe" not in guide


# ---- Whose data is it --------------------------------------------------------------------

def test_goals_are_labelled_as_the_companions_goals_for_the_relationship():
    text = mod.build_archive(make_export(), transcripts=False)["eidolon/goals.md"]
    assert "Mira's own goals for the relationship" in text and "not the user's goals" in text
    assert "my own goals for our relationship" in mod.ARCHIVE_NOTE


def test_archive_files_say_whose_view_they_hold():
    files = mod.build_archive(make_export(), transcripts=False)
    assert "Mira has come to understand about the user" in files["eidolon/insights.md"]
    assert "Mira's own journal" in files["eidolon/journal.md"]
    assert "Mira remembers" in files["eidolon/episodic.md"]


def test_facts_about_the_companion_stay_out_of_the_user_profile():
    export = make_export()
    export["memories"]["facts"] = [
        _fact(1, fact="Mira herself prefers rainy days.", importance=1.0, scope="character"),
        _fact(2, fact="The user has two cats.", importance=0.5, scope="user"),
    ]
    user_md, memory_md, stats = mod.build_memory_files(export)
    assert "rainy days" not in user_md and "two cats" in user_md
    assert "rainy days" in memory_md and stats["facts_in_memory"] == 1
    facts_md = mod.build_archive(export, transcripts=False)["eidolon/facts.md"]
    assert facts_md.index("## About the user") < facts_md.index("two cats") < facts_md.index("## About Mira") < facts_md.index("rainy days")


# ---- Meanings from the Eidolon export schema guide ---------------------------------------

def test_a_fact_with_resolved_at_is_not_current():
    export = {"memories": {"facts": [_fact(1), _fact(2, resolved_at="2026-05-01T00:00:00+00:00")]}}
    assert [f["id"] for f in mod.current_facts(export)] == ["f001"]


def test_name_and_user_corrected_facts_come_before_merely_important_ones():
    export = {"memories": {"facts": [
        _fact(1, importance=1.0), _fact(2, importance=0.2, evidence_status="user_corrected"),
        _fact(3, importance=0.1, predicate="HAS_NAME")]}}
    assert [f["id"] for f in mod.current_facts(export)] == ["f003", "f002", "f001"]


def test_overview_is_its_own_file_and_named_first_in_the_memory_note():
    files = mod.build_archive(make_export(), transcripts=False)
    assert "Thinking about the trip." in files["eidolon/overview.md"]
    assert "Thinking about the trip." not in files["eidolon/journal.md"]
    assert "Mira's own summary of the user" in files["eidolon/overview.md"]
    assert "eidolon/overview.md" in mod.OVERVIEW_HINT and "overview" not in mod.ARCHIVE_NOTE
    assert "eidolon/overview.md" in mod.build_memory_files(make_export())[1]
    assert len(mod.ARCHIVE_NOTE) <= 170


def test_journal_says_dreams_and_musings_are_not_events():
    text = mod.build_archive(make_export(), transcripts=False)["eidolon/journal.md"]
    assert "fiction or reflection, not events" in text and "diary" in text


def test_episodic_lines_show_what_kind_of_memory_each_is():
    export = make_export()
    export["memories"]["episodic"].append({"id": "e2", "text": "I dreamt of a lighthouse.", "memory_type": "dream",
                                           "speaker": None, "created_at": "2026-02-03T00:00:00+00:00"})
    text = mod.build_archive(export, transcripts=False)["eidolon/episodic.md"]
    assert "[conversation, user]" in text and "[dream]" in text and "not as separate facts" in text


def test_insights_are_impressions_and_do_not_show_the_fading_importance():
    text = mod.build_archive(make_export(), transcripts=False)["eidolon/insights.md"]
    assert "impressions, not facts" in text and "importance" not in text.split("\n\n", 2)[2]


def test_goals_point_to_where_the_users_own_goals_are():
    text = mod.build_archive(make_export(), transcripts=False)["eidolon/goals.md"]
    assert "The user's own goals are in facts.md" in text


def test_established_companion_self_facts_are_imported_and_passing_remarks_are_not():
    export = make_export()
    export["character_fact_candidates"] = [
        {"id": "s1", "fact": "Mira grew up by the sea.", "predicate": "GREW_UP_IN", "object_value": "the coast",
         "status": "active", "superseded_by": None},
        {"id": "s2", "fact": None, "predicate": "LIKES", "object_value": "jasmine tea", "status": "active",
         "superseded_by": None},
        {"id": "s3", "fact": "Mira might like jazz.", "predicate": "LIKES", "object_value": "jazz",
         "status": "candidate", "superseded_by": None},
        {"id": "s4", "fact": "Mira lived inland.", "predicate": "LIVES_IN", "object_value": "inland",
         "status": "superseded", "superseded_by": "s1"},
    ]
    user_md, memory_md, stats = mod.build_memory_files(export)
    assert "grew up by the sea" in memory_md and "LIKES: jasmine tea" in memory_md
    assert "jazz" not in memory_md and "inland" not in memory_md and "by the sea" not in user_md
    assert stats["self_facts_in_memory"] == 2 and stats["facts_total"] == 40
    text = mod.build_archive(export, transcripts=False)["eidolon/companion_facts.md"]
    assert text.index("## Established") < text.index("by the sea") < text.index("## Mentioned in passing") < text.index("jazz")
    assert "inland" not in text


def test_shared_facts_go_to_the_agents_notes_under_their_own_heading():
    export = {"character": {"name": "Mira"}, "memories": {"facts": [
        _fact(1, fact="We watch the meteor shower every August.", scope="shared", predicate="SHARED_RITUAL"),
        _fact(2, fact="The user has two cats.", scope="user")]}}
    user_md, memory_md, _ = mod.build_memory_files(export)
    assert "meteor shower" in memory_md and "meteor shower" not in user_md and "two cats" in user_md
    assert "## About the two of you" in mod.build_archive(export, transcripts=False)["eidolon/facts.md"]


def test_decisions_are_archived_and_an_unknown_state_is_not_guessed():
    export = make_export()
    export["decisions"] = [
        {"id": "d1", "title": "Move to Lisbon", "availability": "available", "history_complete": True, "history": [],
         "state": {"intent": "Move in spring", "status": "committed", "execution_status": "unverified",
                   "rationale": "Closer to family"}},
        {"id": "d2", "title": "", "availability": "source_unavailable", "history_complete": False, "state": None,
         "history": [{"payload": {"intent": "secret plan"}}]},
    ]
    text = mod.build_archive(export, transcripts=False)["eidolon/decisions.md"]
    assert "Move to Lisbon" in text and "committed" in text and "Closer to family" in text
    assert "current state is not available" in text and "secret plan" not in text


def test_soul_includes_appearance_from_visual_dna():
    export = make_export()
    export["character"]["visual_dna"] = {"gender": "female", "description": "Short silver hair, green coat."}
    assert "## Appearance" in mod.build_soul(export) and "silver hair" in mod.build_soul(export)
    export["character"]["visual_dna"] = {"visual_description": "Older key works too."}
    assert "Older key works too." in mod.build_soul(export)


def test_merged_messages_are_counted_and_reported(tmp_path, capsys):
    export = make_export()
    export["chats"][0]["messages"] += [msg("user", "one more"), msg("user", "and another")]
    _, stats = mod.build_sessions(export)
    assert stats["messages_merged"] == 1 and stats["messages_in_export"] == 14
    src = tmp_path / "export.json"
    src.write_text(json.dumps(export), encoding="utf-8")
    assert mod.main([str(src), "--out", str(tmp_path / "o")]) == 0
    out = capsys.readouterr().out
    assert "14 message(s) in the export" in out and "Joined 1 back-to-back message(s)" in out


def test_traits_object_renders_as_plain_text_not_json():
    export = make_export()
    export["character"]["personality_traits"] = {"tone": "warm", "traits": ["curious", "kind"], "response_style": "",
                                                 "extra": {"a": 1}}
    soul = mod.build_soul(export)
    assert "- traits: curious, kind" in soul and "- tone: warm" in soul
    assert '["curious"' not in soul and "response_style" not in soul and '- extra: {"a": 1}' in soul
    export["character"]["conversation_guidelines"] = ["Be honest", ["nested", "list"]]
    assert "- nested, list" in mod.build_soul(export)


def test_self_facts_share_the_notes_file_with_relationship_facts():
    export = {"character": {"name": "Mira"}, "memories": {"facts": [
        _fact(i, fact=f"Shared fact {i:03d} " + "s" * 70, scope="shared") for i in range(28)]},
        "character_fact_candidates": [
            {"id": f"s{i}", "fact": f"Self fact {i:03d} " + "c" * 90, "predicate": "HAS_TRAIT", "object_value": "x",
             "status": "active", "superseded_by": None} for i in range(10)]}
    _, memory_md, stats = mod.build_memory_files(export)
    assert len(memory_md) <= mod.MEMORY_FILL
    assert 3 <= stats["self_facts_in_memory"] <= 5 and stats["facts_in_memory"] >= 8
    assert memory_md.index("Shared fact") < memory_md.index("Self fact")
    assert len("\n§\n".join(e for e in memory_md.split("\n§\n") if e.startswith("Self fact"))) <= mod.MEMORY_FILL // 3


def test_self_facts_use_spare_room_when_there_are_few_other_facts():
    export = {"character": {"name": "Mira"}, "memories": {"facts": []}, "character_fact_candidates": [
        {"id": f"s{i}", "fact": f"Self fact {i:03d} " + "c" * 90, "predicate": "HAS_TRAIT", "object_value": "x",
         "status": "active", "superseded_by": None} for i in range(10)]}
    _, memory_md, stats = mod.build_memory_files(export)
    assert stats["self_facts_in_memory"] == 10 and len(memory_md) <= mod.MEMORY_FILL


def test_headings_inside_persona_text_are_nested_under_their_section():
    export = make_export()
    export["character"]["persona_definition"] = "Intro line.\n\n## Background\n\nGrew up inland.\n\n### Career\n\nPilot."
    export["character"]["visual_dna"] = {"description": "# Canonical look\n\nSilver hair.\n\n## Variations\n\nWinter coat."}
    soul = mod.build_soul(export)
    top = [line for line in soul.splitlines() if line.startswith("## ")]
    assert "## Persona" in top and "## Appearance" in top
    assert "## Background" not in top and "## Variations" not in top and "## Canonical look" not in top
    assert "### Background" in soul and "#### Career" in soul
    assert "### Canonical look" in soul and "#### Variations" in soul
    assert soul.count("\n# ") == 0 and soul.startswith("# Mira")
