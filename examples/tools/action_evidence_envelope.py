"""Action Evidence Envelope pattern example.

This example demonstrates the Action Evidence Envelope (AEE) pattern for sensitive tool execution
using only existing public SDK surfaces. The pattern composes:

- Low-risk function tools (no approval needed)
- High-risk function tools (needs_approval=True)
- Tool input guardrails (pre-execution validation)
- Tool output guardrails (post-execution validation)
- RunState pause/approve/reject/resume flow

This is an OPTIONAL pattern. It is NOT production security. For shell/filesystem/computer
surfaces, use sandbox boundaries in addition to approval flows.

See: docs/human_in_the_loop.md and docs/guardrails.md for more details.
"""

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

# =============================================================================
# LOW-RISK TOOL: No approval needed
# =============================================================================


@function_tool
def get_weather(city: str) -> str:
    """Get weather for a city. Low-risk, no approval required."""
    return f"Weather in {city}: sunny, 22°C"


# =============================================================================
# HIGH-RISK TOOL: Requires approval + guardrails
# =============================================================================


@tool_input_guardrail
def validate_notification_content(data: ToolInputGuardrailData) -> ToolGuardrailFunctionOutput:
    """Input guardrail: block notifications with sensitive keywords."""
    try:
        args = json.loads(data.context.tool_arguments) if data.context.tool_arguments else {}
    except json.JSONDecodeError:
        return ToolGuardrailFunctionOutput.reject_content(
            message="Invalid JSON arguments",
            output_info={"reason": "invalid_json"},
        )

    # Block sensitive operations
    blocked_keywords = ["password", "delete", "admin", "bypass"]
    message = args.get("message", "").lower()

    for keyword in blocked_keywords:
        if keyword in message:
            return ToolGuardrailFunctionOutput.reject_content(
                message=f"Notification blocked: contains '{keyword}'",
                output_info={"blocked_keyword": keyword},
            )

    return ToolGuardrailFunctionOutput(output_info="input_validated")


@tool_output_guardrail
def sanitize_notification_output(data: ToolOutputGuardrailData) -> ToolGuardrailFunctionOutput:
    """Output guardrail: ensure notification output doesn't leak sensitive data."""
    output_str = str(data.output)

    # Block if output contains sensitive patterns
    if "password" in output_str.lower() or "secret" in output_str.lower():
        return ToolGuardrailFunctionOutput.reject_content(
            message="Output blocked: contains sensitive data",
            output_info={"reason": "sensitive_output"},
        )

    return ToolGuardrailFunctionOutput(output_info="output_validated")


async def needs_approval_for_notification(
    _ctx: RunContextWrapper[None],
    params: dict[str, Any],
    _call_id: str,
) -> bool:
    """Dynamic approval: require approval for high-risk notifications."""
    # Require approval for certain users or message types
    user_id = params.get("user_id", "")
    message = params.get("message", "")

    # High-risk conditions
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
    """Send a notification to a user. High-risk, requires approval and guardrails."""
    return f"Notification sent to {user_id}: {message}"


# =============================================================================
# AGENT SETUP
# =============================================================================


@input_guardrail
def block_malicious_input(
    _ctx: RunContextWrapper[None],
    _agent: Agent,
    user_input: str | list[Any],
) -> GuardrailFunctionOutput:
    """Agent-level input guardrail: block obviously malicious requests."""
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


# =============================================================================
# RUNSTATE PAUSE/RESUME FLOW
# =============================================================================


STATE_PATH = Path(".cache/action_evidence_envelope/state.json")


def prompt_approval(tool_name: str, arguments: str | None) -> bool:
    """Simple CLI prompt for approval decisions."""
    print(f"\n{'=' * 80}")
    print("TOOL APPROVAL REQUIRED")
    print(f"{'=' * 80}")
    print(f"Tool: {tool_name}")
    print(f"Arguments: {arguments}")
    print(f"{'=' * 80}")

    return confirm_with_fallback("Approve this action? [y/N]: ", default=False)


async def main():
    """Run the Action Evidence Envelope example."""
    print("Action Evidence Envelope Pattern Example")
    print("=" * 80)

    # First run: will trigger approval for high-risk tool
    result = await Runner.run(
        agent,
        "What's the weather in Boston? Also send an urgent notification to admin: system update",
    )

    # Check for interruptions (approval required)
    while result.interruptions:
        print(f"\n{len(result.interruptions)} interruption(s) pending")

        # Persist state
        state = result.to_state()
        state_json = state.to_json()
        STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        with STATE_PATH.open("w") as f:
            json.dump(state_json, f, indent=2)
        print(f"State saved to {STATE_PATH}")

        # Process each interruption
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
                    print(f"✓ Approved {interruption.name}")
                else:
                    state.reject(interruption)
                    print(f"✗ Rejected {interruption.name}")

        # Resume execution
        result = await Runner.run(agent, state)

    # Final output
    print(f"\n{'=' * 80}")
    print("FINAL OUTPUT:")
    print(f"{'=' * 80}")
    print(result.final_output)

    # Evidence trail
    print(f"\n{'=' * 80}")
    print("EVIDENCE TRAIL:")
    print(f"{'=' * 80}")
    print(f"State file: {STATE_PATH}")
    print(f"Interruptions processed: {len(result.interruptions)}")
    print(f"Usage: {result.usage}")


if __name__ == "__main__":
    asyncio.run(main())
