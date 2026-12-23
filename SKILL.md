---
name: token-awareness
description: Check the active Google account's remaining quota ("tokens left" — 5h and weekly % plus reset timers for Gemini and Claude buckets, read-only), the current model in use, and live context window usage. Use whenever the user asks about tokens left, remaining quota, account status, whether they are about to hit a limit, which model is active, context size, or before starting a large multi-step task.
---

# Quota ("Tokens Left") & Active Model Awareness

Runs a single **strictly read-only** helper script (`token_status.py` in this skill directory) that reports raw telemetry:
1. Active account + live 5h and weekly quota remaining (via `agy usage --json`, or `agy_accounts.py` if present; NEVER swaps credentials).
2. Exact current model in use + live context window usage from `transcript.jsonl`.

Always pass your own `Conversation ID` from `<user_information>` so you inspect this exact session instead of a sibling chat or subagent.

## Usage

```bash
python <SKILL_DIR>/token_status.py --conv <CONVERSATION_ID>
```

Optional flags:

- `--agy-dir <path>` / `AGY_DIR`: path to an AGY-Portable install (optional; auto-falls back to `agy` on `PATH`).
- `--waha-dir <path>` / `WAHA_DIR`: path to WAHA-AGY-Bridge (optional; enables profile email lookup and `--all-accounts`).
- `--all-accounts`: also checks other saved backup accounts via read-only CloudCode API (requires `agy_accounts.py`; no vault swapping; expired tokens will show an error until refreshed).
- `--context-only`: skip live quota lookup and only inspect `transcript.jsonl`.
- `--json`: machine-readable JSON output.
- `--limit <int>`: override inferred context window size (1M Gemini, 200K Claude, 128K GPT).

## Context Notes

- Use your own judgment on whether the remaining quota and context headroom fit the task at hand — do not rely on rigid hardcoded thresholds.
- Keep in mind that **Claude's weekly bucket is tiny** (~250K tokens total for the entire week), so 100% Claude is NOT equivalent to 100% Gemini. Do not treat Claude as a large spare pool for long multi-step work.
- Never guess remaining quota, active account, or active model from memory; always run `token_status.py`.
- Never swap or modify the live credential store from this skill during an active turn (on Windows, Credential Manager `gemini:antigravity` is shared across every `agy.exe` process for the user).
