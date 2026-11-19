"""Small research-method interface and the first formal method's result types."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from .state import Ref


@dataclass(frozen=True)
class PlanningOperation:
    operation_id: str
    handles_obligations: tuple[str, ...] = ()
    required_inputs: tuple[str, ...] = ()
    produces: tuple[str, ...] = ()


@dataclass(frozen=True)
class MethodCapability:
    method_id: str
    version: str
    family: str
    fragment: str | None = None
    operations: tuple[str, ...] = ()
    preconditions: tuple[str, ...] = ()
    outcomes: tuple[str, ...] = ()
    evidence_categories: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    planning_operations: tuple[PlanningOperation, ...] = ()

    def __post_init__(self) -> None:
        seen: set[str] = set()
        for operation in self.planning_operations:
            if not isinstance(operation.operation_id, str) or not operation.operation_id:
                raise ValueError("planning operation id must be a nonempty string")
            if operation.operation_id in seen:
                raise ValueError("planning operation ids must be unique per method")
            seen.add(operation.operation_id)
            if operation.operation_id not in self.operations:
                raise ValueError("planning operation must name a registered method operation")
            if not operation.handles_obligations:
                raise ValueError("planning operation must handle at least one obligation")
            for field_name in ("handles_obligations", "required_inputs", "produces"):
                values = getattr(operation, field_name)
                if (
                    not isinstance(values, tuple)
                    or any(not isinstance(value, str) or not value for value in values)
                    or len(values) != len(set(values))
                ):
                    raise ValueError(f"planning operation {field_name} must be unique nonempty strings")


@dataclass(frozen=True)
class ReassessmentInput:
    candidate_ref: Ref
    candidate: dict[str, Any]
    original_judgment_ref: Ref
    original_contribution_ref: Ref
    scope: dict[str, Any]
    claim_refs: tuple[Ref, ...]
    requested_conditions: tuple[Ref, ...]
    conditions: dict[Ref, Any]
    supports: dict[Ref, Ref]
    domain_evidence_ref: Ref | None
    previous_attempts: tuple[dict[str, Any], ...]
    condition_evaluations: dict[Ref, dict[str, Any]] = field(default_factory=dict)
    pending_claim_refs: tuple[Ref, ...] = ()


@dataclass(frozen=True)
class MethodRequest:
    problem_ref: Ref
    family: str
    refs: dict[str, Ref]
    contents: dict[str, Any]
    assumption_refs: tuple[Ref, ...]
    assumptions: tuple[Any, ...]
    condition_refs: tuple[Ref, ...]
    child_results: dict[str, tuple[tuple[Ref, Any], ...]]
    child_judgments: dict[str, tuple[Ref, ...]]
    timeout_ms: int
    child_judgment_details: dict[str, tuple[dict[str, Any], ...]] = field(default_factory=dict)
    ref_kinds: dict[str, str] = field(default_factory=dict)
    continuation_ref: Ref | None = None
    reassessment: ReassessmentInput | None = None
    material_paths: dict[str, Path] = field(default_factory=dict)
    root_problem_ref: Ref | None = None
    obligation_refs: tuple[Ref, ...] = ()
    search_context: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MethodOutcome:
    status: str
    contribution: str
    explanation: str
    declarations: tuple[dict[str, Any], ...] = ()
    result_names: tuple[str, ...] = ()
    evidence_names: tuple[str, ...] = ()
    judgment_names: tuple[str, ...] = ()
    reason: str | None = None
    continuation_name: str | None = None
    existing_result_refs: tuple[Ref, ...] = ()
    condition_supports: tuple[tuple[Ref, Ref | str], ...] = ()
    reassessment_retryable: bool = False
    imported_refs: tuple[Ref, ...] = ()


class ResearchMethod(Protocol):
    def describe(self) -> MethodCapability: ...
    def ready(self, request: MethodRequest) -> bool: ...
    def handle(self, request: MethodRequest) -> MethodOutcome: ...
