# Lucy the Owl

Lucy is a Raspberry Pi 5 owl with animated eyes, camera tracking, phone-based conversation, and servo gestures.

## Run and test

Read [README.md](README.md) for a local eye preview and the full test commands. Component setup lives in [eyes](eyes/README.md), [vision](vision/README.md), [voice](voice/README.md), and [servos](servos/README.md).

## Before you start

1. Read [docs/map.md](docs/map.md), then the notes relevant to the task.
2. The user requested one local branch, `main`, and one working copy. Keep that layout unless the user requests a different workflow.
3. Check `git status` before editing and preserve existing changes.
4. Use [servos/README.md](servos/README.md) for the assembled robot's servo IDs and protocol. The older `head/` controller has a different mapping.

## When you finish

- Update [docs/tasks.md](docs/tasks.md) for completed work.
- Record material decisions in [docs/decisions.md](docs/decisions.md).
- If work stops with remaining steps, record them in [docs/handoffs/](docs/handoffs/).
- Run the checks appropriate to the change before reporting completion.

## Scope

Keep changes focused on the requested task. Coordinate changes to other component owners' code and distinguish deployed behavior from proposed integration.
