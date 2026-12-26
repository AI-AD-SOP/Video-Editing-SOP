"""Phase 9: evidence-based multimodal inspection, QC, defect records and selective repair.

Layers (each records WHAT it measured and HOW; nothing is assumed):
    media        ffprobe / FFmpeg helpers, fingerprints, decode check          (deterministic)
    technical    spec compliance, black / frozen / duplicate frames, timestamps (deterministic measurements)
    audio        presence, levels, clipping, silence, abrupt changes, A/V sync  (deterministic measurements)
    frames       targeted frame extraction + timestamped contact sheets, coverage (evidence for AI / human review)
    shots        shot-boundary detection compared with the shot plan           (deterministic + AI review)
    transcribe   interchangeable LOCAL speech transcription (Faster Whisper)    (statistical model, confidence kept)
    dialogue     exact script comparison against the immutable ledger          (deterministic over the transcript)
    review       AI / human review records bound to the evidence actually seen (judgment, labelled as such)
    defects      structured defect records (confirmed / suspected / hypothesis)
    qcbuild      consolidated QC report -> existing studio.qc state machine     (computed outcome)
    repair       least-destructive repair planning (levels 1-6)
    replace      precise local FFmpeg replacement + boundary inspection
    loop         repair execution, automatic re-inspection, bounded attempts
    reference    reference-advertisement analysis (research database; separate from production)
    cache        fingerprinted, resumable inspection runs

Honest limits: there is NO native continuous video or audio understanding here. Motion is judged from sampled frame
sequences and measurements; sound from measurements and transcripts. Every record says which.
"""

ANALYZER_VERSION = "9.0"
