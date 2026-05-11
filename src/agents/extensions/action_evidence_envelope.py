"""Action Evidence Envelope — optional helper-layer over public tool APIs.

Phase 2 helper module that maps risk policy onto existing public SDK surfaces
without patching runtime behavior.  All helpers return or mutate standard
public tool objects (FunctionTool, ShellTool, ApplyPatchTool, ComputerTool).

This module lives under ``agents.extensions`` to signal it is optional and
additive.  It does **not** appear in the top-level ``agents`` namespace.

See Also:
    - ``examples/tools/action_evidence_envelope.py`` — approval + guardrail pattern
    - ``examples/tools/action_evidence_envelope_helpers.py`` — helper-layer usage
    - ``docs/human_in_the_loop.md`` — approval / interruption flow
    - ``docs/guardrails.md`` — tool guardrail composition
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from ..exceptions import UserError
from ..tool import (
    ApplyPatchTool,
    ComputerTool,
    FunctionTool,
    ShellTool,
    function_tool,
)
from ..tool_guardrails import ToolInputGuardrail, ToolOutputGuardrail

# ---------------------------------------------------------------------------
# Public types
# ---------------------------------------------------------------------------

ActionRisk = Literal["low", "medium", "high", "critical"]
"""Risk level for a tool action."""


@dataclass(frozen=True)
class ActionEvidencePolicy:
    """Policy that maps a risk level onto tool-configuration defaults.

    Every field can be overridden explicitly when calling a ``configure_*``
    helper.  The helpers use these defaults only when the caller does not
    supply a more specific value.
    """

    risk: ActionRisk
    """The assessed risk level for the action."""

    approval_required: bool | None = None
    """Override for ``needs_approval``.  ``None`` means *derive from risk*."""

    sandbox_required: bool = False
    """Whether the action should run inside a sandbox boundary."""

    allow_output_redaction: bool = True
    """Whether output guardrails may redact / rewrite tool output."""

    reason: str | None = None
    """Human-readable reason for the assigned risk level."""


# ---------------------------------------------------------------------------
# Risk → default derivation
# ---------------------------------------------------------------------------

_RISK_DEFAULTS: dict[ActionRisk, dict[str, bool]] = {
    "low": {"approval_required": False, "sandbox_required": False},
    "medium": {"approval_required": False, "sandbox_required": False},
    "high": {"approval_required": True, "sandbox_required": False},
    "critical": {"approval_required": True, "sandbox_required": True},
}


def _resolve_approval(policy: ActionEvidencePolicy) -> bool:
    """Return the effective ``needs_approval`` value for *policy*."""
    if policy.approval_required is not None:
        return policy.approval_required
    return _RISK_DEFAULTS[policy.risk]["approval_required"]


def _resolve_sandbox(policy: ActionEvidencePolicy) -> bool:
    """Return the effective sandbox requirement for *policy*."""
    if policy.sandbox_required:
        return True
    return _RISK_DEFAULTS[policy.risk]["sandbox_required"]


# ---------------------------------------------------------------------------
# Public helpers
# ---------------------------------------------------------------------------


def requires_sandbox(policy: ActionEvidencePolicy) -> bool:
    """Return ``True`` when *policy* demands a sandbox boundary.

    This is a pure predicate — it does **not** create or configure a sandbox.
    Pair critical-risk tools with existing ``SandboxRunConfig`` /
    ``SandboxAgent`` examples when this returns ``True``.
    """
    return _resolve_sandbox(policy)


def configure_function_tool(
    tool: Callable[..., Any] | FunctionTool,
    policy: ActionEvidencePolicy,
    *,
    tool_input_guardrails: list[ToolInputGuardrail[Any]] | None = None,
    tool_output_guardrails: list[ToolOutputGuardrail[Any]] | None = None,
) -> FunctionTool:
    """Configure a function tool from *policy*.

    Parameters
    ----------
    tool:
        Either a plain callable (wrapped via ``function_tool(...)``) or an
        already-built ``FunctionTool`` instance.
    policy:
        Risk policy whose defaults drive ``needs_approval``.
    tool_input_guardrails:
        Optional input guardrails attached to the tool.
    tool_output_guardrails:
        Optional output guardrails attached to the tool.

    Returns
    -------
    FunctionTool
        A configured tool ready to be passed to ``Agent(tools=[...])``.
    """
    approval = _resolve_approval(policy)

    if isinstance(tool, FunctionTool):
        # Clone via the public dataclass replace path — never reach into
        # private fields.  We only override the fields that the policy or
        # caller explicitly controls.
        overrides: dict[str, Any] = {"needs_approval": approval}
        if tool_input_guardrails is not None:
            overrides["tool_input_guardrails"] = tool_input_guardrails
        if tool_output_guardrails is not None:
            overrides["tool_output_guardrails"] = tool_output_guardrails
        return dataclasses.replace(tool, **overrides)

    # Raw callable path — wrap from scratch.
    return function_tool(
        tool,
        needs_approval=approval,
        tool_input_guardrails=tool_input_guardrails,
        tool_output_guardrails=tool_output_guardrails,
    )


def configure_shell_tool(
    tool: ShellTool,
    policy: ActionEvidencePolicy,
) -> ShellTool:
    """Configure an existing ``ShellTool`` from *policy*.

    Only ``needs_approval`` is touched.  The helper does **not** auto-create
    ``on_approval`` callbacks or silently make the shell safe when
    ``policy.sandbox_required`` is ``True`` — use :func:`requires_sandbox` to
    inspect that requirement and pair with an explicit sandbox boundary.
    """
    approval = _resolve_approval(policy)

    # Only escalate — never downgrade an already-stricter setting.
    if approval and not tool.needs_approval:
        tool.needs_approval = True

    return tool


def configure_apply_patch_tool(
    tool: ApplyPatchTool,
    policy: ActionEvidencePolicy,
) -> ApplyPatchTool:
    """Configure an existing ``ApplyPatchTool`` from *policy*.

    Only ``needs_approval`` is touched.  No hidden patch filtering is applied.
    """
    approval = _resolve_approval(policy)

    if approval and not tool.needs_approval:
        tool.needs_approval = True

    return tool


def configure_computer_tool(
    tool: ComputerTool[Any],
    policy: ActionEvidencePolicy,
) -> ComputerTool[Any]:
    """Configure an existing ``ComputerTool`` from *policy*.

    For ``critical`` risk the tool **must** already have an ``on_safety_check``
    callback or one must be supplied.  If neither is present a ``UserError`` is
    raised.  The helper never fabricates a safety callback automatically.
    """
    if policy.risk == "critical":
        if tool.on_safety_check is None:
            raise UserError(
                "ComputerTool with critical risk requires an on_safety_check "
                "callback.  Pass one when constructing the ComputerTool or set "
                "it before calling configure_computer_tool."
            )

    return tool
