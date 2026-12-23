# agy-token-awareness

A lightweight, **strictly read-only** [Antigravity](https://antigravity.google) (`agy`) skill that makes your agent aware of:

- **Remaining account quota ("tokens left")** — live 5h and weekly percentages plus reset timers for both Gemini and Claude buckets (same data source as `agy usage --json` and WAHA's `/account status`).
- **Active model in use** — exact model name read directly from the latest `PLANNER_RESPONSE` in `transcript.jsonl` (including recent model switches).
- **Live context window usage** — active prompt tokens (`input + cache_read`), cache split, last output tokens, remaining headroom, and step count.

No hardcoded verdict thresholds: the script reports **raw telemetry only** so the agent decides how to pace work or suggest `/compact`.

## Note on Claude Weekly Quota

100% remaining on Claude is **not** comparable to 100% on Gemini — Claude's weekly bucket is roughly **~250K tokens total** for the entire week. The skill explicitly calls this out so the agent doesn't blindly steer big multi-step tasks onto Claude.

## Safety Guarantee

- **Strictly read-only.** Never swaps Windows Credential Manager entries (`gemini:antigravity`), never modifies saved tokens, never starts logins.
- Supports optional [WAHA-AGY-Bridge](https://github.com/r0bledas/WAHA-AGY-Bridge) integration (`agy_accounts.py`) for profile/email display and `--all-accounts` backup inspection via read-only CloudCode API.

## Install

Copy this folder into your workspace or global skills directory:

```bash
git clone https://github.com/r0bledas/agy-token-awareness.git .agents/skills/token-awareness
```

On Windows with `AGY-Portable` / `WAHA-AGY-Bridge`, set `AGY_DIR` (and optionally `WAHA_DIR`) or pass `--agy-dir` / `--waha-dir`.

## Direct Usage

```bash
# Active account quota + live model + context window
python .agents/skills/token-awareness/token_status.py --conv <CONVERSATION_ID>

# With backup accounts check (read-only API, requires agy_accounts.py)
python .agents/skills/token-awareness/token_status.py --conv <CONVERSATION_ID> --all-accounts

# Context window only (skip quota CLI call)
python .agents/skills/token-awareness/token_status.py --conv <CONVERSATION_ID> --context-only

# Machine-readable JSON
python .agents/skills/token-awareness/token_status.py --conv <CONVERSATION_ID> --json
```

## Example Output

```text
Account: default (you@example.com)
Active bucket: gemini
  Gemini [ACTIVE]: 5h: 67.0% left (resets 3h 56m) | Weekly: 30.8% left (resets 3d 17h)
  Claude: 5h: 100.0% left | Weekly: 100.0% left

Conversation: 78ea749b (explicit)
Model: gemini-helium-high
Context: 107,575 / 1,000,000 (10.8% of 1M)
Cached: 103,210 | New input: 4,365 | Last output: 143
Headroom: 892,425 | Steps: 1447
```

## Requirements

- Python 3.9+ (standard library only, zero pip dependencies).
- `agy` CLI installed (on `PATH` or via `--agy-dir` / `AGY_DIR`).

## License

MIT
