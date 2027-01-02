"""Continuity discrepancy classification: every finding gets a category AND the reason it got it.

Categories (ordered from most to least serious):
    blocking                  production must not proceed (script, claims, approvals, identity, product accuracy)
    requires_repair           the footage (or plan) is wrong and must be fixed before continuing
    requires_plan_adjustment  the accepted footage differs acceptably; the NEXT segment's opening must adopt it
    requires_human_inspection the property matters but was not verified; a person must look
    unknown                   not inspected and not decisive here
    minor_acceptable          a small variation that does not damage continuity or the intended style
    intentional_change        a documented narrative change (reason recorded)
    not_applicable            the property does not apply to this kind of transition

Hard rules (never weakened by a subjective classification):
  * script/dialogue, claims, approvals and product accuracy problems are always `blocking`;
  * a permanent identity change is always at least `requires_repair` (blocking at planning time);
  * an AI interpretation alone can never turn a must-match property into a pass.
"""

from dataclasses import asdict, dataclass, field

CATEGORIES = ("blocking", "requires_repair", "requires_plan_adjustment", "requires_human_inspection", "unknown",
              "minor_acceptable", "intentional_change", "not_applicable")
STOPS_PRODUCTION = {"blocking", "requires_repair", "requires_human_inspection"}
PROTECTED_AREAS = {"dialogue", "script", "claims", "approval", "product", "identity"}


@dataclass
class Discrepancy:
    code: str
    category: str
    area: str                 # dialogue, identity, wardrobe, grooming, props, product, position, time, location, ...
    entity: str
    field: str
    planned: object = None
    observed: object = None
    reason: str = ""
    method: str = "deterministic"   # deterministic | ai_judgment | human
    evidence: list = field(default_factory=list)
    where: str = ""                # shot id or contract id (A->B) the finding belongs to

    def __post_init__(self):
        if self.category not in CATEGORIES:
            raise ValueError(f"unknown discrepancy category {self.category}")
        # protected areas cannot be softened below 'requires_repair' by anyone's judgment
        if self.area in ("dialogue", "script", "claims", "approval", "product") and self.category not in (
                "blocking", "requires_human_inspection", "not_applicable", "intentional_change"):
            self.category = "blocking"
            self.reason += " [protected area: script/claims/approval/product accuracy is never a minor variation]"
        if self.area == "identity" and self.category in ("minor_acceptable", "requires_plan_adjustment", "unknown"):
            self.category = "requires_repair"
            self.reason += " [permanent identity may not drift]"

    def to_dict(self):
        return asdict(self)


def stops_production(discrepancies, accepted_adjustments=()):
    """Discrepancies that block the next generation. Plan adjustments block until the owner accepted them."""
    accepted = {(a.get("entity"), a.get("field")) for a in accepted_adjustments}
    out = []
    for d in discrepancies:
        if d.category in STOPS_PRODUCTION:
            out.append(d)
        elif d.category == "requires_plan_adjustment" and (d.entity, d.field) not in accepted:
            out.append(d)
    return out


def summary(discrepancies):
    counts = {}
    for d in discrepancies:
        counts[d.category] = counts.get(d.category, 0) + 1
    return counts


__all__ = ["Discrepancy", "CATEGORIES", "STOPS_PRODUCTION", "stops_production", "summary"]
