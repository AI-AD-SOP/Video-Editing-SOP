"""Owner approvals of assets (character sheet, character references, product images, style reference), hash-bound.

Authority: the `asset_approvals` table (written only through an owner console confirmation). The manifest's
`approval_status` field is a convenience copy; a manifest that says "approved" without a matching owner record is
reported as MANIFEST_APPROVAL_UNBACKED and does not count.

An approval is valid only while the asset file still has the approved SHA-256 and the manifest still lists that hash.
Any change makes it stale. Approval order avoids circularity:
    1. reference assets may be GENERATED before any approval (gate profile "reference_asset": budget + SOP only);
    2. the owner approves the character sheet / product images (studio asset approve);
    3. the owner approves the creative plan (studio plan approve), which binds the approved-asset set;
    4. segment video generation requires both (gate profile "segment_video").
"""

import hashlib
import json
from pathlib import Path

from .. import db, human
from .observations import ContinuityError

APPROVABLE = ("character_sheet", "character_derived", "packaging_image", "style_reference_video",
              "environment_reference", "prop_reference", "voice_sample", "wardrobe_reference", "brand_guidance",
              "boundary_frame", "other")


def _manifest(pdir):
    return json.loads((pdir / "assets" / "manifest.json").read_text(encoding="utf-8"))


def _file_sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def asset_subject(project, asset_id, sha256, decision):
    return f"asset-{decision}:{project}:{asset_id}:{sha256}"


def decide_asset(studio, project, asset_id, confirmation, *, decision="approved", notes=None):
    """OWNER ONLY. Record an approval/rejection of one exact asset file (console confirmation)."""
    if decision not in ("approved", "rejected", "withdrawn"):
        raise ContinuityError("BAD_DECISION", decision)
    pdir = Path(studio.root) / "projects" / project
    man = _manifest(pdir)
    a = next((x for x in man.get("assets", []) if x.get("asset_id") == asset_id), None)
    if a is None:
        raise ContinuityError("NO_SUCH_ASSET", asset_id)
    if a.get("type") == "script":
        raise ContinuityError("SCRIPT_IS_LOCKED", "the script is locked by its fingerprint, not by asset approval")
    path = pdir / a["path"]
    if not path.is_file() or _file_sha(path) != a.get("sha256"):
        raise ContinuityError("ASSET_FILE_CHANGED", f"{asset_id}: the file on disk does not match the manifest hash")
    human.require(confirmation, asset_subject(project, asset_id, a["sha256"], decision))
    with db.transaction(studio.conn):
        studio.conn.execute(
            "INSERT INTO asset_approvals(project, asset_id, asset_version, asset_sha256, asset_type, decision, notes, "
            "channel, operator, confirmation_nonce, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (project, asset_id, str(a.get("version")), a["sha256"], a.get("type"), decision, notes,
             confirmation.channel, confirmation.operator, confirmation.nonce, studio.now_iso()))
    # keep the manifest's convenience copy in step (this command is run by the owner)
    a["approval_status"] = "approved" if decision == "approved" else ("rejected" if decision == "rejected" else "pending")
    (pdir / "assets" / "manifest.json").write_text(json.dumps(man, indent=2, ensure_ascii=False), encoding="utf-8")


# wardrobe_reference: an outfit crop (neck down, no face) from approved footage (OD-028 extended, Robert SEG26 v1:
# the green dress described only in words came out teal with a different neckline)
DERIVABLE = ("environment_reference", "voice_sample", "wardrobe_reference")
DERIVED_TOPIC = "derived_reference_assets_need_no_separate_approval"


def _derived_decision(root):
    f = Path(root) / "config" / "owner_decisions.json"
    try:
        ds = json.loads(f.read_text(encoding="utf-8-sig")).get("decisions", [])
    except (OSError, ValueError):
        return None
    return next((d for d in ds if d.get("topic") == DERIVED_TOPIC and d.get("status") == "active"), None)


def derived_status(studio, project, a, pdir):
    """Owner decision OD-028: an environment frame or voice sample cut from owner-APPROVED segment footage is valid
    without a separate asset approval, while (a) the decision is active, (b) the source segment is still validly
    approved at exactly that version and footage hash, and (c) the asset file still has its manifest hash.
    Returns (valid, reason) or None when the rule does not apply. Never covers character sheets, products or claims."""
    src = a.get("derived_from_segment")
    if a.get("type") not in DERIVABLE or not isinstance(src, dict):
        return None
    od = _derived_decision(studio.root)
    if od is None:
        return None
    aid = a.get("asset_id")
    from ..segments import SegmentManager
    sm = SegmentManager(studio)
    try:
        seg = sm.get(project, int(src.get("segment")))
    except Exception:  # noqa: BLE001 - unknown segment
        return False, f"{aid}: derived from unknown segment {src.get('segment')}"
    ok, why = sm.approval_status(project, seg.index)
    if not ok:
        return False, f"{aid}: source segment is not validly approved ({why})"
    if seg.approved_version != src.get("version") or seg.approved_hash != src.get("footage_sha256"):
        return False, f"{aid}: source footage is no longer the owner-approved version (stale derived reference)"
    path = pdir / a["path"]
    if not path.is_file() or _file_sha(path) != a.get("sha256"):
        return False, f"{aid}: the file changed on disk (stale derived reference)"
    return True, f"derived from owner-approved SEG{seg.index:02d} v{seg.approved_version} ({od.get('id')})"


CROP_TOPIC = "verified_crops_of_approved_assets_need_no_separate_approval"


def _decision(root, topic):
    f = Path(root) / "config" / "owner_decisions.json"
    try:
        ds = json.loads(f.read_text(encoding="utf-8-sig")).get("decisions", [])
    except (OSError, ValueError):
        return None
    return next((d for d in ds if d.get("topic") == topic and d.get("status") == "active"), None)


def _crop_pixels(path, rect=None):
    import subprocess
    from ..research.media import _tool
    vf = ["-vf", "crop={w}:{h}:{x}:{y}".format(**rect)] if rect else []
    r = subprocess.run([_tool("ffmpeg"), "-v", "error", "-i", str(path), *vf, "-f", "rawvideo", "-pix_fmt", "rgb24",
                        "-"], capture_output=True, timeout=120)
    return r.stdout if r.returncode == 0 else None


def crop_status(studio, project, a, pdir, man, _depth=0):
    """Owner decision OD-061: an exact pixel crop of an owner-approved asset (manifest `cropped_from`:
    {asset_id, x, y, w, h}) is valid without a separate approval while the decision is active, the source is still
    validly approved, the crop file keeps its manifest hash, and its decoded pixels equal a re-crop of the source.
    Returns (valid, reason) or None when the rule does not apply."""
    src = a.get("cropped_from")
    if not isinstance(src, dict) or _depth > 3:
        return None
    od = _decision(studio.root, CROP_TOPIC)
    if od is None:
        return None
    aid = a.get("asset_id")
    ok, why, _ = asset_status(studio, project, src.get("asset_id"), pdir, man, _depth=_depth + 1)
    if not ok:
        return False, f"{aid}: crop source {src.get('asset_id')} is not validly approved ({why})"
    parent = next(x for x in man["assets"] if x.get("asset_id") == src.get("asset_id"))
    path = pdir / a["path"]
    if not path.is_file() or _file_sha(path) != a.get("sha256"):
        return False, f"{aid}: the file changed on disk (stale crop)"
    try:
        rect = {k: int(src[k]) for k in ("x", "y", "w", "h")}
    except (KeyError, TypeError, ValueError):
        return False, f"{aid}: cropped_from needs integer x, y, w, h"
    mine, theirs = _crop_pixels(path), _crop_pixels(pdir / parent["path"], rect)
    if not mine or mine != theirs:
        return False, f"{aid}: pixels do not match a crop of {src.get('asset_id')} (edited or wrong rectangle)"
    return True, f"exact crop of owner-approved {src.get('asset_id')} ({od.get('id')})"


def asset_status(studio, project, asset_id, pdir=None, manifest=None, _depth=0):
    """(valid, reason, approval_row_id)."""
    pdir = pdir or Path(studio.root) / "projects" / project
    man = manifest or _manifest(pdir)
    a = next((x for x in man.get("assets", []) if x.get("asset_id") == asset_id), None)
    if a is None:
        return False, f"{asset_id} is not registered", None
    row = studio.conn.execute("SELECT * FROM asset_approvals WHERE project=? AND asset_id=? ORDER BY id DESC LIMIT 1",
                              (project, asset_id)).fetchone()
    # an explicit owner rejection/withdrawal always wins; otherwise a derived reference stands on its source footage
    if row is None or (row["decision"] == "approved" and row["asset_sha256"] != a.get("sha256")):
        d = derived_status(studio, project, a, pdir) or crop_status(studio, project, a, pdir, man, _depth)
        if d is not None:
            return d[0], d[1], None
    if row is None:
        if a.get("approval_status") == "approved":
            return False, f"{asset_id}: manifest says approved but there is no owner approval record " \
                          "(MANIFEST_APPROVAL_UNBACKED)", None
        return False, f"{asset_id} is not approved by the owner", None
    if row["decision"] != "approved":
        return False, f"{asset_id}: latest owner decision is '{row['decision']}'", row["id"]
    if row["asset_sha256"] != a.get("sha256"):
        return False, f"{asset_id}: the approved file version was replaced; renewed owner approval required (stale)", row["id"]
    path = pdir / a["path"]
    if not path.is_file() or _file_sha(path) != row["asset_sha256"]:
        return False, f"{asset_id}: the approved file changed on disk (stale approval)", row["id"]
    return True, "approved", row["id"]


def all_asset_status(studio, project):
    pdir = Path(studio.root) / "projects" / project
    man = _manifest(pdir)
    out = {}
    for a in man.get("assets", []):
        if a.get("type") == "script":
            continue
        ok, why, rid = asset_status(studio, project, a["asset_id"], pdir, man)
        out[a["asset_id"]] = {"type": a.get("type"), "valid": ok, "reason": why, "approval_id": rid,
                              "sha256": a.get("sha256")}
    return out


__all__ = ["decide_asset", "asset_status", "all_asset_status", "asset_subject"]
