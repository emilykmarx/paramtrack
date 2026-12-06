---
name: findusecases
description: Find real-world use cases for a run's message paths in a fresh background agent - web examples (GitHub issues, forums, troubleshooting docs) where someone asks or answers a question about messages on a path and the config parameters that influence them (paths/message_paths_influence.txt). Use when asked to find use cases / web examples for the paths, or to run the use-case prompt.
---

# findusecases

Runs [brief.md](brief.md) (the user's prompt; edit it there, not here) in a **fresh background agent** (the Agent
tool, `general-purpose`, `run_in_background: true`), so it works only from the files the brief names. It searches the
web, so it needs WebSearch/WebFetch (or the `web-fetch` agent).

## 1. Gather the inputs
- **Run:** default the current full run (memory's next-full-run note; 2026-12-01-all6-nolibs as of 2026-12-05).
  `{paths_dir}` is `<run>/paths/`, which must have `message_paths.txt`, `message_paths_influence.txt`,
  `sample_path_lengths.md` and `sample_path_ends.md` (scripts/derive.sh's paths step; check they're from the current
  code, e.g. newer than comptool/message_paths.py and comptool/path_influence.py).
- `{n_paths}`: the number of lines of `message_paths.txt`.
- `{indirect_paths}`: the paths (line numbers) whose "indirect" parameters the agent may use: those whose indirect
  influence comes from calls in the same request, not from another client's request with the same concrete path
  (PATHS.md, decision 8 and "Influence on a path"). As of 2026-12-05 on all6-nolibs the user chose
  `42, 44, 45, 46, 10 and 54`; for another run or regenerated paths, ask the user.
- **Output directory** `{out}`: default `<run>/paths/use_cases/`. If it exists and isn't empty, ask the user whether
  this is a continuation (then tell the agent to read its own log there first and not repeat its work).

Use absolute paths.

## 2. Launch
Write the brief with its `{placeholders}` filled to `{out}/brief.md` (check none is left: `grep -n '{[a-z_]*}'`), and
launch the agent with a prompt that points at that file. Tell the user it's running and where its outputs and progress
log go; then wait for the completion notification (don't poll).

## 3. Monitor
- Early check: once the progress log appears in `{out}`, read its start to confirm it read the four files and is
  picking paths from message_paths_influence.txt.
- If it's clearly taking longer than the user expects, or the log stops changing, look at the log and tell the user.

## 4. When it reports
- **A question** (its final message starts with `QUESTION:`): relay the questions to the user verbatim and send their
  answers back with SendMessage to the same agent. Don't answer them yourself unless the user says so.
- **Done:** spot-check before relaying:
  - every example names a line of `message_paths.txt`, and its parameters are listed for that path in
    `message_paths_influence.txt` (direct, or indirect on `{indirect_paths}` only);
  - open two or three of its links (WebFetch or the `web-fetch` agent) and check they discuss what the example says;
  - the brief's coverage list (6 modules' parameters and messages, the four behaviors, an indirect path, 3 paths
    longer than 4, the three purposes): which items are met, and which the agent says it couldn't meet.
  Then write `{out}/paths.md`, each example's paths laid out as the sample files are (its headings' path numbers:
  "Path 18 (length 5; also 19-21)"), and `{out}/paths_influence.md`, the same paths with their blocks of
  message_paths_influence.txt, with `scripts/paths_md.py <run>/paths/message_paths.txt {out}/examples.md` (from the
  run's paths/ files alone: comptool/path_format.py converts between the two layouts; no graph).
  Then relay: how many examples over how many paths, the coverage, the examples it was unsure of, and anything the
  spot-checks found.
