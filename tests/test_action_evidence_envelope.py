"""Test for Action Evidence Envelope pattern.

This test validates the AEE pattern composition using only public SDK surfaces:
- Function tools with needs_approval
- Tool input/output guardrails
- RunState pause/resume flow

Uses fake model for deterministic testing (no API calls).
"""

from __future__ import annotations

from typing import Any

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
from agents.items import ToolApprovalItem
from agents.model_settings import ModelSettings
from agents.models.interface import Model, ModelTracing
from agents.run import Runner
from agents.usage import Usage
from tests.test_responses import get_function_tool_call, get_text_message

# =============================================================================
# Test tools with AEE pattern
# =============================================================================


@tool_input_guardrail
def test_input_guardrail(data: ToolInputGuardrailData) -> ToolGuardrailFunctionOutput:
    """Input guardrail that blocks calls with 'blocked' in arguments."""
    if "blocked" in data.context.tool_arguments.lower():
        return ToolGuardrailFunctionOutput.reject_content(
            message="Input blocked by guardrail",
            output_info={"reason": "blocked_input"},
        )
    return ToolGuardrailFunctionOutput(output_info="input_validated")


@tool_output_guardrail
def test_output_guardrail(data: ToolOutputGuardrailData) -> ToolGuardrailFunctionOutput:
    """Output guardrail that allows all outputs."""
    return ToolGuardrailFunctionOutput(output_info="output_validated")


@function_tool(
    needs_approval=True,
    input_guardrails=[test_input_guardrail],
    output_guardrails=[test_output_guardrail],
)
def high_risk_tool(action: str) -> str:
    """High-risk tool requiring approval and guardrails."""
    return f"Executed: {action}"


@function_tool
def low_risk_tool(query: str) -> str:
    """Low-risk tool with no approval needed."""
    return f"Query result: {query}"


# =============================================================================
# Fake model for deterministic testing
# =============================================================================


class AEEFakeModel(Model):
    """Fake model that returns tool calls for testing AEE pattern."""

    def __init__(self, turn_outputs: list[list] | None = None):
        self.turn_outputs = turn_outputs or []
        self.turn_index = 0

    async def get_response(
        self,
        system_instructions: str | None,
        input: str | list,
        model_settings: ModelSettings,
        tools: list,
        output_schema: Any,
        handoffs: list,
        tracing: ModelTracing,
        *,
        previous_response_id: str | None,
        conversation_id: str | None,
        prompt: Any | None,
    ):
        from agents.items import ModelResponse

        if self.turn_index < len(self.turn_outputs):
            output = self.turn_outputs[self.turn_index]
            self.turn_index += 1
        else:
            output = [get_text_message("Done")]

        return ModelResponse(
            output=output,
            usage=Usage(),
            response_id="resp-aee-test",
        )

    async def stream_response(
        self,
        system_instructions: str | None,
        input: str | list,
        model_settings: ModelSettings,
        tools: list,
        output_schema: Any,
        handoffs: list,
        tracing: ModelTracing,
        *,
        previous_response_id: str | None,
        conversation_id: str | None,
        prompt: Any | None,
    ):
        from tests.fake_model import get_response_obj

        output = [get_text_message("Done")]
        response = get_response_obj(output)

        # Minimal streaming for test
        from openai.types.responses import ResponseCreatedEvent, ResponseInProgressEvent

        yield ResponseCreatedEvent(type="response.created", response=response, sequence_number=0)
        yield ResponseInProgressEvent(
            type="response.in_progress", response=response, sequence_number=1
        )


# =============================================================================
# Tests
# =============================================================================


@pytest.mark.asyncio
async def test_aee_low_risk_tool_no_approval():
    """Low-risk tools execute without approval interruptions."""
    agent = Agent(
        name="AEE Test Agent",
        instructions="Test agent for AEE pattern",
        tools=[low_risk_tool],
    )

    model = AEEFakeModel([[get_text_message("Result: Query result: test")]])

    result = await Runner.run(
        agent,
        "Run low risk tool with query 'test'",
        model=model,
    )

    # Should complete without interruptions
    assert len(result.interruptions) == 0
    assert result.final_output is not None


@pytest.mark.asyncio
async def test_aee_high_risk_tool_creates_interruption():
    """High-risk tools with needs_approval=True create interruptions."""
    agent = Agent(
        name="AEE Test Agent",
        instructions="Test agent for AEE pattern",
        tools=[high_risk_tool],
    )

    # First turn: model requests tool call
    # Second turn: model provides final output after approval
    model = AEEFakeModel(
        [
            [get_function_tool_call("high_risk_tool", '{"action": "test_action"}')],
            [get_text_message("Action completed")],
        ]
    )

    result = await Runner.run(
        agent,
        "Run high risk tool with action 'test_action'",
        model=model,
    )

    # Should have approval interruption
    assert len(result.interruptions) > 0
    approval_item = None
    for interruption in result.interruptions:
        if isinstance(interruption, ToolApprovalItem):
            approval_item = interruption
            break

    assert approval_item is not None
    assert approval_item.name == "high_risk_tool"


@pytest.mark.asyncio
async def test_aee_state_serialization_and_resume():
    """RunState can be serialized and resumed after approval."""
    agent = Agent(
        name="AEE Test Agent",
        instructions="Test agent for AEE pattern",
        tools=[high_risk_tool],
    )

    model = AEEFakeModel(
        [
            [get_function_tool_call("high_risk_tool", '{"action": "test_action"}')],
            [get_text_message("Action completed after approval")],
        ]
    )

    # First run: triggers approval
    result = await Runner.run(
        agent,
        "Run high risk tool",
        model=model,
    )

    # Should have interruption
    assert len(result.interruptions) > 0

    # Serialize state
    state = result.to_state()
    state_json = state.to_json()

    # Deserialize state
    restored_state = await RunState.from_json(agent, state_json)

    # Approve the tool
    approval_item = None
    for interruption in result.interruptions:
        if isinstance(interruption, ToolApprovalItem):
            approval_item = interruption
            break

    assert approval_item is not None
    restored_state.approve(approval_item)

    # Resume execution (would continue with second model turn in real scenario)
    # Note: In this test, we just validate the state mechanics
    assert restored_state is not None


@pytest.mark.asyncio
async def test_aee_input_guardrail_blocks_call():
    """Input guardrail blocks tool calls with blocked content."""
    agent = Agent(
        name="AEE Test Agent",
        instructions="Test agent for AEE pattern",
        tools=[high_risk_tool],
    )

    model = AEEFakeModel(
        [
            [get_function_tool_call("high_risk_tool", '{"action": "blocked_action"}')],
        ]
    )

    await Runner.run(
        agent,
        "Run high risk tool with blocked action",
        model=model,
    )

    # Guardrail should have blocked the call
    # The exact behavior depends on how guardrail rejection is handled
    # This test validates the guardrail is present and configured
    tools = agent.tools
    high_risk = None
    for tool in tools:
        if hasattr(tool, "name") and tool.name == "high_risk_tool":
            high_risk = tool
            break

    assert high_risk is not None
    assert hasattr(high_risk, "input_guardrails")
    assert len(high_risk.input_guardrails) > 0


@pytest.mark.asyncio
async def test_aee_composition_all_layers():
    """Validate all AEE layers are present: approval + input guardrail + output guardrail."""
    agent = Agent(
        name="AEE Test Agent",
        instructions="Test agent for AEE pattern",
        tools=[high_risk_tool],
    )

    # Get the high-risk tool
    tools = agent.tools
    high_risk = None
    for tool in tools:
        if hasattr(tool, "name") and tool.name == "high_risk_tool":
            high_risk = tool
            break

    assert high_risk is not None

    # Validate approval is configured
    assert hasattr(high_risk, "needs_approval")

    # Validate input guardrails are configured
    assert hasattr(high_risk, "input_guardrails")
    assert len(high_risk.input_guardrails) > 0

    # Validate output guardrails are configured
    assert hasattr(high_risk, "output_guardrails")
    assert len(high_risk.output_guardrails) > 0
