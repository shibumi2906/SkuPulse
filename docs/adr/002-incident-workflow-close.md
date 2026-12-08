# ADR 002 — Manual incident workflow close

Date 2026-12-06. Status accepted.

## Context

SPEC v1.1 §18 requires a browser resolve flow in stage 4. §10 distinguishes closing the operator workflow from confirming business recovery. §14 lists no general-purpose action for manual close.

## Decision

The incident actions API exposes `CLOSE_WORKFLOW` in stage 4. The action requires a current version and a nonblank reason. It changes the workflow to `DONE`, records `WORKFLOW_CLOSED` in the incident timeline and writes an audit event. The existing business episode remains active.

A later fresh and healthy evaluation can resolve the episode and records a separate `RESOLVED` event. Only confirmed resolution produces a resolve delivery intent. A new occurrence after resolution starts a new episode.
