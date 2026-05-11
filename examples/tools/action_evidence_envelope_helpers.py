"""Optional helper-layer example for Action Evidence Envelope configuration.

This example shows how to reduce risk-to-tool wiring boilerplate with
``agents.extensions.action_evidence_envelope`` while staying entirely on top of
public SDK surfaces.

It demonstrates three lanes:

- A function tool configured through the helper with approval + guardrails
- Execution tools configured with approval requirements
- A critical-risk computer-control lane that requires an explicit safety check

The helper does not enforce security by itself. It only makes policy mapping
more consistent. Sandbox boundaries remain explicit and separate.
"""

from __future__ import annotations

from typing import Any

from agents import (
    ToolInputGuardrailData,
    ToolOutputGuardrailData,
    tool_input_guardrail,
    tool_output_guardrail,
)
from agents.extensions.action_evidence_envelope import (
    ActionEvidencePolicy,
    configure_apply_patch_tool,
    configure_computer_tool,
    configure_function_tool,
    configure_shell_tool,
    requires_sandbox,
)
from agents.tool import ApplyPatchTool, ComputerTool, ShellTool


@tool_input_guardrail
def block_sensitive_path_input(data: ToolInputGuardrailData):
    """Reject helper-configured file reads that target sensitive paths."""
    arguments = data.context.tool_arguments or ""
    if "secret" in arguments.lower() or "password" in arguments.lower():
        from agents import ToolGuardrailFunctionOutput

        return ToolGuardrailFunctionOutput.reject_content(
            message="Sensitive path blocked by policy",
            output_info={"reason": "sensitive_path"},
        )

    from agents import ToolGuardrailFunctionOutput

    return ToolGuardrailFunctionOutput.allow(output_info="path_ok")


@tool_output_guardrail
def redact_sensitive_output(data: ToolOutputGuardrailData):
    """Reject helper-configured outputs that expose sensitive content."""
    text = str(data.output)
    from agents import ToolGuardrailFunctionOutput

    if "secret" in text.lower():
        return ToolGuardrailFunctionOutput.reject_content(
            message="Sensitive output blocked by policy",
            output_info={"reason": "sensitive_output"},
        )
    return ToolGuardrailFunctionOutput.allow(output_info="output_ok")


def read_workspace_note(path: str) -> str:
    """Illustrative function-tool payload used for helper configuration."""
    return f"Contents of {path}"


def fake_shell_executor(command: str, *, cwd: str | None = None) -> str:
    """Deterministic shell executor used only for configuration proof."""
    del cwd
    return f"[shell]{command}"


def confirm_sensitive_ui_action(data: Any) -> bool:
    """Explicit safety check required for critical computer actions."""
    del data
    return True


def main() -> None:
    """Show how the helper-layer maps policy to public tool surfaces."""
    print("Action Evidence Envelope Helper Example")
    print("=" * 80)

    file_read_policy = ActionEvidencePolicy(risk="high", reason="sensitive file read")
    critical_execution_policy = ActionEvidencePolicy(
        risk="critical",
        reason="filesystem or computer-control action",
    )

    workspace_reader = configure_function_tool(
        read_workspace_note,
        file_read_policy,
        tool_input_guardrails=[block_sensitive_path_input],
        tool_output_guardrails=[redact_sensitive_output],
    )
    approved_shell = configure_shell_tool(
        ShellTool(executor=fake_shell_executor),
        critical_execution_policy,
    )
    approved_patch = configure_apply_patch_tool(
        ApplyPatchTool(editor=None),  # type: ignore[arg-type]
        critical_execution_policy,
    )
    reviewed_computer = configure_computer_tool(
        ComputerTool(
            computer=None,  # type: ignore[arg-type]
            on_safety_check=confirm_sensitive_ui_action,
        ),
        critical_execution_policy,
    )

    print(f"workspace_reader.needs_approval = {workspace_reader.needs_approval}")
    print(f"approved_shell.needs_approval = {approved_shell.needs_approval}")
    print(f"approved_patch.needs_approval = {approved_patch.needs_approval}")
    print(f"critical policy requires sandbox = {requires_sandbox(critical_execution_policy)}")
    print(f"high-risk function policy requires sandbox = {requires_sandbox(file_read_policy)}")
    print(f"computer safety callback configured = {reviewed_computer.on_safety_check is not None}")


if __name__ == "__main__":
    main()
