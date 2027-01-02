"""Import a reviewed research dataset (JSON) into the database through the guarded store API.

Dataset files live in knowledge/advertising/datasets/ and are tracked in Git, so the research survives even if the
database is lost. References inside a file use local keys ("src:tiktok-codes", "rf:...", "ad:...") that the
importer resolves to database IDs. Re-importing is idempotent: existing sources, findings and principles are skipped.

Format:
{"dataset": "...", "synthetic": false, "objective": {...},
 "sources": [{"key": "...", <add_source fields>}],
 "ads": [{"key": "...", "source": "src-key", <add_ad fields>, "observations": [<add_observation fields>]}],
 "findings": [{"key": "...", "source": "src-key", "ad": "ad-key"?, <add_finding fields>}],
 "contradictions": [["rf-key", "rf-key", "note"]],
 "principles": [{<add_principle fields>, "supporting": ["rf-key"], "contradicting": ["rf-key"]}]}
"""

import json
from pathlib import Path

from .store import ResearchError, url_key


def import_dataset(store, path) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    synthetic = bool(data.get("synthetic", False))
    keys, report = {}, {"created": {}, "skipped": {}, "errors": []}

    def bump(kind, d):
        report[d][kind] = report[d].get(kind, 0) + 1

    for s in data.get("sources", []):
        spec = {k: v for k, v in s.items() if k != "key"}
        existing = store.find_source(spec["url"])
        if existing:
            keys[s["key"]] = existing["uid"]
            bump("sources", "skipped")
            continue
        keys[s["key"]] = store.add_source(**spec, synthetic=synthetic)["uid"]
        bump("sources", "created")

    for a in data.get("ads", []):
        spec = {k: v for k, v in a.items() if k not in ("key", "source", "observations")}
        try:
            ad = store.add_ad(source_uid=keys[a["source"]], **spec, synthetic=synthetic)
            keys[a["key"]] = ad["uid"]
            bump("ads", "created")
            for o in a.get("observations", []):
                store.add_observation(ad_uid=ad["uid"], **o)
                bump("observations", "created")
        except ResearchError as e:
            if e.code != "DUPLICATE_AD":
                raise
            row = store.conn.execute("SELECT uid FROM ad_records WHERE source_uid = ? AND advertiser = ?",
                                     (keys[a["source"]], a["advertiser"])).fetchone()
            keys[a["key"]] = row["uid"] if row else None
            bump("ads", "skipped")

    for f in data.get("findings", []):
        spec = {k: v for k, v in f.items() if k not in ("key", "source", "ad")}
        try:
            rec = store.add_finding(source_uid=keys[f["source"]], ad_uid=keys.get(f.get("ad")) if f.get("ad") else None,
                                    **spec, synthetic=synthetic)
            keys[f["key"]] = rec["uid"]
            bump("findings", "created")
        except ResearchError as e:
            if e.code != "DUPLICATE_FINDING":
                raise
            keys[f["key"]] = e.message.split()[-1]
            bump("findings", "skipped")

    for a, b, note in data.get("contradictions", []):
        store.mark_contradiction(keys[a], keys[b], note)

    for p in data.get("principles", []):
        spec = {k: v for k, v in p.items() if k not in ("supporting", "contradicting")}
        try:
            store.add_principle(**spec, supporting_findings=[keys[k] for k in p.get("supporting", [])],
                                contradicting_findings=[keys[k] for k in p.get("contradicting", [])],
                                synthetic=synthetic)
            bump("principles", "created")
        except ResearchError as e:
            if e.code != "DUPLICATE_PRINCIPLE":
                raise
            bump("principles", "skipped")

    obj = data.get("objective")
    if obj:
        exists = store.conn.execute("SELECT uid FROM research_objectives WHERE objective = ?",
                                    (obj["objective"],)).fetchone()
        if not exists:
            uid = store.open_objective(obj["objective"], obj.get("questions", []), synthetic=synthetic)
            store.complete_objective(uid, obj.get("summary", ""), obj.get("gaps", []))
    return report


__all__ = ["import_dataset", "url_key"]
