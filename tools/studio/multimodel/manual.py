"""Manual alternative (section 14): owner-managed ChatGPT use without any API, key or automation.

export_task()  writes exports/<task_uid>/ : TASK.md (what to paste), task.json, schema.json, the selected image
               files, and manifest.json (every file with SHA-256). Requires the owner's data grant for the provider
               "openai_manual" (sharing via the ChatGPT website is still sharing with OpenAI). Contains no secrets.
import_response()  reads the JSON the owner saved from ChatGPT and runs it through EXACTLY the same validation as an
               API result, recorded with source 'manual_external'. The studio never accesses ChatGPT conversations,
               memories, cookies or the website.
Claude-only production remains fully usable without any of this.
"""

import json
import shutil
from pathlib import Path

from . import data_policy, runner
from .bundle import sha_file, user_text


def export_task(studio, task_uid):
    task = runner.get_task(studio, task_uid)
    if task["status"] not in ("created", "exported"):
        raise runner.ModelTaskError("NOT_EXPORTABLE", f"{task_uid} is {task['status']}")
    bundle = runner.load_bundle(studio, task)
    data_policy.check(studio, task["project"], "openai_manual", bundle["categories"])
    out = Path(studio.root) / "exports" / task_uid
    if out.exists():
        shutil.rmtree(out)
    (out / "images").mkdir(parents=True)
    files = []
    for im in bundle["images"]:
        src = Path(studio.root) / im["file"]
        if sha_file(src) != im["sha256"]:
            raise runner.ModelTaskError("EVIDENCE_CHANGED", f"{im['id']} changed after the bundle was built")
        dst = out / "images" / f"{im['id']}{src.suffix.lower()}"
        shutil.copyfile(src, dst)
        files.append({"file": f"images/{dst.name}", "id": im["id"], "t": im["t"], "sha256": im["sha256"]})
    (out / "schema.json").write_text(json.dumps(bundle["schema"], indent=1), encoding="utf-8")
    task_doc = {k: bundle[k] for k in ("task_uid", "role", "template_version", "schema_name", "allowed_evidence_ids",
                                       "bundle_sha256")}
    (out / "task.json").write_text(json.dumps(task_doc, indent=1), encoding="utf-8")
    md = [f"# Model task {task_uid} ({task['role']})", "",
          "**How to use (owner, manually):** open ChatGPT, attach the images in `images/` in the listed order, paste "
          "everything below the line, and ask for the answer as one JSON object. Save the reply as `response.json` in "
          f"this folder, then run `studio reasoning import {task_uid} exports/{task_uid}/response.json`.", "",
          "Nothing here is sent automatically. Sharing these files with ChatGPT shares them with OpenAI.", "", "---", "",
          "## Instructions", bundle["instructions"], "", "## Required JSON schema", "```json",
          json.dumps(bundle["schema"], indent=1), "```", "", "## Task data", user_text(bundle)]
    (out / "TASK.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    manifest = {"task_uid": task_uid, "bundle_sha256": bundle["bundle_sha256"], "categories": bundle["categories"],
                "files": files + [{"file": n, "sha256": sha_file(out / n)} for n in ("TASK.md", "task.json",
                                                                                      "schema.json")],
                "contains_secrets": False}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    if task["status"] == "created":
        runner._set(studio, task_uid, "exported", f"manual bundle exports/{task_uid}")
    return {"folder": str(out.relative_to(studio.root)), "files": len(manifest["files"])}


def import_response(studio, task_uid, path, *, model_label="chatgpt (manual, model unknown)"):
    task = runner.get_task(studio, task_uid)
    if task["status"] != "exported":
        raise runner.ModelTaskError("NOT_EXPORTED", f"{task_uid} was not exported for manual use (status "
                                    f"{task['status']})")
    text = Path(path).read_text(encoding="utf-8").strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{"):]
    try:
        out = json.loads(text)
    except ValueError:
        from .providers import RawResponse
        return runner._store(studio, task, "manual_external", "openai_manual", model_label,
                             RawResponse("completed"), None, ["the imported file is not valid JSON"], "invalid")
    return runner.submit_output(studio, task_uid, out, source="manual_external", provider="openai_manual",
                                model=model_label)


__all__ = ["export_task", "import_response"]
