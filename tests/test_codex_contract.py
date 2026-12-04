from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

import pytest

from moco.codex.broker import InteractionBroker
from moco.codex.connection import CodexConnectionSupervisor
from moco.codex.schema import (
    AGENT_READINESS_METHODS,
    STAGE_B_REQUIRED_SERVER_REQUEST_CATEGORIES,
    VOICE_REQUIRED_METHODS,
    ApprovalCorrelation,
    ApprovalDecision,
    CodexProtocolContract,
    CodexSchemaProbe,
    ParamsKind,
    SemanticMethod,
    ServerRequestCategory,
)
from moco.platform import CodexCommand, resolve_codex_command

pytestmark = pytest.mark.contract

# The Codex package ChatGPT.app ships, and the manifest naming its entrypoint.
_CHATGPT_CODEX_PACKAGE = Path("/Applications/ChatGPT.app/Contents/Resources/codex-cli")

# What each approval family states about the request it is asking about.
_CORRELATION_MEMBERS = {
    ApprovalCorrelation.THREAD_ITEM: frozenset({"threadId", "turnId", "itemId"}),
    ApprovalCorrelation.CONVERSATION_CALL: frozenset({"conversationId", "callId"}),
}

# Every Codex build moco supports advertises a parameterless managed-requirements read, so
# it is classified rather than optional. A build that drops it must fail this contract loudly.
_REQUIRED_SEMANTICS = (
    VOICE_REQUIRED_METHODS
    | AGENT_READINESS_METHODS
    | frozenset({SemanticMethod.CONFIG_REQUIREMENTS_READ})
)
_OPTIONAL_SEMANTICS = frozenset(SemanticMethod) - _REQUIRED_SEMANTICS


def _path_codex() -> CodexCommand | None:
    """Return the PATH Codex when it is a different build from the unconfigured default."""
    discovered = shutil.which("codex")
    if discovered is None:
        return None
    command = resolve_codex_command((discovered,))
    default = resolve_codex_command(None)
    if os.path.realpath(command.argv[0]) == os.path.realpath(default.argv[0]):
        return None
    return command


# moco supports the Codex builds installed here: the one an unconfigured moco resolves, and
# the PATH CLI an operator may configure instead. Each must satisfy the whole contract.
@pytest.fixture(scope="module", params=["default", "path"])
def installed_codex(request: pytest.FixtureRequest) -> CodexCommand:
    if request.param == "default":
        return resolve_codex_command(None)
    command = _path_codex()
    if command is None:
        pytest.skip("no separate PATH Codex is installed")
    return command


@pytest.fixture(scope="module")
def installed_contract(installed_codex: CodexCommand) -> CodexProtocolContract:
    return CodexSchemaProbe(installed_codex).probe_sync()


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "darwin", reason="ChatGPT.app ships Codex only on macOS")
def test_unconfigured_codex_is_the_chatgpt_app_package_entrypoint() -> None:
    manifest = _CHATGPT_CODEX_PACKAGE / "codex-package.json"
    if not manifest.is_file():
        pytest.skip("ChatGPT.app does not ship a Codex package here")
    entrypoint = (
        _CHATGPT_CODEX_PACKAGE / json.loads(manifest.read_text(encoding="utf-8"))["entrypoint"]
    )
    if not (entrypoint.is_file() and os.access(entrypoint, os.X_OK)):
        pytest.skip("the ChatGPT.app Codex entrypoint is not executable here")

    command = resolve_codex_command(None)

    assert command == CodexCommand((str(entrypoint),))


@pytest.mark.integration
def test_installed_codex_advertises_stage_b_core_semantics(
    installed_contract: CodexProtocolContract,
) -> None:
    contract = installed_contract

    assert contract.methods.keys() >= VOICE_REQUIRED_METHODS
    assert contract.missing_methods <= _OPTIONAL_SEMANTICS
    assert contract.server_requests.keys() >= STAGE_B_REQUIRED_SERVER_REQUEST_CATEGORIES
    assert all(
        isinstance(method, str) and method
        for methods in contract.server_requests.values()
        for method in methods
    )
    assert contract.version


@pytest.mark.integration
def test_installed_codex_advertises_parameterless_managed_requirements_read(
    installed_contract: CodexProtocolContract,
) -> None:
    contract = installed_contract

    requirements = contract.require_method(SemanticMethod.CONFIG_REQUIREMENTS_READ)
    assert requirements.name
    assert requirements.params_kind is ParamsKind.OMITTED
    assert requirements.semantic_fields == frozenset()


@pytest.mark.integration
def test_installed_codex_accepts_the_production_realtime_start_payload(
    installed_contract: CodexProtocolContract,
) -> None:
    contract = installed_contract

    realtime = contract.require_method(SemanticMethod.THREAD_REALTIME_START)
    assert realtime.name
    assert realtime.params_kind is ParamsKind.OBJECT
    assert realtime.semantic_fields == frozenset(
        {
            "clientManagedHandoffs",
            "codexResponseHandoffMode",
            "codexResponsesAsItems",
            "delegationAckFiller",
            "includeStartupContext",
            "outputModality",
            "prompt",
            "threadId",
            "transport",
            "version",
        }
    )


@pytest.mark.integration
def test_installed_codex_advertises_agent_execution_semantics(
    installed_contract: CodexProtocolContract,
) -> None:
    contract = installed_contract

    assert contract.methods.keys() >= AGENT_READINESS_METHODS
    for semantic in AGENT_READINESS_METHODS:
        method = contract.require_method(semantic)
        assert method.name
        assert method.params_kind is ParamsKind.OBJECT
        assert method.semantic_fields
    profile = contract.agent_event_profile
    assert profile is not None
    assert profile.turn_completed_method
    assert profile.item_completed_method
    assert profile.agent_message_phase_values >= {"commentary", "final_answer"}
    assert profile.turn_status_values >= {"completed", "interrupted", "failed", "inProgress"}


@pytest.mark.integration
def test_installed_codex_approval_families_are_adaptable_per_raw_method(
    installed_contract: CodexProtocolContract,
) -> None:
    contract = installed_contract

    advertised = {
        method: category
        for category, methods in contract.server_requests.items()
        for method in methods
    }
    assert contract.adaptable_approval_categories == STAGE_B_REQUIRED_SERVER_REQUEST_CATEGORIES
    assert contract.approval_profiles.keys() <= advertised.keys()
    # Which advertised alias a live turn sends is not something a client chooses, so every
    # alias of a required category must be readable before a privileged turn may start.
    required_aliases = {
        method
        for method, category in advertised.items()
        if category in STAGE_B_REQUIRED_SERVER_REQUEST_CATEGORIES
    }
    assert required_aliases
    assert required_aliases <= contract.approval_profiles.keys()
    for method, profile in contract.approval_profiles.items():
        assert contract.approval_profile(method) is profile
        assert advertised[method] is profile.category
        assert profile.required_members >= _CORRELATION_MEMBERS[profile.correlation]
        assert profile.required_members <= profile.declared_members
        assert profile.declared_members == frozenset(profile.member_contracts)
        assert profile.required_members.isdisjoint(profile.absent_or_null_members)
        assert profile.decisions.keys() == set(ApprovalDecision)
        wires = [profile.wire_decision(decision) for decision in ApprovalDecision]
        assert all(profile.admits_decision(wire) for wire in wires)
        assert len({json.dumps(wire, sort_keys=True) for wire in wires}) == len(ApprovalDecision)

    modern_file_profiles = [
        profile
        for profile in contract.approval_profiles.values()
        if profile.category is ServerRequestCategory.FILE_CHANGE_APPROVAL
        and profile.changes_member is None
    ]
    if modern_file_profiles:
        assert contract.file_change_patch_profile is not None


@pytest.mark.integration
def test_installed_codex_approval_contract_registers_with_the_production_broker(
    installed_codex: CodexCommand,
    installed_contract: CodexProtocolContract,
) -> None:
    command, contract = installed_codex, installed_contract
    broker = InteractionBroker(contract)
    pending_counts: list[int] = []
    broker.bind_pending_count_changed(pending_counts.append)
    supervisor = CodexConnectionSupervisor(command)

    broker.register_approval_handlers(supervisor)

    assert pending_counts == []
    broker.close()


@pytest.mark.integration
def test_installed_codex_keeps_non_stage_b_categories_unadapted(
    installed_contract: CodexProtocolContract,
) -> None:
    """Extra categories may be discovered without claiming an unsupported adapter."""
    contract = installed_contract

    other = {
        method
        for category, methods in contract.server_requests.items()
        for method in methods
        if category not in STAGE_B_REQUIRED_SERVER_REQUEST_CATEGORIES
    }
    assert other.isdisjoint(contract.approval_profiles.keys())
