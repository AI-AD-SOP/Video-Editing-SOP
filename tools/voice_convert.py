"""Give a recording another voice, on this computer and for free (Seed-VC, https://github.com/Plachtaa/seed-vc, GPL-3.0).

    python tools/voice_convert.py setup                              install once (about 5 GB, in ~/voice-tools)
    python tools/voice_convert.py convert SOURCE VOICE OUT           the words of SOURCE in the voice of VOICE (wav files)
    python tools/voice_convert.py batch jobs.json                    [{"source": wav, "target": wav, "output": wav}, ...]
        --keep-intonation   keep the ups and downs of SOURCE; without it the pitch follows VOICE (best for a single word)
        --steps N           25 is the default, 15 is faster

VOICE is 5-25 seconds of clean speech of a character made for our ads, or of someone who gave permission.
Without a graphics card one second of speech takes about 15-30 seconds, so convert only what has to change.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import types
from pathlib import Path

HOME = Path(os.environ.get("VOICE_TOOLS") or Path.home() / "voice-tools")
REPO, COMMIT = "https://github.com/Plachtaa/seed-vc.git", "51383efd921027683c89e5348211d93ff12ac2a8"
TORCH = ["torch==2.15.0", "torchaudio==2.11.1"]
PACKAGES = ["accelerate==1.16.0", "descript-audio-codec==1.0.0", "einops==0.8.0", "huggingface-hub==0.36.2", "hydra-core==1.3.2",
            "librosa==0.10.2", "munch==4.0.0", "numpy==1.26.4", "pydub==0.25.1", "python-dotenv==1.2.4", "pyyaml==6.0.4",
            "scipy==1.13.1", "setuptools==78.1.0", "soundfile==0.12.1", "transformers==4.46.3"]


def venv_python():
    return HOME / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def setup():
    code = HOME / "seed-vc"
    HOME.mkdir(parents=True, exist_ok=True)
    if not (code / "inference.py").is_file():
        subprocess.run(["git", "clone", "--quiet", REPO, str(code)], check=True)
        subprocess.run(["git", "-C", str(code), "checkout", "--quiet", COMMIT], check=True)
    if not venv_python().is_file():
        subprocess.run([sys.executable, "-m", "venv", str(HOME / "venv")], check=True)
    pip = [str(venv_python()), "-m", "pip", "install", "--quiet", "--disable-pip-version-check"]
    cpu = ["--index-url", "https://download.pytorch.org/whl/cpu"] if os.name == "nt" else []
    subprocess.run([*pip, *TORCH, *cpu], check=True)
    subprocess.run([*pip, *PACKAGES], check=True)
    print(f"Voice tool ready in {HOME}. The first conversion also downloads its models (about 3 GB).")


def convert(jobs, keep_intonation, steps):
    if not venv_python().is_file() or not (HOME / "seed-vc" / "inference.py").is_file():
        sys.exit("The voice tool is not installed yet. Run: python tools/voice_convert.py setup")
    jobs = [{k: str(Path(j[k]).resolve()) for k in ("source", "target", "output")} for j in jobs]
    for j in jobs:
        for k in ("source", "target"):
            if not Path(j[k]).is_file():
                sys.exit(f"File not found: {j[k]}")
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "jobs.json"
        f.write_text(json.dumps({"jobs": jobs, "f0": keep_intonation, "steps": steps}), encoding="utf-8")
        env = {**os.environ, "PYTORCH_ENABLE_MPS_FALLBACK": "1", "PYTHONUTF8": "1"}
        subprocess.run([str(venv_python()), str(Path(__file__).resolve()), "_run", str(f)], check=True, env=env)


def _run(path):
    """Inside the voice tool's own Python: load the models once, then convert every job."""
    spec = json.loads(Path(path).read_text(encoding="utf-8"))
    os.chdir(HOME / "seed-vc")
    sys.path.insert(0, str(HOME / "seed-vc"))
    import inference
    import soundfile
    import torchaudio

    saved = {}

    def save(out, wave, rate):        # torchaudio.save needs an extra package on this version
        saved["path"] = out
        soundfile.write(out, wave.squeeze(0).numpy(), rate)

    torchaudio.save = save
    args = types.SimpleNamespace(diffusion_steps=spec["steps"], length_adjust=1.0, inference_cfg_rate=0.7, f0_condition=spec["f0"],
                                 auto_f0_adjust=spec["f0"], semi_tone_shift=0, checkpoint=None, config=None, fp16=False,
                                 source=None, target=None, output=None)
    models = inference.load_models(args)
    inference.load_models = lambda a: models
    with tempfile.TemporaryDirectory() as tmp:
        for n, j in enumerate(spec["jobs"], 1):
            args.source, args.target, args.output = j["source"], j["target"], tmp
            inference.main(args)
            Path(j["output"]).parent.mkdir(parents=True, exist_ok=True)
            Path(j["output"]).write_bytes(Path(saved["path"]).read_bytes())
            print(f"[{n}/{len(spec['jobs'])}] {j['output']}", flush=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("setup")
    c = sub.add_parser("convert")
    for name in ("source", "voice", "out"):
        c.add_argument(name)
    b = sub.add_parser("batch")
    b.add_argument("jobs")
    for p in (c, b):
        p.add_argument("--keep-intonation", action="store_true")
        p.add_argument("--steps", type=int, default=25)
    r = sub.add_parser("_run")
    r.add_argument("spec")
    a = ap.parse_args(argv)
    if a.cmd == "setup":
        setup()
    elif a.cmd == "_run":
        _run(a.spec)
    else:
        jobs = json.loads(Path(a.jobs).read_text(encoding="utf-8")) if a.cmd == "batch" else \
            [{"source": a.source, "target": a.voice, "output": a.out}]
        convert(jobs, a.keep_intonation, a.steps)


if __name__ == "__main__":
    main()
