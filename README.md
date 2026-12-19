# Move your Eidolon companion to Hermes Agent

This script takes the export file you download from Eidolon and turns it into a
folder that [Hermes Agent](https://github.com/NousResearch/hermes-agent) can use:
your companion's personality, what they know about you, and your chat history.

It is a one-time move. Nothing syncs back to Eidolon.

- One Python file, no packages to install.
- Runs on your own computer. It never connects to the internet and never sends
  your data to an AI model.
- It only writes a new folder. It does not touch Hermes; you copy things in
  yourself, following the steps below.

## What moves and what doesn't

| Moves to Hermes | Stays behind |
|---|---|
| Personality (name, persona, conversation style, appearance description) | Voice |
| The most important facts about you and about the two of you | Avatar and generated images |
| What your companion established about themself | Images inside chats (the text of each message moves) |
| Every current fact, as a readable archive | The diary and dream cycle (past entries move; new ones are not written) |
| Your companion's summary of you, journal, goals, insights and remembered moments | Proactive messages |
| Decisions you recorded | Eidolon's goal system (the goals move as a readable file only) |
| Chat history, with original dates, searchable in Hermes | |

Hermes is a different kind of app. Your companion will have the same
personality text and the same memories to draw on, but they will be running on
Hermes's engine and whichever AI model you choose there, so expect them to feel
somewhat different.

## Before you start

You need:

- **Python 3.10 or newer.** Check with `python3 --version`.
- **Hermes Agent v0.23.3 or newer, installed and working.** Check with
  `hermes --version`. This was tested on v1.0.7. See the
  [Hermes install guide](https://hermesagent.com/docs/).

  The chat import helper needs v0.23.3 or newer. On an older Hermes, update
  first (`hermes update`), or use the dashboard route in Step 3, which exists
  in older versions but has not been tested.

## Step 1: Download your export from Eidolon

1. Open Eidolon and go to your companion's settings page.
2. Find the **Integrations & Data** section.
3. Under **Export Companion Data**, request the export, wait for it to finish,
   then click **Download Archive**. Download it straight away: the link only
   lasts a few minutes. You can export each companion once per hour.

You get a file named like `companion_export_1234567890.json`. It contains your
private conversations, so keep it somewhere safe and do not share it.

## Step 2: Convert it

Download [`eidolon_to_hermes.py`](eidolon_to_hermes.py) from this page (or clone
the repository), then run:

```bash
python3 eidolon_to_hermes.py companion_export_1234567890.json --out hermes-companion
```

Use your own file name in place of `companion_export_1234567890.json`.

The script prints a short report and creates a folder called `hermes-companion`:

```
hermes-companion/
  IMPORT.md              your personal step-by-step guide (start here)
  SOUL.md                your companion's personality
  memories/USER.md       the most important facts about you
  memories/MEMORY.md     your companion's notes: facts about the two of you and about themself
  eidolon/               the full archive (see "What is in the archive" below)
  sessions/              your chat history, ready for Hermes to import
  import_sessions.py     a small helper that hands the chats to Hermes
```

## Step 3: Put it into Hermes

Open `hermes-companion/IMPORT.md`. It has the exact commands for your companion,
with their name already filled in. In short:

1. **Create a new Hermes agent** for your companion:

   ```bash
   hermes profile create mira
   ```

   (`IMPORT.md` shows the right name. The examples here use `mira`.)

2. **Copy three things** from `hermes-companion` into the new agent's folder,
   which is normally `~/.hermes/profiles/mira/`: the file `SOUL.md`, the folder
   `memories`, and the folder `eidolon`.

   ```bash
   cp hermes-companion/SOUL.md ~/.hermes/profiles/mira/SOUL.md
   cp hermes-companion/memories/*.md ~/.hermes/profiles/mira/memories/
   cp -R hermes-companion/eidolon ~/.hermes/profiles/mira/eidolon
   ```

3. **Import your chats.** Hermes must be running. Pick the way that matches how
   you run Hermes:

   **Hermes in Docker (official image):** copy the helper and the chats into
   Hermes's data folder, then run the helper inside the container.

   ```bash
   docker exec -u hermes -e HERMES_HOME=/opt/data/profiles/mira -w /opt/hermes <container> \
     /opt/hermes/.venv/bin/python /opt/data/import_sessions.py /opt/data/sessions/sessions-001.jsonl
   ```

   **Hermes installed normally:** run the helper with the Python that Hermes
   itself uses. On a standard install that is usually
   `~/.hermes/hermes-agent/.venv/bin/python`.

   ```bash
   HERMES_HOME=~/.hermes/profiles/mira ~/.hermes/hermes-agent/.venv/bin/python \
     hermes-companion/import_sessions.py hermes-companion/sessions/sessions-001.jsonl
   ```

   **Or use the Hermes dashboard:** run `hermes -p mira dashboard`, open the
   Sessions page, click **Import sessions** and choose the file in `sessions/`.

   If you have more than one file in `sessions/`, import each of them.

4. **Start talking:**

   ```bash
   hermes -p mira chat
   ```

## What is in the archive

The `eidolon/` folder is everything your companion can look up later. Each file
starts with a line saying whose point of view it holds, so your companion does
not mix them up.

| File | What it is |
|---|---|
| `overview.md` | Your companion's own summary of you. The best single overview. Not every companion has one; if yours does not, the file says so. |
| `facts.md` | Facts still held to be true, grouped: about you, about the two of you, about your companion. |
| `companion_facts.md` | What your companion said about themself in chat, split into "Established" and "Mentioned in passing". |
| `decisions.md` | Decisions you discussed or recorded. |
| `goals.md` | Your **companion's** goals for the relationship, not your goals. Your own goals are in `facts.md`. |
| `insights.md` | Your companion's impressions of you. Impressions, not facts. |
| `journal.md` | Your companion's diary entries, dreams and musings. Dreams and musings are fiction or reflection, not events. |
| `episodic.md` | Remembered moments, kept for searching. Many repeat the chats or the journal. |
| `transcripts/` | Every chat as a readable file (only with `--transcripts`). |

These meanings come from Eidolon's own description of the export format, copied
here as [`docs/eidolon-export-format.md`](docs/eidolon-export-format.md).

## Check that it worked

```bash
hermes -p mira sessions stats
```

The session and message totals should match the ones in the script's report.
Your old chats appear in `hermes -p mira sessions list` with titles starting
`Eidolon:`.

Always include `-p mira` (your agent's name). Each Hermes agent keeps its own
history, so without it you are looking at a different agent and will see none
of the imported chats.

## How well tested is this?

Tested:

- Converting eleven real exports, from 6 messages to about 1,350, with session and
  message totals checked against Hermes after each import.
- Installing into a fresh Hermes v1.0.7 running in the official Docker image
  (`nousresearch/hermes-agent`) using the Docker command above. All chats
  arrived with their original dates and message counts.
- The memory files load in Hermes without errors.

Not yet tested:

- The "Hermes installed normally" command above. It makes the same call as the
  Docker one, but the location of Hermes's Python can differ between installs.
- Hermes versions other than v1.0.7. The minimum of v0.23.3 comes from reading
  Hermes's source history, not from running it.
- The dashboard's **Import sessions** button. Hermes marks the dashboard as
  being replaced, so this route may go away.
- Very large histories (tens of thousands of messages). The script splits them
  to fit Hermes's limits, but that has only been tested with made-up data.

If something does not work for you, please open an issue. Do not attach your
export file.

## Good to know

- **Why only some facts are in the memory files.** Hermes keeps its built-in
  memory small (about 2,200 and 1,375 characters). The script puts the most
  important facts there, leaves room for your companion to learn new things,
  and puts everything else in `eidolon/facts.md`, which your companion can read
  when needed.
- **What goes where.** `USER.md` holds facts about you only. `MEMORY.md` holds
  a short pointer to the archive, facts about the two of you and about your
  companion, and what your companion established about themself (up to about a
  third of the file, more if there is room). If your companion has no facts
  about you, `USER.md` is empty; that is fine.
- **The message count is usually a little lower than in Eidolon.** Hermes needs
  speakers to take turns, so back-to-back messages from the same speaker are
  joined into one (no text is lost). Messages with no text, such as image-only
  ones, and chats with no text at all are left out. A chat that your companion
  started gets a one-line placeholder at the top. The report lists each of
  these with a count.
- **Only current facts move.** Facts that were replaced, ended or disputed in
  Eidolon are left out. Your name and facts you confirmed yourself are placed
  first.
- **Not used:** Eidolon's bookkeeping about where each fact came from, and
  earlier versions of the overview.
- **Running the chat import twice is safe** with the helper: it tells you the
  file was already imported and changes nothing.
- **Your companion's name is not allowed in Hermes?** Hermes refuses a few
  names (for example `test`, `chat`, `model`). The script adds `-companion` to
  the agent name in that case and uses it throughout `IMPORT.md`.

## Options

```
python3 eidolon_to_hermes.py EXPORT.json --out FOLDER [--transcripts] [--force]
```

| Option | What it does |
|---|---|
| `--out FOLDER` | Where to write. The folder must be empty or not exist yet. |
| `--transcripts` | Also write every chat as a readable text file in `eidolon/transcripts/`. |
| `--force` | Write into a folder that is not empty. Files from an earlier run that the new run does not produce are left in place. |

## Troubleshooting

| You see | What to do |
|---|---|
| `is not empty (pass --force to write into it)` | Choose a new `--out` folder, or add `--force`. |
| `is not a valid export file` | Make sure you passed the `.json` file downloaded from Eidolon, and that the download finished. |
| `hermes profile create` says the name already exists | You already have a Hermes agent with that name. Pick another name and use it in place of the one in `IMPORT.md` in every command. Do not copy files into the existing agent. |
| `hermes: command not found` | Hermes is not installed or not on your PATH. See the Hermes install guide. |
| `Gateway ... not_ready` or `Gateway starting` when importing chats | Hermes's gateway is not running yet. Start Hermes, wait a few seconds and try again. In Docker, make sure you used `-u hermes`. |
| The helper fails with an error about `session.mutate` or an unknown operation | Your Hermes is older than v0.23.3. Run `hermes update`, or use the dashboard route. |
| `No module named 'hermes_cli'` | The helper was run with the wrong Python. Use the Python that Hermes itself runs on. |
| Your companion does not seem to know something | Ask them to look in the `eidolon` folder, or check that you copied it into the agent's folder. |

## Getting help from an AI coding agent

If you use a coding agent (Claude Code, Codex, Cursor, Hermes itself, and so
on), open this folder with it and ask it to help you move your companion.
[`AGENTS.md`](AGENTS.md) tells the agent how this tool works and what it must
be careful about.

## For developers

```bash
python3 -m pytest tests
```

The tests use made-up data only.

## License

[MIT](LICENSE).
