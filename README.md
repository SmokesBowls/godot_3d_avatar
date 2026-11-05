# godot_3d_avatar

## Canonical development launch

Run:

```bash
./launch_dragon3d.sh
```

One invocation opens two sibling views of this project at the same time:

```text
launch_dragon3d.sh
    ├── Godot editor (`--editor`)
    │     └── Hermes Editor Dragon
    └── existing `runtime_composition.py`
          ├── presence authority
          ├── Hermes runtime mailbox worker
          └── live 3D game
```

The editor is a sidecar. It does not start or duplicate EngAIn runtime
services. The composed runtime remains the authoritative live Dragon body.
Do not press Play/F6 expecting another authoritative runtime: that creates a
bare game process without the composed services, and mailbox submission from
it correctly fails `LISTENER_ABSENT`.

### Lifecycle

- Closing only the editor leaves the composed runtime running.
- Closing only the game/runtime leaves the editor running.
- The launcher remains alive until both siblings have closed.
- After saving an edit, use **Restart Composed Runtime** in the Hermes editor
  dock. It asks the still-running launcher to replace only its owned runtime
  branch; the editor and native Hermes Editor session remain open.
- The restart control also works after the runtime window has already closed.
  It fails closed if this editor was not opened by `launch_dragon3d.sh`.
- Ctrl+C or SIGTERM sent to the launcher cleanly terminates and reaps the
  composed runtime first, then the editor.
- If runtime composition fails to start, the editor remains available; after
  the editor closes, the launcher returns the runtime failure status.

A bare `godot --path .` is not the canonical runtime launch because it skips
`runtime_composition.py` and its fail-closed readiness path. Play/F6 remains a
bare preview path; use **Restart Composed Runtime** for the authoritative edit,
save, and rerun loop.

## Scene-understanding channels

The Runtime Dragon and Editor `@tool` lane provide independent evidence:

```text
@dragon -> current rendered pixels -> visual/perceptual truth
@tool   -> scene + correlated runtime artifacts -> structural/runtime truth
EngAIn  -> compares the independently obtained observations
```

The evidence boundary, `VIOLET-7319` baseline, Editor session-continuity
observation, and blind-relocation freshness test are documented in
[`DRAGON_SCENE_UNDERSTANDING_CHANNELS.md`](DRAGON_SCENE_UNDERSTANDING_CHANNELS.md).

## Local Dragon transcript and audit scratchpad

Default directory: `~/.local/state/engain/dragon3d/audit` (or
`$XDG_STATE_HOME/engain/dragon3d/audit`). Override it for both launcher children
with `ENGAIN_DRAGON_AUDIT_DIR=/absolute/local/path ./launch_dragon3d.sh`.
The sink refuses directories inside this source checkout. No provider/model,
session binding, execution mode, or EngAIn configuration is changed.

- `dragon_latest_response.txt`: only the latest clean accepted reply. Open,
  select all, copy, paste. No labels, IDs, JSON envelope or appended metadata.
- `dragon_responses.txt`: append-only history, with a plain separator between
  full replies. No timestamps or technical headers mixed into the prose.
- `dragon_diagnostics.log`: timestamped technical records: request bodies,
  report results, failures, warnings, delivery/retry outcomes and correlation.
- `dragon_events.jsonl`: structured `engain.dragon_audit.v1` audit events with
  UTC timestamps, available native/shared session, request, report and turn IDs.

Conversation is recorded only after the existing Godot correlation/acceptance
checks, or when the existing display-only lane consumes a Dragon report
reaction. HUD redisplay does not write another response. JSON-wrapped reactions
are projected to `narrative_response` for these local files only; the existing
conversation payload, HUD signals, continuity ledger and session behavior are
unchanged. Clean replies also print as `[DRAGON_RESPONSE] ...` in Godot Output.
Known adapter-error responses are technical events, not conversational history.

Response text is preserved without length caps or summaries, except removal of
editor directives/explicit hidden-reasoning blocks and redaction of recognizable
credentials. Only allowlisted technical fields are stored; no prompts, model
analysis/reasoning fields, environment dumps or authentication files are copied.
Redaction covers common credential forms, not every possible unlabeled secret;
these are private local files, not a publication-safe export.

A private `.dragon_audit.sqlite3` receipt index and `.dragon_audit.lock` live
beside the four files. Keep them together for restart-safe duplicate prevention.
Deduplication uses session plus request/report identity, not reply text: two
distinct turns saying the same thing are both retained. Writers serialize
appends and recover interrupted partial writes without truncating history;
latest-response replacement is atomic. New files are mode 0600, the audit
directory is mode 0700. Lock waits are bounded. A write failure emits
`DRAGON_AUDIT_WARNING` without rejecting a reply or retrying tools/sessions.
Failed writes cannot be promised durable; pending receipts recover on the next
audit call. The sink does not backfill earlier sessions or invent old replies.

Focused verification (no cloud/model calls or production mailbox writes):
`python -m pytest -q tests/test_dragon_audit.py tests/test_dragon_audit_integration.py`
The report-filing proofs use bubblewrap with a private mailbox and writable XDG
directories. Other proofs use temporary audit files and headless Godot.
