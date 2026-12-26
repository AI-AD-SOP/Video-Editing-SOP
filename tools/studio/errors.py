"""Error types used across the studio. Every block carries a machine-readable `code`."""


class StudioError(Exception):
    """Base class for all studio errors."""

    def __init__(self, code: str, message: str):
        super().__init__(f"[{code}] {message}")
        self.code = code
        self.message = message


class ConfigError(StudioError):
    """config/budget.json is missing, malformed, or contains invalid values."""


class BudgetBlocked(StudioError):
    """The budget guard refused a paid request."""


class GateBlocked(StudioError):
    """The approval gate refused to let a segment start generating."""


class ApprovedFootageProtected(GateBlocked):
    """An action would overwrite or regenerate footage that the owner approved."""


class InvalidTransition(StudioError):
    """A segment state change is not allowed by the state machine."""


class HumanConfirmationError(StudioError):
    """A human confirmation was missing, invalid, reused, or not given in an interactive terminal."""


class GenerationFailed(StudioError):
    """The provider reported a failed generation (the budget and state were updated accordingly)."""


class GenerationPending(StudioError):
    """The request was submitted (or may have been) and is not finished. The reservation stays held and the segment
    stays GENERATING until `studio provider resume` (or the owner's reconciliation) settles it. Never resubmit."""
