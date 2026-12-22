"""The shapes and interfaces in code match docs/contracts.md exactly."""

import inspect

import pytest

from aml_agent import contracts, ports
from aml_agent.contracts import CONTRACT_VERSION
from tests.contract._docs import CONTRACTS_DOC, doc_shapes, documented_version, protocol_methods, table_methods
from tests.contract._schema import public_enums, public_models

DOC = CONTRACTS_DOC.read_text(encoding="utf-8")
SHAPES = doc_shapes(DOC)
MODEL_SHAPES = sorted(name for name, shape in SHAPES.items() if shape.fields)
ENUM_SHAPES = sorted(name for name, shape in SHAPES.items() if shape.values)
GATEWAY_METHODS = table_methods(DOC, "### 5.2")
JOURNAL_METHODS = table_methods(DOC, "### 5.3")
PROTOCOL_METHODS = protocol_methods(DOC)


def _public_methods(protocol: type) -> list[str]:
    return sorted(name for name, _ in inspect.getmembers(protocol, inspect.isfunction) if not name.startswith("_"))


def _params(protocol: type, method: str) -> tuple[str, ...]:
    return tuple(p for p in inspect.signature(getattr(protocol, method)).parameters if p != "self")


# ---------- version ----------
def test_contract_version_in_code_equals_document():
    assert documented_version(DOC) == CONTRACT_VERSION


# ---------- shapes ----------
def test_every_documented_model_is_exported():
    assert sorted(set(MODEL_SHAPES) - set(public_models())) == []


def test_every_exported_model_is_documented():
    assert sorted(set(public_models()) - set(MODEL_SHAPES)) == []


def test_every_documented_enumeration_is_exported():
    assert sorted(set(ENUM_SHAPES) - set(public_enums())) == []


@pytest.mark.parametrize("name", MODEL_SHAPES, ids=str)
def test_model_fields_match_document(name):
    assert tuple(getattr(contracts, name).model_fields) == SHAPES[name].fields


@pytest.mark.parametrize("name", ENUM_SHAPES, ids=str)
def test_enumeration_values_match_document(name):
    assert tuple(member.value for member in getattr(contracts, name)) == SHAPES[name].values


# ---------- BankGateway ----------
def test_bank_gateway_has_exactly_the_documented_methods():
    assert _public_methods(ports.BankGateway) == sorted(m.name for m in GATEWAY_METHODS)


@pytest.mark.parametrize("method", GATEWAY_METHODS, ids=lambda m: m.name)
def test_bank_gateway_method_takes_context_then_documented_arguments(method):
    assert _params(ports.BankGateway, method.name) == ("ctx", *method.params)


@pytest.mark.parametrize("method", GATEWAY_METHODS, ids=lambda m: m.name)
def test_bank_gateway_method_is_a_coroutine(method):
    assert inspect.iscoroutinefunction(getattr(ports.BankGateway, method.name))


# ---------- Journal ----------
def test_journal_has_exactly_the_documented_methods():
    assert _public_methods(ports.Journal) == sorted(m.name for m in JOURNAL_METHODS)


@pytest.mark.parametrize("method", JOURNAL_METHODS, ids=lambda m: m.name)
def test_journal_method_takes_documented_arguments(method):
    assert _params(ports.Journal, method.name) == method.params


@pytest.mark.parametrize("method", JOURNAL_METHODS, ids=lambda m: m.name)
def test_journal_method_is_a_coroutine(method):
    assert inspect.iscoroutinefunction(getattr(ports.Journal, method.name))


# ---------- ModelClient, TraceSink, Clock ----------
def test_document_declares_the_three_small_interfaces():
    assert sorted(PROTOCOL_METHODS) == ["Clock", "ModelClient", "TraceSink"]


@pytest.mark.parametrize("protocol", sorted(PROTOCOL_METHODS), ids=str)
def test_small_interface_has_exactly_the_documented_methods(protocol):
    assert _public_methods(getattr(ports, protocol)) == sorted(m.name for m in PROTOCOL_METHODS[protocol])


@pytest.mark.parametrize(
    ("protocol", "method"),
    [(name, method) for name, methods in sorted(PROTOCOL_METHODS.items()) for method in methods],
    ids=lambda value: value if isinstance(value, str) else value.name,
)
def test_small_interface_method_matches_document_signature(protocol, method):
    function = getattr(getattr(ports, protocol), method.name)

    actual = (_params(getattr(ports, protocol), method.name), inspect.iscoroutinefunction(function))

    assert actual == (method.params, method.is_async)
