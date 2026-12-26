"""Provider-neutral creative planning interface (SOP Section 02; GPT integration is a later phase).

Claude Code stays the production controller. A CreativePlanner (Claude in-session, a future OpenAI
client, a human, or a test fake) only DRAFTS or CRITIQUES records. It never approves, never spends
outside the budget guard, and its output must pass the same deterministic validators as any other
record. Swapping providers means writing a new CreativePlanner subclass, nothing else.

No external provider is implemented or connected. config/creative_providers.json lists them all
as disabled, with external sharing of brand assets NOT authorized.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path

from .errors import StudioError
from .validation import Issue, validate_ledger, validate_mega_context, validate_plan

TASK_KINDS = ("analyze_script", "draft_mega_context", "draft_shot_plan", "critique_plan", "draft_generation_brief",
              "qc_review")

SOURCE_HIERARCHY = (
    "1. safety, advertising and platform requirements",
    "2. explicit owner decisions, approved production rules, budget limits",
    "3. locked script, approved character/product assets, style reference",
    "4. approved project plan and scoped validated lessons",
    "5. advisory: advertising research and AI suggestions",
)


class CreativeProviderBlocked(StudioError):
    pass


@dataclass(frozen=True)
class CreativeTask:
    kind: str
    project_id: str
    inputs: dict                         # record references and contents the provider may see
    shares_brand_assets: bool = False    # True if inputs include Everwell images/video/script
    source_hierarchy: tuple = SOURCE_HIERARCHY


@dataclass
class CreativeResult:
    kind: str
    provider: str
    output: object
    method: str = "ai_judgment"          # AI output is never deterministic evidence
    issues: list = field(default_factory=list)


class CreativePlanner:
    """Subclass and implement _run(). `external=True` for anything that sends data off this computer."""

    name = "base"
    external = False

    def _run(self, task: CreativeTask):
        raise NotImplementedError


def load_provider_config(root) -> dict:
    path = Path(root) / "config" / "creative_providers.json"
    return json.loads(path.read_text(encoding="utf-8"))


def run_creative_task(root, planner: CreativePlanner, task: CreativeTask, context: dict = None) -> CreativeResult:
    """The single entry point for creative drafting/critique. Enforces authorization and validation."""
    if task.kind not in TASK_KINDS:
        raise CreativeProviderBlocked("BAD_TASK", f"unknown creative task kind {task.kind!r}")
    cfg = load_provider_config(root).get("providers", {}).get(planner.name)
    if cfg is None or not cfg.get("enabled"):
        raise CreativeProviderBlocked("PROVIDER_DISABLED", f"creative provider '{planner.name}' is not enabled")
    if planner.external:
        if task.shares_brand_assets and not cfg.get("external_sharing_authorized"):
            raise CreativeProviderBlocked("SHARING_NOT_AUTHORIZED",
                                          "the owner has not authorized sharing brand assets with this provider")
        if cfg.get("paid", True):
            raise CreativeProviderBlocked("PAID_PROVIDER_UNGUARDED",
                                          "paid external providers must be routed through the budget guard "
                                          "(not implemented until Phase 10)")
    output = planner._run(task)
    result = CreativeResult(task.kind, planner.name, output)
    ctx = context or {}
    if task.kind == "draft_mega_context":
        result.issues = validate_mega_context(output if isinstance(output, str) else "")
    elif task.kind == "draft_shot_plan":
        result.issues = validate_plan(ctx.get("ledger", {}), output, ctx.get("manifest", {"assets": []}),
                                      ctx.get("claims", {"claims": []}), ctx.get("settings", {}))
    elif task.kind == "analyze_script" and isinstance(output, dict) and "lines" in output:
        result.issues = validate_ledger(output)
    elif task.kind in ("critique_plan", "qc_review"):
        result.issues = [Issue("INFO", "AI_JUDGMENT", "advisory output; requires validation and owner review",
                               task.project_id, method="ai_judgment")]
    return result
