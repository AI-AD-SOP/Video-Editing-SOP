"""Generation providers.

Every provider (the future Revana client included) must subclass GenerationProvider and implement
`estimate_cost` and `_submit`. The public `submit()` is final: it refuses to send anything unless
it is given a live budget reservation that matches the exact request. Normal code should not call
providers directly at all; use `studio.pipeline.generate_segment`, which runs the approval gate and
the budget guard first.

Only the simulated provider exists today. No real API is connected.
"""

from dataclasses import dataclass, field
from pathlib import Path

from .budget import Reservation, request_fingerprint
from .errors import GenerationFailed


@dataclass(frozen=True)
class GenerationRequest:
    project: str
    segment_index: int
    target_version: int
    model: str
    params: dict = field(default_factory=dict)  # prompt, duration, aspect ratio, ...


@dataclass(frozen=True)
class GenerationResult:
    file_path: Path
    actual_cost: object = None        # None when the provider does not report it
    external_task_id: str = None


class ProviderFailure(Exception):
    """Raised by providers when a request fails. `actual_cost` is set if the API still charged."""

    def __init__(self, message, actual_cost=None):
        super().__init__(message)
        self.actual_cost = actual_cost


class ProviderPending(Exception):
    """Submitted; not finished yet (still generating, timed out waiting, or the download must be retried)."""

    def __init__(self, message, task_uid=None):
        super().__init__(message)
        self.task_uid = task_uid


class ProviderUncertain(ProviderPending):
    """The provider may or may not have accepted a billable request. Never resubmit; the owner reconciles."""


class GenerationProvider:
    name = "base"

    def estimate_cost(self, request: GenerationRequest):
        """Return the expected cost in credits, or None if unknown (unknown -> blocked)."""
        raise NotImplementedError

    def _submit(self, request: GenerationRequest, output_path: Path, reservation: Reservation) -> GenerationResult:
        raise NotImplementedError

    def capability_profile(self) -> dict:
        """Verified provider limits/capabilities used by the continuity gate and reference selection.
        Unknown by default: a provider must ship a VERIFIED profile (Phase 8 for Revana) or production is blocked."""
        return {"name": f"{self.name} (unverified)", "verified": False, "max_prompt_chars": None,
                "max_reference_assets": None, "max_segment_seconds": None, "supported_reference_types": None}

    def on_registered(self, project, index, version_no, result) -> None:
        """Called by the pipeline after the new version is registered (e.g. to write the generation record)."""

    def fingerprint(self, request: GenerationRequest) -> str:
        return request_fingerprint(request.project, request.segment_index, request.target_version,
                                   self.name, request.model, request.params)

    def submit(self, studio, reservation: Reservation, request: GenerationRequest, output_path: Path):
        """Final entry point. Verifies the reservation, marks it submitted, then calls _submit."""
        studio.budget.verify_reservation(reservation, self.fingerprint(request))
        studio.budget.mark_submitted(reservation.id)
        return self._submit(request, Path(output_path), reservation)


class SimulatedProvider(GenerationProvider):
    """Fake provider for tests. Writes a small dummy file instead of calling any API. Costs nothing real."""

    name = "simulated"

    def __init__(self, cost=1, actual_cost="same", fail=False, fail_actual_cost=None):
        self.cost = cost
        self.actual_cost = actual_cost
        self.fail = fail
        self.fail_actual_cost = fail_actual_cost
        self.calls = 0

    def estimate_cost(self, request):
        return self.cost

    def capability_profile(self):
        # SYNTHETIC test profile. It describes the fake provider only; it says nothing about Revana.
        return {"name": "simulated", "verified": True, "synthetic": True, "max_prompt_chars": None,
                "max_reference_assets": None, "max_segment_seconds": None, "supported_reference_types": None,
                **getattr(self, "profile_overrides", {})}

    def _submit(self, request, output_path, reservation):
        self.calls += 1
        if self.fail:
            raise ProviderFailure("simulated failure", actual_cost=self.fail_actual_cost)
        if output_path.exists():
            raise GenerationFailed("OUTPUT_EXISTS", f"Refusing to overwrite {output_path}")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(
            f"SIMULATED VIDEO {request.project} seg {request.segment_index} v{request.target_version} "
            f"params={sorted(request.params.items())} call={self.calls}".encode()
        )
        actual = self.cost if self.actual_cost == "same" else self.actual_cost
        return GenerationResult(output_path, actual_cost=actual, external_task_id=f"sim-{reservation.id}")
