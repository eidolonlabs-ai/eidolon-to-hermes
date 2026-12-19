# Instructions for AI agents

You are helping a person move their Eidolon companion into Hermes Agent with
the script in this repository. Read this whole file before running anything.

The person is usually not a developer. Explain what you are about to do in
plain language, and tell them what happened after each step.

## What this tool is

`eidolon_to_hermes.py` reads one Eidolon export file (JSON) and writes one
folder. It uses the Python standard library only, makes no network calls and
never opens a Hermes home. Everything that changes Hermes happens afterwards,
in the steps written to `IMPORT.md` inside the output folder.

```
python3 eidolon_to_hermes.py EXPORT.json --out FOLDER [--transcripts] [--force]
```

Output:

| Path | Purpose |
|---|---|
| `IMPORT.md` | The steps for this companion, with the agent name filled in. Follow it. |
| `SOUL.md` | Personality. Replaces the new Hermes agent's `SOUL.md`. |
| `memories/USER.md`, `memories/MEMORY.md` | Hermes built-in memory, entries separated by `\n§\n`. |
| `eidolon/*.md` | Full archive. Copied into the agent's home; read on demand. |
| `sessions/sessions-NNN.jsonl` | Chat history, one Hermes session per line. |
| `import_sessions.py` | Hands a sessions file to the running Hermes gateway. |

## Rules you must follow

1. **The export is private.** It holds personal conversations. Do not print
   message or fact text into your replies beyond what the person asks for. Do
   not upload it, paste it into a web service, send it to another model, or
   commit it to git. Report counts and file names, not content.
2. **Never write to Hermes's `state.db` yourself.** No `sqlite3`, no direct
   inserts. Hermes's gateway is the only writer; a direct write skips the search
   index and counters and can corrupt the store. Chats go in through
   `import_sessions.py` or the dashboard's "Import sessions" button only.
3. **Ask before changing the person's Hermes.** Creating an agent
   (`hermes profile create`), copying files into `~/.hermes/`, and importing
   chats all change their install. Say what you will do and wait for a yes.
   Converting the export into a new folder needs no confirmation.
4. **Create a new agent. Never overwrite an existing one.** Check
   `hermes profile list` first. If the name in `IMPORT.md` is already taken,
   stop and ask the person what name to use, then use that name consistently
   in every command.
5. **Do not handle their secrets.** Chatting in Hermes needs a model provider
   key. Tell the person to run `hermes -p <name> setup` themselves. Do not ask
   them to paste keys into the chat, and do not read `.env` files.
6. **Do not edit the generated memory files to add more.** They are
   deliberately filled to three quarters of Hermes's limits (2,200 characters
   for `MEMORY.md`, 1,375 for `USER.md`) so the companion can save new entries.
   Hermes refuses any save that would go over the limit.
7. **Do not invent Hermes commands.** Use the commands in `IMPORT.md` and this
   file. If one fails, read the error and check `hermes --help` before trying
   something else.

## The procedure

1. Confirm prerequisites: `python3 --version` is 3.10 or newer, and
   `hermes --version` works. Find out how Hermes is run: installed normally, or
   in Docker (`docker ps` shows a `nousresearch/hermes-agent` container).
2. Ask where the export file is. It is named like
   `companion_export_<number>.json`.
3. Convert into a new folder:
   `python3 eidolon_to_hermes.py <export> --out hermes-companion`
   Relay the report: facts in each memory file, chats and messages written,
   anything skipped.
4. Read `hermes-companion/IMPORT.md`. Tell the person what the next steps will
   change, and get their go-ahead.
5. Create the agent: `hermes profile create <name>`.
6. Copy `SOUL.md`, `memories/*.md` and the `eidolon/` folder into the agent's
   home. Standard install: `~/.hermes/profiles/<name>/`. Official Docker image:
   `/opt/data/profiles/<name>/` inside the container, which is the mounted data
   folder on the host.
7. Import each file in `sessions/` with `import_sessions.py` (see below).
8. Verify (see below), then tell the person to run `hermes -p <name> setup` if
   they have not chosen a model, and `hermes -p <name> chat` to talk.

## Importing chats

`import_sessions.py` must run with the Python that Hermes runs on, as the user
that runs Hermes, with `HERMES_HOME` set to the agent's home, while the Hermes
gateway is running.

Official Docker image (tested):

```bash
docker exec -u hermes -e HERMES_HOME=/opt/data/profiles/<name> -w /opt/hermes <container> \
  /opt/hermes/.venv/bin/python /opt/data/import_sessions.py /opt/data/sessions/sessions-001.jsonl
```

Copy `import_sessions.py` and the `sessions/` folder into the mounted data
folder first. Do not run it as root: `-u hermes` matters.

Standard install (same call, not yet tested by the authors):

```bash
HERMES_HOME=~/.hermes/profiles/<name> ~/.hermes/hermes-agent/.venv/bin/python \
  hermes-companion/import_sessions.py hermes-companion/sessions/sessions-001.jsonl
```

If that Python path does not exist, find the interpreter Hermes uses: read the
launcher with `head -5 "$(command -v hermes)"` and follow it to its Python or
virtual environment. Do not `pip install` Hermes into another environment to
make the import work.

Results to expect:

- `<file>: N imported, 0 already there` on the first run.
- `<file>: already imported, nothing changed` on a repeat. That is fine.
- `Gateway starting` or `not_ready`: the gateway is not up. Check
  `hermes -p <name> gateway status`, wait, and retry.

Fallback: `hermes -p <name> dashboard`, Sessions page, **Import sessions**. The
person clicks this themselves. Hermes marks the dashboard as being replaced, and
this route has not been tested by the authors.

## Verifying

```bash
hermes -p <name> sessions stats
hermes -p <name> sessions list
```

- Session and message totals match the script's report.
- Imported sessions have titles starting `Eidolon:` and their original dates.
- `SOUL.md` in the agent's home starts with `# <companion name>`.
- `memories/USER.md` and `memories/MEMORY.md` exist in the agent's home.

Run these with `-p <name>`. Each Hermes agent has its own `state.db`; without
`-p` you are looking at the default agent, which will show none of the chats.

## Things that are easy to get wrong

- **Whose data is whose.** `eidolon/goals.md` holds the companion's own goals
  for the relationship, not the user's goals. `eidolon/journal.md` is written
  by the companion. `eidolon/insights.md` holds the companion's readings of
  the user. `USER.md` holds facts about the user only; facts about the
  companion are in `MEMORY.md`.
- **Only current facts are exported.** Facts replaced or retired in Eidolon are
  left out on purpose. Do not go looking for them in the export to add back.
- **Counts differ slightly from Eidolon.** Back-to-back messages from the same
  speaker are merged, because Hermes requires turns to alternate. Messages with
  no text (image-only) are left out and counted in the report.
- **Memory changes need a new session.** Hermes reads the memory files when a
  session starts.
- **`--force`** writes into a non-empty folder but does not remove files from
  an earlier run. Prefer a fresh `--out` folder.

## What does not move

Voice, avatar and generated images, images inside chats, the diary and dream
cycle, and proactive messages. Hermes has no equivalent of Eidolon's goal
system; the goals are kept as a readable file only. Be honest with the person
about this, and about the fact that the companion will run on a different
engine and model and may feel different.

## If you are changing the script

- Keep it a single file with no third-party imports.
- Run `python3 -m pytest tests` before proposing a change. Tests use synthetic
  data; never add real export content to a test.
- Output must stay deterministic: the same export gives byte-identical files.
- Hermes's limits and formats are quoted in constants at the top of the
  script. Check them against the Hermes source before changing them.
