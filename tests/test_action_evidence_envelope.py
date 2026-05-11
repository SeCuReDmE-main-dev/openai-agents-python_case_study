"""Tests for the Action Evidence Envelope Phase 1 example."""

from __future__ import annotations

import pytest

from agents import (
    Agent,
    RunState,
    ToolGuardrailFunctionOutput,
    ToolInputGuardrailData,
    ToolOutputGuardrailData,
    function_tool,
    tool_input_guardrail,
    tool_output_guardrail,
)
from agents.items import ToolApprovalItem, ToolCallOutputItem
from agents.run import Runner
from tests.fake_model import FakeModel
from tests.test_responses import get_function_tool_call, get_text_message

_EXECUTION_COUNTS: dict[str, int] = {
    "high_risk": 0,
    "low_risk": 0,
    "sensitive_output": 0,
}


def _reset_execution_counts() -> None:
    for key in _EXECUTION_COUNTS:
        _EXECUTION_COUNTS[key] = 0


def _tool_outputs(items: list[object]) -> list[ToolCallOutputItem]:
    return [item for item in items if isinstance(item, ToolCallOutputItem)]


@tool_input_guardrail
def block_guardrail_input(data: ToolInputGuardrailData) -> ToolGuardrailFunctionOutput:
    """Reject function-tool calls whose arguments contain blocked content."""
    arguments = data.context.tool_arguments or ""
    if "blocked" in arguments.lower():
        return ToolGuardrailFunctionOutput.reject_content(
            message="Input blocked by guardrail",
            output_info={"reason": "blocked_input"},
        )
    return ToolGuardrailFunctionOutput.allow(output_info="input_validated")


@tool_output_guardrail
def validate_guardrail_output(data: ToolOutputGuardrailData) -> ToolGuardrailFunctionOutput:
    """Reject outputs that contain sensitive strings."""
    if "secret" in str(data.output).lower():
        return ToolGuardrailFunctionOutput.reject_content(
            message="Output blocked by guardrail",
            output_info={"reason": "sensitive_output"},
        )
    return ToolGuardrailFunctionOutput.allow(output_info="output_validated")


@function_tool(
    needs_approval=True,
    tool_input_guardrails=[block_guardrail_input],
    tool_output_guardrails=[validate_guardrail_output],
)
def high_risk_tool(action: str) -> str:
    """High-risk tool requiring approval and guardrails."""
    _EXECUTION_COUNTS["high_risk"] += 1
    return f"Executed: {action}"


@function_tool
def low_risk_tool(query: str) -> str:
    """Low-risk tool with no approval requirement."""
    _EXECUTION_COUNTS["low_risk"] += 1
    return f"Query result: {query}"


@function_tool(tool_output_guardrails=[validate_guardrail_output])
def sensitive_output_tool() -> str:
    """Tool whose raw output should be filtered before reaching the model."""
    _EXECUTION_COUNTS["sensitive_output"] += 1
    return "secret token value"


@pytest.mark.asyncio
async def test_aee_low_risk_tool_executes_without_interruption() -> None:
    _reset_execution_counts()
    agent = Agent(
        name="AEE Test Agent", instructions="Run the requested tool.", tools=[low_risk_tool]
    )
    model = FakeModel()
    model.add_multiple_turn_outputs(
        [
            [get_function_tool_call("low_risk_tool", '{"query": "test"}')],
            [get_text_message("Low-risk action completed")],
        ]
    )

    result = await Runner.run(agent, "Run the low-risk action", model=model)

    assert result.interruptions == []
    assert result.final_output == "Low-risk action completed"
    assert _EXECUTION_COUNTS["low_risk"] == 1
    tool_outputs = _tool_outputs(result.new_items)
    assert len(tool_outputs) == 1
    assert tool_outputs[0].output == "Query result: test"


@pytest.mark.asyncio
async def test_aee_high_risk_tool_creates_approval_interruption() -> None:
    _reset_execution_counts()
    agent = Agent(
        name="AEE Test Agent", instructions="Run the requested tool.", tools=[high_risk_tool]
    )
    model = FakeModel(
        initial_output=[get_function_tool_call("high_risk_tool", '{"action": "test_action"}')]
    )

    result = await Runner.run(agent, "Run the high-risk action", model=model)

    assert len(result.interruptions) == 1
    assert isinstance(result.interruptions[0], ToolApprovalItem)
    assert result.interruptions[0].name == "high_risk_tool"
    assert _EXECUTION_COUNTS["high_risk"] == 0
    assert _tool_outputs(result.new_items) == []


@pytest.mark.asyncio
async def test_aee_run_state_roundtrip_resumes_after_approval() -> None:
    _reset_execution_counts()
    agent = Agent(
        name="AEE Test Agent", instructions="Run the requested tool.", tools=[high_risk_tool]
    )
    model = FakeModel()
    model.add_multiple_turn_outputs(
        [
            [get_function_tool_call("high_risk_tool", '{"action": "test_action"}')],
            [get_text_message("High-risk action completed")],
        ]
    )

    first = await Runner.run(agent, "Run the high-risk action", model=model)

    assert len(first.interruptions) == 1
    serialized = first.to_state().to_json()
    restored_state = await RunState.from_json(agent, serialized)

    restored_interruptions = restored_state.get_interruptions()
    assert len(restored_interruptions) == 1
    restored_state.approve(restored_interruptions[0])

    resumed = await Runner.run(agent, restored_state, model=model)

    assert resumed.interruptions == []
    assert resumed.final_output == "High-risk action completed"
    assert _EXECUTION_COUNTS["high_risk"] == 1
    tool_outputs = _tool_outputs(resumed.new_items)
    assert len(tool_outputs) == 1
    assert tool_outputs[0].output == "Executed: test_action"


@pytest.mark.asyncio
async def test_aee_input_guardrail_blocks_tool_execution() -> None:
    _reset_execution_counts()
    agent = Agent(
        name="AEE Test Agent", instructions="Run the requested tool.", tools=[high_risk_tool]
    )
    model = FakeModel()
    model.add_multiple_turn_outputs(
        [
            [get_function_tool_call("high_risk_tool", '{"action": "blocked_action"}')],
            [get_text_message("Blocked action handled safely")],
        ]
    )

    result = await Runner.run(agent, "Run the blocked action", model=model)

    assert result.final_output == "Blocked action handled safely"
    assert result.interruptions == []
    assert _EXECUTION_COUNTS["high_risk"] == 0
    tool_outputs = _tool_outputs(result.new_items)
    assert len(tool_outputs) == 1
    assert tool_outputs[0].output == "Input blocked by guardrail"


@pytest.mark.asyncio
async def test_aee_output_guardrail_rewrites_sensitive_tool_output() -> None:
    _reset_execution_counts()
    agent = Agent(
        name="AEE Test Agent",
        instructions="Run the requested tool.",
        tools=[sensitive_output_tool],
    )
    model = FakeModel()
    model.add_multiple_turn_outputs(
        [
            [get_function_tool_call("sensitive_output_tool", "{}")],
            [get_text_message("Sensitive output was filtered")],
        ]
    )

    result = await Runner.run(agent, "Run the sensitive output tool", model=model)

    assert result.interruptions == []
    assert result.final_output == "Sensitive output was filtered"
    assert _EXECUTION_COUNTS["sensitive_output"] == 1
    tool_outputs = _tool_outputs(result.new_items)
    assert len(tool_outputs) == 1
    assert tool_outputs[0].output == "Output blocked by guardrail"


def test_aee_composition_all_layers_are_configured() -> None:
    assert high_risk_tool.needs_approval is True
    assert len(high_risk_tool.tool_input_guardrails) == 1
    assert len(high_risk_tool.tool_output_guardrails) == 1


# =============================================================================
# Helper-layer tests
# =============================================================================


from agents.exceptions import UserError  # noqa: E402
from agents.extensions.action_evidence_envelope import (  # noqa: E402
    ActionEvidencePolicy,
    configure_apply_patch_tool,
    configure_computer_tool,
    configure_function_tool,
    configure_shell_tool,
    requires_sandbox,
)
from agents.tool import (  # noqa: E402
    ApplyPatchTool,
    ComputerTool,
    ShellTool,
    function_tool,
)


def _fake_executor(command: str, *, cwd: str | None = None) -> str:
    return f"[{command}]"


def _fake_safety_check(data: object) -> bool:
    return True


# ---------------------------------------------------------------------------
# Test 1: configure_function_tool maps high risk to needs_approval=True
# ---------------------------------------------------------------------------


def test_helper_function_tool_high_risk_sets_approval() -> None:
    policy = ActionEvidencePolicy(risk="high")
    tool = configure_function_tool(lambda x: x, policy)
    assert tool.needs_approval is True


# ---------------------------------------------------------------------------
# Test 2: explicit approval_required=False overrides high-risk default
# ---------------------------------------------------------------------------


def test_helper_explicit_approval_false_overrides_high_risk() -> None:
    policy = ActionEvidencePolicy(risk="high", approval_required=False)
    tool = configure_function_tool(lambda x: x, policy)
    assert tool.needs_approval is False


# ---------------------------------------------------------------------------
# Test 3: function-tool guardrails attached with correct public field names
# ---------------------------------------------------------------------------


def test_helper_function_tool_guardrails_attached() -> None:
    policy = ActionEvidencePolicy(risk="high")
    tool = configure_function_tool(
        lambda x: x,
        policy,
        tool_input_guardrails=[block_guardrail_input],
        tool_output_guardrails=[validate_guardrail_output],
    )
    assert tool.tool_input_guardrails == [block_guardrail_input]
    assert tool.tool_output_guardrails == [validate_guardrail_output]


def test_helper_function_tool_guardrails_on_already_built_tool() -> None:
    """Guardrails passed to configure_function_tool override those on an existing tool."""
    existing = function_tool(lambda x: x)
    policy = ActionEvidencePolicy(risk="high")
    configured = configure_function_tool(
        existing,
        policy,
        tool_input_guardrails=[block_guardrail_input],
        tool_output_guardrails=[validate_guardrail_output],
    )
    assert configured.tool_input_guardrails == [block_guardrail_input]
    assert configured.tool_output_guardrails == [validate_guardrail_output]


# ---------------------------------------------------------------------------
# Test 4: configure_shell_tool sets needs_approval for high/critical risk
# ---------------------------------------------------------------------------


def test_helper_shell_tool_high_risk_sets_approval() -> None:
    policy = ActionEvidencePolicy(risk="high")
    shell = configure_shell_tool(ShellTool(executor=_fake_executor), policy)
    assert shell.needs_approval is True


def test_helper_shell_tool_critical_risk_sets_approval() -> None:
    policy = ActionEvidencePolicy(risk="critical")
    shell = configure_shell_tool(ShellTool(executor=_fake_executor), policy)
    assert shell.needs_approval is True


def test_helper_shell_tool_low_risk_does_not_set_approval() -> None:
    policy = ActionEvidencePolicy(risk="low")
    shell = configure_shell_tool(ShellTool(executor=_fake_executor), policy)
    assert shell.needs_approval is False


# ---------------------------------------------------------------------------
# Test 5: configure_apply_patch_tool sets needs_approval for high/critical risk
# ---------------------------------------------------------------------------


def test_helper_apply_patch_tool_high_risk_sets_approval() -> None:
    policy = ActionEvidencePolicy(risk="high")
    patch_tool = configure_apply_patch_tool(
        ApplyPatchTool(editor=None),  # type: ignore[arg-type]
        policy,
    )
    assert patch_tool.needs_approval is True


def test_helper_apply_patch_tool_critical_risk_sets_approval() -> None:
    policy = ActionEvidencePolicy(risk="critical")
    patch_tool = configure_apply_patch_tool(
        ApplyPatchTool(editor=None),  # type: ignore[arg-type]
        policy,
    )
    assert patch_tool.needs_approval is True


# ---------------------------------------------------------------------------
# Test 6: configure_computer_tool rejects critical risk without safety callback
# ---------------------------------------------------------------------------


def test_helper_computer_tool_critical_without_safety_check_raises() -> None:
    policy = ActionEvidencePolicy(risk="critical")
    with pytest.raises(UserError, match="on_safety_check"):
        configure_computer_tool(
            ComputerTool(computer=None),  # type: ignore[arg-type]
            policy,
        )


def test_helper_computer_tool_critical_with_safety_check_succeeds() -> None:
    policy = ActionEvidencePolicy(risk="critical")
    tool = configure_computer_tool(
        ComputerTool(computer=None, on_safety_check=_fake_safety_check),  # type: ignore[arg-type]
        policy,
    )
    assert tool.on_safety_check is _fake_safety_check


def test_helper_computer_tool_high_risk_no_safety_check_required() -> None:
    """High risk does not require on_safety_check — only critical does."""
    policy = ActionEvidencePolicy(risk="high")
    tool = configure_computer_tool(
        ComputerTool(computer=None),  # type: ignore[arg-type]
        policy,
    )
    # Should not raise — high risk doesn't enforce safety check.
    assert tool.on_safety_check is None


# ---------------------------------------------------------------------------
# Test 7: requires_sandbox returns true only for critical or explicit sandbox
# ---------------------------------------------------------------------------


def test_helper_requires_sandbox_critical() -> None:
    assert requires_sandbox(ActionEvidencePolicy(risk="critical")) is True


def test_helper_requires_sandbox_explicit() -> None:
    assert requires_sandbox(ActionEvidencePolicy(risk="low", sandbox_required=True)) is True


def test_helper_requires_sandbox_high_is_false() -> None:
    assert requires_sandbox(ActionEvidencePolicy(risk="high")) is False


def test_helper_requires_sandbox_medium_is_false() -> None:
    assert requires_sandbox(ActionEvidencePolicy(risk="medium")) is False


def test_helper_requires_sandbox_low_is_false() -> None:
    assert requires_sandbox(ActionEvidencePolicy(risk="low")) is False


# ---------------------------------------------------------------------------
# Test 8: example-level deterministic test — interruption / resume under helper
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_helper_configured_tool_still_creates_interruption() -> None:
    """A tool configured via the helper must still produce an approval interruption."""
    _reset_execution_counts()

    policy = ActionEvidencePolicy(risk="high")
    configured = configure_function_tool(
        high_risk_tool,
        policy,
        tool_input_guardrails=[block_guardrail_input],
        tool_output_guardrails=[validate_guardrail_output],
    )

    model = FakeModel(
        initial_output=[get_function_tool_call("high_risk_tool", '{"action": "test_action"}')]
    )
    agent = Agent(
        name="Helper Test Agent",
        instructions="Run the requested tool.",
        tools=[configured],
        model=model,
    )

    result = await Runner.run(agent, "Run the high-risk action")

    assert len(result.interruptions) == 1
    assert isinstance(result.interruptions[0], ToolApprovalItem)
    assert _EXECUTION_COUNTS["high_risk"] == 0


@pytest.mark.asyncio
async def test_helper_configured_tool_resumes_after_approval() -> None:
    """Resume flow works identically for helper-configured tools."""
    _reset_execution_counts()

    policy = ActionEvidencePolicy(risk="high")
    configured = configure_function_tool(high_risk_tool, policy)

    model = FakeModel()
    model.add_multiple_turn_outputs(
        [
            [get_function_tool_call("high_risk_tool", '{"action": "test_action"}')],
            [get_text_message("High-risk action completed")],
        ]
    )
    agent = Agent(
        name="Helper Test Agent",
        instructions="Run the requested tool.",
        tools=[configured],
        model=model,
    )

    first = await Runner.run(agent, "Run the high-risk action")
    assert len(first.interruptions) == 1

    state = first.to_state()
    state.approve(state.get_interruptions()[0])

    resumed = await Runner.run(agent, state)
    assert resumed.interruptions == []
    assert resumed.final_output == "High-risk action completed"
    assert _EXECUTION_COUNTS["high_risk"] == 1
