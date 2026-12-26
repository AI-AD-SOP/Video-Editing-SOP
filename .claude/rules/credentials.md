# Rule: Credentials (protected)

- API keys live only in `.env`, which is git-ignored and blocked from Claude's direct reading.
- Scripts load keys from environment variables at runtime; never hard-code them.
- Never print, log, echo, or commit a key. Mask keys in any error output.
- If a key appears anywhere it should not, tell the owner immediately so they can rotate it.
