# Phase 1 Implementation Plan: Action Evidence Envelope Pattern

This ExecPlan is a living document for Phase 1 of the Action Evidence Envelope RFC.

## Purpose / Big Picture

Phase 1 proves the Action Evidence Envelope pattern using only existing public SDK surfaces. After this change, developers can:

- See a working example of composing `needs_approval`, tool guardrails, and `RunState` pause/resume
- Understand the pattern through updated documentation
- Validate the approach through a deterministic test

No runtime changes, no new dependencies, no new public APIs.

## Progress

- [ ] Create example file: `examples/tools/action_evidence_envelope.py`
- [ ] Update docs: `docs/human_in_the_loop.md` - add AEE pattern section
- [ ] Update docs: `docs/guardrails.md` - add AEE composition note
- [ ] Update docs: `docs/examples.md` - list new example
- [ ] Create test: `tests/test_action_evidence_envelope.py`
- [ ] Run validation: `make format`, `make lint`, `make typecheck`, `make tests`, `make build-docs`
- [ ] Commit changes
- [ ] Push branch to fork
- [ ] Open fork PR
- [ ] Request/trigger bot reviews
- [ ] STOP after bot reviews arrive

## Surprises & Discoveries

(None yet - implementation in progress)

## Decision Log

- **Decision**: Keep example focused on function tools only (not shell/computer/apply-patch)
  **Rationale**: Phase 1 scope is docs+example+test; shell/computer surfaces need sandbox discussion which is Phase 2
  **Date/Author**: 2026-05-11, Jean-Sebastien Beaulieu

- **Decision**: Use deterministic fake model for test
  **Rationale**: Avoids API calls, ensures reproducible test
  **Date/Author**: 2026-05-11, Jean-Sebastien Beaulieu

## Outcomes & Retrospective

(To be completed after implementation)

## Context and Orientation

### Key Files

- **Example**: `examples/tools/action_evidence_envelope.py` (new)
- **Docs**: 
  - `docs/human_in_the_loop.md` (edit: add AEE pattern section)
  - `docs/guardrails.md` (edit: add composition note)
  - `docs/examples.md` (edit: list new example)
- **Test**: `tests/test_action_evidence_envelope.py` (new)

### Pattern Summary

The Action Evidence Envelope pattern composes:
1. Low-risk function tools (no approval)
2. High-risk function tools (`needs_approval=True`)
3. Tool input guardrails (pre-execution validation)
4. Tool output guardrails (post-execution validation)
5. `RunState.approve()` / `reject()` for pause/resume flow

Sandbox boundaries are mentioned as the stronger isolation for shell/filesystem/computer surfaces, but not deeply implemented in Phase 1.

## Plan of Work

### Step 1: Create Example File

Create `examples/tools/action_evidence_envelope.py` demonstrating:

- Low-risk tool: `get_weather(city)` - no approval needed
- High-risk tool: `send_notification(user_id, message)` - needs approval
- Tool input guardrail: validate notification content
- Tool output guardrail: sanitize output
- RunState pause/approve/resume flow
- Clear comments explaining this is a pattern example, not production security

### Step 2: Update `docs/human_in_the_loop.md`

Add section after "Example: pause, approve, resume":

- Title: "Action Evidence Envelope Pattern"
- Explain: optional pattern for composing approval + guardrails + RunState
- Show minimal code snippet
- State limitations: function tools only, sandbox needed for stronger boundaries
- Link to example file

### Step 3: Update `docs/guardrails.md`

Add note in "Tool guardrails" section:

- Explain composition with `needs_approval`
- Reference AEE pattern
- Clarify function-tool scope vs. other tool surfaces

### Step 4: Update `docs/examples.md`

Add entry under "basic" or "tools" category for the new example.

### Step 5: Create Test

Create `tests/test_action_evidence_envelope.py`:

- Use fake model from `tests/fake_model.py`
- Deterministic test (no API calls)
- Verify: tool with approval creates interruption, state serialization works, resume after approve
- Keep test small and focused

### Step 6: Validation

Run:
```bash
make format
make lint
make typecheck
make tests
make build-docs
```

Report results.

### Step 7: Git Workflow

```bash
git add <files>
git commit -m "docs+examples: add Action Evidence Envelope pattern (Phase 1)"
git push <fork-remote> phase-one
```

### Step 8: Open PR

Create fork PR with:
- Title: "docs+examples: Action Evidence Envelope pattern (Phase 1 RFC)"
- Description: Link to RFC, explain Phase 1 scope, list deliverables
- Request bot reviews

### Step 9: STOP

After bot reviews arrive, stop and wait for human review of findings.
