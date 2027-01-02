"""Budget guard: the single gatekeeper for every paid API request.

Flow for each paid request:
    reserve()  -> credits are held before anything is sent
    mark_submitted() -> request handed to the provider
    mark_completed() / mark_failed()  -> final cost recorded (actual if the API reports it)
    cancel()   -> releases a reservation that was never submitted
    reconcile() -> later correction when the provider reports the real cost

All decisions (allowed and blocked) are written to the append-only `budget_decisions` table.
Amounts are stored as integer micro-credits (1 credit = 1,000,000) to avoid rounding errors.
"""

import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

from . import db, human
from .errors import BudgetBlocked, ConfigError, StudioError

MICRO = Decimal(1_000_000)

MONEY_LIMIT_KEYS = (
    "max_credits_per_request",
    "max_credits_per_segment_including_retries",
    "max_credits_per_project",
    "max_credits_per_day",
)
COUNT_LIMIT_KEYS = (
    "max_generation_attempts_per_segment",
    "max_automatic_retries_per_segment",
)
REQUIRED_KEYS = (
    "paid_generation_enabled",
    *MONEY_LIMIT_KEYS,
    *COUNT_LIMIT_KEYS,
    "require_owner_confirmation_above_credits",
)
VALID_REASONS = ("initial", "auto_retry", "repair")
PENDING = ("reserved", "submitted")


# ---------------------------------------------------------------- helpers
def to_micro(value):
    """Convert a credit amount to integer micro-credits. Returns None if unknown/invalid."""
    if value is None or isinstance(value, bool):
        return None
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    if not d.is_finite() or d < 0:
        return None
    return int((d * MICRO).to_integral_value())


def from_micro(micro) -> str:
    if micro is None:
        return "unknown"
    return f"{(Decimal(micro) / MICRO).normalize():f}"


def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def request_fingerprint(project, segment_index, target_version, provider, model, params) -> str:
    """Identical fingerprint = the same attempt. Used to block accidental double submissions."""
    return sha256_text(
        canonical_json(
            {
                "project": project,
                "segment": int(segment_index),
                "target_version": int(target_version),
                "provider": provider,
                "model": model,
                "params": params,
            }
        )
    )


def validate_config(cfg: dict) -> dict:
    if not isinstance(cfg, dict):
        raise ConfigError("CONFIG_INVALID", "budget.json must contain a JSON object")
    missing = [k for k in REQUIRED_KEYS if k not in cfg]
    if missing:
        raise ConfigError("CONFIG_INVALID", f"budget.json is missing: {', '.join(missing)}")
    if not isinstance(cfg["paid_generation_enabled"], bool):
        raise ConfigError("CONFIG_INVALID", "paid_generation_enabled must be true or false")
    for k in (*MONEY_LIMIT_KEYS, "require_owner_confirmation_above_credits"):
        if to_micro(cfg[k]) is None:
            raise ConfigError("CONFIG_INVALID", f"{k} must be a number >= 0")
    for k in COUNT_LIMIT_KEYS:
        v = cfg[k]
        if isinstance(v, bool) or not isinstance(v, int) or v < 0:
            raise ConfigError("CONFIG_INVALID", f"{k} must be a whole number >= 0")
    if cfg.get("on_unknown_cost", "block") != "block":
        raise ConfigError("CONFIG_INVALID", "on_unknown_cost must be 'block' (no other mode is supported)")
    return cfg


def policy_view(cfg: dict) -> dict:
    """Only the fields that affect spending (comments and labels are ignored)."""
    return {k: cfg[k] for k in REQUIRED_KEYS}


def is_safe_baseline(cfg: dict) -> bool:
    return (not cfg["paid_generation_enabled"]) and all(to_micro(cfg[k]) == 0 for k in MONEY_LIMIT_KEYS)


def is_tightening_or_equal(new: dict, old: dict) -> bool:
    """True if `new` allows no more spending than `old` in every respect."""
    if new["paid_generation_enabled"] and not old["paid_generation_enabled"]:
        return False
    for k in MONEY_LIMIT_KEYS:
        if to_micro(new[k]) > to_micro(old[k]):
            return False
    for k in COUNT_LIMIT_KEYS:
        if new[k] > old[k]:
            return False
    # A higher confirmation threshold means FEWER owner confirmations -> that is a loosening.
    if to_micro(new["require_owner_confirmation_above_credits"]) > to_micro(
        old["require_owner_confirmation_above_credits"]
    ):
        return False
    return True


def read_paid_switch(root: Path, environ) -> bool:
    """Second, independent switch: ALLOW_PAID_REQUESTS=true in the environment or .env file.

    Only this one key is read from .env. Nothing from .env is ever printed or logged.
    """
    if environ is not None and "ALLOW_PAID_REQUESTS" in environ:
        return str(environ["ALLOW_PAID_REQUESTS"]).strip().lower() == "true"
    env_file = root / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if line.startswith("ALLOW_PAID_REQUESTS="):
                return line.split("=", 1)[1].strip().strip('"').strip("'").lower() == "true"
    return False


@dataclass(frozen=True)
class Reservation:
    id: int
    project: str
    segment_index: int
    provider: str
    model: str
    fingerprint: str
    estimated_micro: int
    reason: str


# ---------------------------------------------------------------- guard
class BudgetGuard:
    def __init__(self, studio):
        self.studio = studio
        self.conn = studio.conn

    # ---------------- configuration
    @property
    def config_path(self) -> Path:
        return self.studio.root / "config" / "budget.json"

    def load_config(self) -> dict:
        try:
            cfg = json.loads(self.config_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise ConfigError("CONFIG_MISSING", f"{self.config_path} not found")
        except json.JSONDecodeError as e:
            raise ConfigError("CONFIG_INVALID", f"budget.json is not valid JSON: {e}")
        return validate_config(cfg)

    def last_authorization(self):
        return self.conn.execute(
            "SELECT * FROM budget_authorizations ORDER BY id DESC LIMIT 1"
        ).fetchone()

    def _authorization_status(self, cfg: dict):
        """Return (ok, code, message). May record a baseline or a tightening (caller holds a transaction)."""
        policy = policy_view(cfg)
        phash = sha256_text(canonical_json(policy))
        last = self.last_authorization()
        now = self.studio.now_iso()
        if last is None:
            dec = self.matching_owner_decision(policy)
            if dec is not None and not is_safe_baseline(cfg):
                self.conn.execute(
                    "INSERT INTO budget_authorizations(config_json, config_hash, channel, operator, created_at) "
                    "VALUES (?,?,?,?,?)",
                    (canonical_json(policy), phash, f"owner-decision:{dec['id']}",
                     "standing limits recorded from the owner's instruction", now),
                )
                return True, "OK", f"standing limits set by owner decision {dec['id']}"
            if is_safe_baseline(cfg):
                self.conn.execute(
                    "INSERT INTO budget_authorizations(config_json, config_hash, channel, created_at) "
                    "VALUES (?,?,?,?)",
                    (canonical_json(policy), phash, "baseline-safe", now),
                )
                return True, "OK", "safe baseline recorded"
            return False, "CONFIG_UNAUTHORIZED", (
                "budget.json allows spending but no owner authorization matches it. Standing limits must equal an "
                "active owner decision (topic standing_spending_limits) in config/owner_decisions.json, or the owner "
                "runs 'studio budget authorize'. Limits are never raised automatically."
            )
        if last["config_hash"] == phash:
            return True, "OK", "matches last authorization"
        dec = self.matching_owner_decision(policy)
        if dec is not None:
            self.conn.execute(
                "INSERT INTO budget_authorizations(config_json, config_hash, channel, operator, created_at) "
                "VALUES (?,?,?,?,?)",
                (canonical_json(policy), phash, f"owner-decision:{dec['id']}",
                 "standing limits recorded from the owner's instruction", now),
            )
            return True, "OK", f"standing limits set by owner decision {dec['id']}"
        if is_tightening_or_equal(cfg, json.loads(last["config_json"])):
            self.conn.execute(
                "INSERT INTO budget_authorizations(config_json, config_hash, channel, created_at) "
                "VALUES (?,?,?,?)",
                (canonical_json(policy), phash, "auto-tightening", now),
            )
            return True, "OK", "tightening accepted automatically"
        return False, "CONFIG_UNAUTHORIZED", (
            "budget.json was loosened (more spending allowed) beyond the owner's standing limits. Stop and ask the "
            "owner for a new standing-limit decision (or 'studio budget authorize'); never raise limits yourself."
        )

    def matching_owner_decision(self, policy: dict):
        """OD-011 (owner, 2026-11-24): standing spending limits are set by an explicit owner decision recorded in
        config/owner_decisions.json (topic 'standing_spending_limits', status 'active', exact `limits`). Spending
        within those limits needs no further per-request or terminal authorization. The config must match the
        decision EXACTLY; any looser value is still blocked (limits are never raised automatically).
        Honest boundary: the decision file is a project file; its provenance is the decision log and Git history."""
        p = self.studio.root / "config" / "owner_decisions.json"
        try:
            decisions = json.loads(p.read_text(encoding="utf-8")).get("decisions", [])
        except (FileNotFoundError, json.JSONDecodeError):
            return None
        for d in decisions:
            if d.get("topic") == "standing_spending_limits" and d.get("status", "active") == "active" \
                    and isinstance(d.get("limits"), dict) and d["limits"] == policy:
                return d
        return None

    def authorization_subject(self, cfg: dict) -> str:
        return "budget:" + sha256_text(canonical_json(policy_view(cfg)))

    def pending_authorization_diff(self):
        """For display: (current_policy, last_authorized_policy_or_None)."""
        cfg = self.load_config()
        last = self.last_authorization()
        return policy_view(cfg), (json.loads(last["config_json"]) if last else None)

    def authorize_current_config(self, confirmation) -> None:
        """Record the owner's authorization of the current budget.json (needed to loosen limits)."""
        cfg = self.load_config()
        subject = self.authorization_subject(cfg)
        human.require(confirmation, subject)
        policy = policy_view(cfg)
        try:
            with db.transaction(self.conn):
                self.conn.execute(
                    "INSERT INTO budget_authorizations(config_json, config_hash, channel, operator, "
                    "confirmation_nonce, created_at) VALUES (?,?,?,?,?,?)",
                    (
                        canonical_json(policy),
                        subject.split(":", 1)[1],
                        confirmation.channel,
                        confirmation.operator,
                        confirmation.nonce,
                        self.studio.now_iso(),
                    ),
                )
        except Exception as e:
            if "UNIQUE" in str(e):
                from .errors import HumanConfirmationError

                raise HumanConfirmationError("REUSED", "This confirmation was already used.")
            raise

    # ---------------- accounting
    @staticmethod
    def _committed_sql() -> str:
        # pending -> estimate; finished -> actual if known, else estimate (conservative); cancelled -> 0
        return (
            "COALESCE(SUM(CASE WHEN status IN ('reserved','submitted') THEN estimated_micro "
            "WHEN status IN ('completed','failed') THEN COALESCE(actual_micro, estimated_micro) "
            "ELSE 0 END), 0)"
        )

    def committed_micro(self, where: str = "1=1", params=()) -> int:
        row = self.conn.execute(
            f"SELECT {self._committed_sql()} AS c FROM budget_transactions WHERE {where}", params
        ).fetchone()
        return int(row["c"])

    def summary(self) -> dict:
        today = self.studio.today()
        pending = self.conn.execute(
            "SELECT * FROM budget_transactions WHERE status IN ('reserved','submitted') ORDER BY id"
        ).fetchall()
        return {
            "total_committed": from_micro(self.committed_micro()),
            "today_committed": from_micro(self.committed_micro("created_day = ?", (today,))),
            "pending_count": len(pending),
            "pending_reserved": from_micro(sum(r["estimated_micro"] for r in pending)),
            "pending": [dict(r) for r in pending],
        }

    # ---------------- decisions
    def _log(self, *, project, segment_index, fingerprint, est_micro, allowed, code, message, tx_id=None):
        self.conn.execute(
            "INSERT INTO budget_decisions(created_at, project, segment_index, fingerprint, estimated_micro, "
            "allowed, code, message, transaction_id) VALUES (?,?,?,?,?,?,?,?,?)",
            (self.studio.now_iso(), project, segment_index, fingerprint, est_micro, int(allowed), code, message, tx_id),
        )

    def spend_confirmation_subject(self, fingerprint: str, estimated_cost) -> str:
        return f"spend:{fingerprint}:{to_micro(estimated_cost)}"

    def reserve(
        self,
        *,
        project: str,
        segment_index: int,
        target_version: int,
        provider: str,
        model: str,
        params: dict,
        estimated_cost,
        reason: str = "initial",
        purpose: str = "",
        owner_confirmation=None,
    ) -> Reservation:
        """Check every rule and, if all pass, hold the estimated credits. Raises BudgetBlocked otherwise."""
        fingerprint = request_fingerprint(project, segment_index, target_version, provider, model, params)
        est = to_micro(estimated_cost)
        blocked = None
        tx_id = None
        with db.transaction(self.conn):
            blocked = self._check(project, segment_index, fingerprint, est, reason, owner_confirmation,
                                  purpose=purpose)
            if blocked:
                self._log(project=project, segment_index=segment_index, fingerprint=fingerprint,
                          est_micro=est, allowed=False, code=blocked[0], message=blocked[1])
            else:
                now = self.studio.now_iso()
                cur = self.conn.execute(
                    "INSERT INTO budget_transactions(project, segment_index, provider, model, purpose, reason, "
                    "fingerprint, estimated_micro, status, confirmation_nonce, created_at, created_day, updated_at) "
                    "VALUES (?,?,?,?,?,?,?,?,'reserved',?,?,?,?)",
                    (project, segment_index, provider, model, purpose, reason, fingerprint, est,
                     owner_confirmation.nonce if owner_confirmation else None, now, self.studio.today(), now),
                )
                tx_id = cur.lastrowid
                self._log(project=project, segment_index=segment_index, fingerprint=fingerprint,
                          est_micro=est, allowed=True, code="RESERVED",
                          message=f"reserved {from_micro(est)} credits", tx_id=tx_id)
        if blocked:
            raise BudgetBlocked(*blocked)
        return Reservation(tx_id, project, segment_index, provider, model, fingerprint, est, reason)

    def _check(self, project, segment_index, fingerprint, est, reason, owner_confirmation, purpose=None):
        """Return None if allowed, else (code, message). Runs inside the reserve transaction.
        Segment index 0 holds reference assets (character sheets etc.); there the per-segment attempt and retry caps
        count per asset (its `purpose`), so one sheet's attempts never use up another sheet's. Credit limits are
        unchanged (still counted for the whole of segment 0, the project and the day)."""
        try:
            cfg = self.load_config()
        except ConfigError as e:
            return e.code, e.message
        ok, code, msg = self._authorization_status(cfg)
        if not ok:
            return code, msg
        if not cfg["paid_generation_enabled"]:
            return "PAID_DISABLED", "Paid generation is disabled in config/budget.json."
        if not read_paid_switch(self.studio.root, self.studio.environ):
            return "PAID_SWITCH_OFF", "ALLOW_PAID_REQUESTS is not 'true' (environment / .env)."
        if est is None:
            return "UNKNOWN_COST", "The cost of this request is unknown or invalid, so it is blocked."
        if reason not in VALID_REASONS:
            return "REASON_INVALID", f"reason must be one of {VALID_REASONS}"
        if est > to_micro(cfg["max_credits_per_request"]):
            return "OVER_REQUEST_LIMIT", (
                f"Estimated {from_micro(est)} credits exceeds max_credits_per_request "
                f"({cfg['max_credits_per_request']})."
            )
        dup = self.conn.execute(
            "SELECT id, status FROM budget_transactions WHERE fingerprint = ? AND status IN "
            "('reserved','submitted','completed') ORDER BY id DESC LIMIT 1",
            (fingerprint,),
        ).fetchone()
        if dup:
            kind = "DUPLICATE_PENDING" if dup["status"] in PENDING else "DUPLICATE_COMPLETED"
            return kind, f"An identical request already exists (transaction {dup['id']}, {dup['status']})."
        seg_where = "project = ? AND segment_index = ?"
        seg_args = (project, segment_index)
        if segment_index == 0:
            seg_where += " AND purpose IS ?"
            seg_args = (project, segment_index, purpose)
        # A request that failed BEFORE it was sent (its provider task never got a provider task id, 0 credits) was never
        # an attempt at the provider, so it does not use up one of the attempts.
        never_sent = ("(status = 'failed' AND COALESCE(actual_micro, 0) = 0 AND id IN (SELECT transaction_id FROM "
                      "provider_tasks WHERE transaction_id IS NOT NULL AND provider_task_id IS NULL AND state = 'failed'))")
        attempts = self.conn.execute(
            f"SELECT COUNT(*) AS n FROM budget_transactions WHERE {seg_where} AND status != 'cancelled' "
            f"AND NOT {never_sent}",
            seg_args,
        ).fetchone()["n"]
        if attempts >= cfg["max_generation_attempts_per_segment"]:
            return "MAX_ATTEMPTS", (
                f"Segment {segment_index} already has {attempts} attempts "
                f"(max_generation_attempts_per_segment = {cfg['max_generation_attempts_per_segment']})."
            )
        if reason == "auto_retry":
            retries = self.conn.execute(
                f"SELECT COUNT(*) AS n FROM budget_transactions WHERE {seg_where} AND reason = 'auto_retry' "
                "AND status != 'cancelled'",
                seg_args,
            ).fetchone()["n"]
            if retries >= cfg["max_automatic_retries_per_segment"]:
                return "MAX_AUTO_RETRIES", (
                    f"Automatic retry limit reached ({retries} of "
                    f"{cfg['max_automatic_retries_per_segment']}). Ask the owner before retrying."
                )
        checks = (
            ("OVER_SEGMENT_LIMIT", "max_credits_per_segment_including_retries", "project = ? AND segment_index = ?",
             (project, segment_index)),
            ("OVER_PROJECT_LIMIT", "max_credits_per_project", "project = ?", (project,)),
            ("OVER_DAILY_LIMIT", "max_credits_per_day", "created_day = ?", (self.studio.today(),)),
        )
        for code, key, where, params in checks:
            used = self.committed_micro(where, params)
            if used + est > to_micro(cfg[key]):
                return code, (
                    f"Already committed {from_micro(used)} + this {from_micro(est)} would exceed {key} "
                    f"({cfg[key]}). Pending reservations count toward this total."
                )
        if est > to_micro(cfg["require_owner_confirmation_above_credits"]):
            subject = f"spend:{fingerprint}:{est}"
            try:
                human.require(owner_confirmation, subject)
            except StudioError as e:
                return "OWNER_CONFIRMATION_REQUIRED", (
                    f"Requests above {cfg['require_owner_confirmation_above_credits']} credits need the "
                    f"owner's confirmation for this exact request ({e.code})."
                )
            used_nonce = self.conn.execute(
                "SELECT 1 FROM budget_transactions WHERE confirmation_nonce = ?", (owner_confirmation.nonce,)
            ).fetchone()
            if used_nonce:
                return "OWNER_CONFIRMATION_REQUIRED", "That confirmation was already used."
        return None

    # ---------------- lifecycle
    def _get_tx(self, tx_id):
        row = self.conn.execute("SELECT * FROM budget_transactions WHERE id = ?", (tx_id,)).fetchone()
        if row is None:
            raise BudgetBlocked("NO_SUCH_TRANSACTION", f"Transaction {tx_id} does not exist.")
        return row

    def _update(self, tx_id, allowed_from, **fields):
        with db.transaction(self.conn):
            row = self._get_tx(tx_id)
            if row["status"] not in allowed_from:
                raise BudgetBlocked(
                    "BAD_TRANSACTION_STATE",
                    f"Transaction {tx_id} is '{row['status']}', expected one of {allowed_from}.",
                )
            fields["updated_at"] = self.studio.now_iso()
            sets = ", ".join(f"{k} = ?" for k in fields)
            self.conn.execute(f"UPDATE budget_transactions SET {sets} WHERE id = ?", (*fields.values(), tx_id))
            if fields.get("actual_micro") is not None:
                self._record_reconciliation(row, fields["actual_micro"], "provider-final")
        return self._get_tx(tx_id)

    def verify_reservation(self, reservation: Reservation, fingerprint: str) -> None:
        """Providers call this before sending anything. Reservation must be live and match the request."""
        if not isinstance(reservation, Reservation):
            raise BudgetBlocked("NO_RESERVATION", "A budget reservation is required before submitting.")
        row = self._get_tx(reservation.id)
        if row["status"] != "reserved":
            raise BudgetBlocked("RESERVATION_NOT_LIVE", f"Reservation {reservation.id} is '{row['status']}'.")
        if row["fingerprint"] != fingerprint or reservation.fingerprint != fingerprint:
            raise BudgetBlocked("RESERVATION_MISMATCH", "This request does not match its reservation.")

    def mark_submitted(self, tx_id, external_task_id=None):
        return self._update(tx_id, ("reserved",), status="submitted", external_task_id=external_task_id)

    def mark_completed(self, tx_id, actual_cost=None):
        return self._update(tx_id, PENDING, status="completed", actual_micro=to_micro(actual_cost))

    def mark_failed(self, tx_id, actual_cost=None, error=""):
        return self._update(tx_id, PENDING, status="failed", actual_micro=to_micro(actual_cost), error=error[:2000])

    def cancel(self, tx_id):
        """Release a reservation that was never sent. Submitted requests cannot be cancelled here."""
        return self._update(tx_id, ("reserved",), status="cancelled")

    def _record_reconciliation(self, row, actual_micro, source):
        self.conn.execute(
            "INSERT INTO reconciliations(transaction_id, estimated_micro, actual_micro, difference_micro, source, "
            "created_at) VALUES (?,?,?,?,?,?)",
            (row["id"], row["estimated_micro"], actual_micro, actual_micro - row["estimated_micro"], source,
             self.studio.now_iso()),
        )

    def reconcile(self, tx_id, actual_cost, source="provider-report"):
        """Record the real cost reported later by the provider. Returns the difference (actual - estimate)."""
        actual = to_micro(actual_cost)
        if actual is None:
            raise BudgetBlocked("UNKNOWN_COST", "Cannot reconcile with an unknown or invalid cost.")
        with db.transaction(self.conn):
            row = self._get_tx(tx_id)
            if row["status"] not in ("completed", "failed"):
                raise BudgetBlocked("BAD_TRANSACTION_STATE", "Only finished transactions can be reconciled.")
            self.conn.execute(
                "UPDATE budget_transactions SET actual_micro = ?, updated_at = ? WHERE id = ?",
                (actual, self.studio.now_iso(), tx_id),
            )
            self._record_reconciliation(row, actual, source)
        return from_micro(actual - row["estimated_micro"])
