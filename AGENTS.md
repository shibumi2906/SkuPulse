# SkuPulse development protocol

[SPEC.md](SPEC.md) v1.1 is authoritative. [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md) records the current stage and verified results.

- Before editing, read both documents and check Git status, existing changes, stage dependencies and previous checks.
- Execute only the requested stage from §18. For “next stage,” select the first unfinished stage through Stage 10. Resolve its blockers before proceeding. Stages 11 and 12 require explicit instructions.
- Mark the stage IN_PROGRESS before changes. Follow the checklist in order, update docs and OpenAPI, add and run mandatory tests and regressions, and fix confirmed defects within the stage.
- Record checklist IDs, UTC date, commands, PASS/FAIL/SKIP with reasons, files and migrations, open defects and the exact resume action. Mark DONE only after mandatory acceptance checks pass. Mark BLOCKED if a required check cannot run.
- Use specification defaults. Obtain approval for changes to architecture, stack or scope and record substantial decisions in an ADR.
- Keep code, UI, README and integration messages in English. Preserve user changes and real data. Add migrations after applied revisions. Commit, push and deploy only with separate authorization. Stop after the requested stage.
