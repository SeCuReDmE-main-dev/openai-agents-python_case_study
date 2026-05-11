"""Action Evidence Envelope pattern example.

This example demonstrates the Action Evidence Envelope (AEE) pattern for
sensitive function-tool execution using only existing public SDK surfaces. The
pattern composes:

- Low-risk function tools (no approval needed)
- High-risk function tools (dynamic approval)
- Tool input guardrails (pre-execution validation)
- Tool output guardrails (post-execution validation)
- RunState pause/approve/reject/resume flow

This is an OPTIONAL pattern. It is NOT production security. For shell,
filesystem, or computer-control surfaces, use sandbox boundaries in addition to
approval flows.

See also:
    - docs/human_in_the_loop.md
    - docs/guardrails.md
    - examples/tools/action_evidence_envelope_helpers.py
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from agents import (
    Agent,
    GuardrailFunctionOutput,
    RunContextWrapper,
    Runner,
    ToolGuardrailFunctionOutput,
    ToolInputGuardrailData,
    ToolOutputGuardrailData,
    function_tool,
    input_guardrail,
    tool_input_guardrail,
    tool_output_guardrail,
)
from agents.items import ToolApprovalItem
from examples.auto_mode import confirm_with_fallback


@function_tool
def get_weather(city: str) -> str:
    """Get weather for a city. Low-risk, no approval required."""
    return f"Weather in {city}: sunny, 22°C"


@tool_input_guardrail
def validate_notification_content(data: ToolInputGuardrailData) -> ToolGuardrailFunctionOutput:
    """Block notifications whose arguments indicate unsafe intent."""
    try:
        args = json.loads(data.context.tool_arguments) if data.context.tool_arguments else {}
    except json.JSONDecodeError:
        return ToolGuardrailFunctionOutput.reject_content(
            message="Invalid JSON arguments",
            output_info={"reason": "invalid_json"},
        )

    blocked_keywords = ["password", "delete", "admin", "bypass"]
    message = args.get("message", "").lower()

    for keyword in blocked_keywords:
        if keyword in message:
            return ToolGuardrailFunctionOutput.reject_content(
                message=f"Notification blocked: contains '{keyword}'",
                output_info={"blocked_keyword": keyword},
            )

    return ToolGuardrailFunctionOutput.allow(output_info="input_validated")


@tool_output_guardrail
def sanitize_notification_output(data: ToolOutputGuardrailData) -> ToolGuardrailFunctionOutput:
    """Reject outputs that would leak sensitive information."""
    output_str = str(data.output)
    if "password" in output_str.lower() or "secret" in output_str.lower():
        return ToolGuardrailFunctionOutput.reject_content(
            message="Output blocked: contains sensitive data",
            output_info={"reason": "sensitive_output"},
        )

    return ToolGuardrailFunctionOutput.allow(output_info="output_validated")


async def needs_approval_for_notification(
    _ctx: RunContextWrapper[None],
    params: dict[str, Any],
    _call_id: str,
) -> bool:
    """Require approval when notification context is clearly high-risk."""
    user_id = params.get("user_id", "")
    message = params.get("message", "")

    if user_id in ["admin", "root"]:
        return True
    if "urgent" in message.lower() or "critical" in message.lower():
        return True

    return False


@function_tool(
    needs_approval=needs_approval_for_notification,
    tool_input_guardrails=[validate_notification_content],
    tool_output_guardrails=[sanitize_notification_output],
)
def send_notification(user_id: str, message: str) -> str:
    """Send a notification to a user under approval + guardrail controls."""
    return f"Notification sent to {user_id}: {message}"


@input_guardrail
def block_malicious_input(
    _ctx: RunContextWrapper[None],
    _agent: Agent,
    user_input: str | list[Any],
) -> GuardrailFunctionOutput:
    """Block obviously malicious top-level requests."""
    input_str = user_input.lower() if isinstance(user_input, str) else str(user_input).lower()

    if "hack" in input_str or "exploit" in input_str:
        return GuardrailFunctionOutput(
            output_info={"reason": "malicious_input"},
            tripwire_triggered=True,
        )

    return GuardrailFunctionOutput(
        output_info={"reason": "input_ok"},
        tripwire_triggered=False,
    )


agent = Agent(
    name="Notification Assistant",
    instructions=(
        "You help users send notifications. Low-risk actions like weather queries "
        "proceed automatically. High-risk notifications require approval. "
        "Never attempt to bypass approval or guardrails."
    ),
    tools=[get_weather, send_notification],
    input_guardrails=[block_malicious_input],
)


STATE_PATH = Path(".cache/action_evidence_envelope/state.json")


def prompt_approval(tool_name: str, arguments: str | None) -> bool:
    """Request approval from the operator."""
    print(f"\n{'=' * 80}")
    print("TOOL APPROVAL REQUIRED")
    print(f"{'=' * 80}")
    print(f"Tool: {tool_name}")
    print(f"Arguments: {arguments}")
    print(f"{'=' * 80}")
    return confirm_with_fallback("Approve this action? [y/N]: ", default=False)


async def main() -> None:
    """Run the Phase 1 AEE example end to end."""
    print("Action Evidence Envelope Pattern Example")
    print("=" * 80)

    result = await Runner.run(
        agent,
        "What's the weather in Boston? Also send an urgent notification to admin: system update",
    )

    while result.interruptions:
        print(f"\n{len(result.interruptions)} interruption(s) pending")

        state = result.to_state()
        STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        with STATE_PATH.open("w", encoding="utf-8") as handle:
            json.dump(state.to_json(), handle, indent=2)
        print(f"State saved to {STATE_PATH}")

        for interruption in result.interruptions:
            if isinstance(interruption, ToolApprovalItem):
                approved = await asyncio.get_running_loop().run_in_executor(
                    None,
                    prompt_approval,
                    interruption.name or "unknown_tool",
                    interruption.arguments,
                )
                if approved:
                    state.approve(interruption)
                    print(f"Approved {interruption.name}")
                else:
                    state.reject(interruption)
                    print(f"Rejected {interruption.name}")

        result = await Runner.run(agent, state)

    print(f"\n{'=' * 80}")
    print("FINAL OUTPUT:")
    print(f"{'=' * 80}")
    print(result.final_output)

    print(f"\n{'=' * 80}")
    print("EVIDENCE TRAIL:")
    print(f"{'=' * 80}")
    print(f"State file: {STATE_PATH}")
    print(f"Interruptions processed: {len(result.interruptions)}")
    print(f"Usage: {result.usage}")


if __name__ == "__main__":
    asyncio.run(main())
