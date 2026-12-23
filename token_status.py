#!/usr/bin/env python3
"""Check live Antigravity (AGY) account quota remaining, active model, and context usage.

Strictly read-only: NEVER swaps credentials or modifies saved accounts.
Reports raw telemetry only so the agent can decide how to proceed.
"""

import argparse
import datetime
import json
import os
import shutil
import subprocess
import sys

DEFAULT_CONTEXT_LIMIT = 1_000_000


def detect_brain_dir() -> str:
    env_dir = os.environ.get("AGY_BRAIN_DIR")
    if env_dir:
        return env_dir
    agy_dir = os.environ.get("AGY_DIR", "")
    if agy_dir:
        candidate = os.path.join(agy_dir, "data", "home", ".gemini", "antigravity-cli", "brain")
        if os.path.isdir(candidate):
            return candidate
    home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    return os.path.join(home, ".gemini", "antigravity-cli", "brain")


def detect_agy_exe(agy_dir: str) -> str:
    if agy_dir:
        for rel in (
            os.path.join("Windows", "bin", "agy.exe"),
            os.path.join("bin", "agy"),
            os.path.join("core", "win", "agy.exe"),
        ):
            p = os.path.join(agy_dir, rel)
            if os.path.isfile(p):
                return p
    return shutil.which("agy") or shutil.which("agy.exe") or ""


def infer_context_limit(model: str) -> int:
    m = (model or "").lower()
    if "claude" in m:
        return 200_000
    if "gpt" in m:
        return 128_000
    return DEFAULT_CONTEXT_LIMIT


def model_quota_bucket(model_name: str) -> str:
    return "claude" if "claude" in (model_name or "").lower() else "gemini"


def _fmt_reset_in(reset_iso: str) -> str:
    if not reset_iso:
        return ""
    try:
        ts = datetime.datetime.fromisoformat(reset_iso.replace("Z", "+00:00"))
        now = datetime.datetime.now(datetime.timezone.utc)
        secs = max(0, int((ts - now).total_seconds()))
        if secs < 60:
            return f"{secs}s"
        mins = secs // 60
        if mins < 60:
            return f"{mins}m"
        hrs = mins // 60
        rem_m = mins % 60
        if hrs >= 24:
            days = hrs // 24
            rem_h = hrs % 24
            return f"{days}d {rem_h}h" if rem_h else f"{days}d"
        return f"{hrs}h {rem_m}m" if rem_m else f"{hrs}h"
    except Exception:
        return ""


def _parse_usage_json(data: dict) -> dict:
    groups = (((data or {}).get("command") or {}).get("data") or {}).get("groups") or []
    out = {"gemini": {}, "claude": {}}
    for g in groups:
        gname = (g.get("name") or "").lower()
        if "claude" in gname or "gpt" in gname or "3p" in gname:
            fam = "claude"
        elif "gemini" in gname:
            fam = "gemini"
        else:
            continue
        for b in g.get("buckets") or []:
            win = (b.get("window") or "").lower()
            if win not in ("weekly", "5h"):
                bid = (b.get("id") or "").lower()
                win = "weekly" if "weekly" in bid else ("5h" if "5h" in bid else "")
            if not win:
                continue
            frac = float(b.get("remaining_fraction") if b.get("remaining_fraction") is not None else 0.0)
            reset_iso = b.get("reset_time") or ""
            out[fam][win] = {
                "pct": round(frac * 100.0, 1),
                "reset_iso": reset_iso,
                "reset_in": _fmt_reset_in(reset_iso),
            }
    return out


def _run_agy_usage(agy_exe: str, agy_dir: str, timeout: int = 15):
    if not agy_exe or not os.path.isfile(agy_exe):
        return None, "agy executable not found (set AGY_DIR or ensure agy is on PATH)"
    env = os.environ.copy()
    if agy_dir:
        home = os.path.join(agy_dir, "data", "home")
        if os.path.isdir(home):
            env["USERPROFILE"] = home
            env["HOME"] = home
    kwargs = {}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            [agy_exe, "usage", "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=timeout,
            **kwargs,
        )
        raw = (proc.stdout or "").strip()
        if proc.returncode != 0 or not raw:
            return None, (proc.stderr or raw or f"agy usage exit {proc.returncode}").strip()[:200]
        for line in reversed(raw.splitlines()):
            line = line.strip()
            if line.startswith("{"):
                return _parse_usage_json(json.loads(line)), ""
        return None, "invalid usage JSON"
    except Exception as exc:
        return None, str(exc)


def find_latest_transcript(brain_dir: str):
    if not os.path.isdir(brain_dir):
        return None, None
    best_path = None
    best_conv = None
    best_mtime = -1.0
    for entry in os.scandir(brain_dir):
        if not entry.is_dir():
            continue
        p = os.path.join(entry.path, ".system_generated", "logs", "transcript.jsonl")
        if os.path.isfile(p):
            try:
                mt = os.path.getmtime(p)
            except OSError:
                continue
            if mt > best_mtime:
                best_mtime = mt
                best_path = p
                best_conv = entry.name
    return best_conv, best_path


def count_lines_fast(path: str) -> int:
    count = 0
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            count += chunk.count(b"\n")
    return count


def read_tail_planner_responses(path: str, max_bytes: int = 512 * 1024) -> list:
    size = os.path.getsize(path)
    start = max(0, size - max_bytes)
    with open(path, "rb") as f:
        f.seek(start)
        data = f.read()
    lines = data.decode("utf-8", errors="replace").splitlines()
    if start > 0 and lines:
        lines = lines[1:]
    out = []
    for line in reversed(lines):
        line = line.strip()
        if not line or '"PLANNER_RESPONSE"' not in line:
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        if obj.get("type") == "PLANNER_RESPONSE":
            out.append(obj)
            if len(out) >= 5:
                break
    return out


def read_context_info(conv_arg: str, brain_dir: str, limit_override: int) -> dict:
    source = "explicit" if conv_arg else "auto-latest"
    if conv_arg:
        conv_id = conv_arg.strip()
        transcript_path = os.path.join(
            brain_dir, conv_id, ".system_generated", "logs", "transcript.jsonl"
        )
    else:
        conv_id, transcript_path = find_latest_transcript(brain_dir)

    if not conv_id or not transcript_path or not os.path.isfile(transcript_path):
        return {"error": f"No transcript.jsonl found for conversation: {conv_arg or '(auto)'}"}

    recent_pr = read_tail_planner_responses(transcript_path)
    if not recent_pr:
        recent_pr = read_tail_planner_responses(transcript_path, max_bytes=os.path.getsize(transcript_path))
    total_steps = count_lines_fast(transcript_path)

    if not recent_pr:
        return {
            "conversation_id": conv_id,
            "source": source,
            "model": None,
            "previous_model": None,
            "active_context_tokens": 0,
            "input_tokens": 0,
            "cache_read_tokens": 0,
            "output_tokens": 0,
            "context_limit": limit_override or DEFAULT_CONTEXT_LIMIT,
            "pct_used": 0.0,
            "remaining_tokens": limit_override or DEFAULT_CONTEXT_LIMIT,
            "total_steps": total_steps,
        }

    last_pr = recent_pr[0]
    model = last_pr.get("model") or "unknown"
    prev_model = None
    for item in recent_pr[1:]:
        m = item.get("model")
        if m and m != model:
            prev_model = m
            break
    in_tok = int(last_pr.get("input_tokens") or 0)
    cache_tok = int(last_pr.get("cache_read_tokens") or 0)
    out_tok = int(last_pr.get("output_tokens") or 0)
    ctx_tok = in_tok + cache_tok
    limit = limit_override if limit_override > 0 else infer_context_limit(model)
    pct = round((ctx_tok / limit) * 100.0, 1) if limit > 0 else 0.0
    return {
        "conversation_id": conv_id,
        "source": source,
        "model": model,
        "previous_model": prev_model,
        "last_step_index": last_pr.get("step_index"),
        "last_timestamp": last_pr.get("created_at"),
        "active_context_tokens": ctx_tok,
        "input_tokens": in_tok,
        "cache_read_tokens": cache_tok,
        "output_tokens": out_tok,
        "context_limit": limit,
        "pct_used": pct,
        "remaining_tokens": max(0, limit - ctx_tok),
        "total_steps": total_steps,
    }


def read_account_quota(agy_dir: str, active_model: str, include_all: bool, waha_dir: str) -> dict:
    # Optional WAHA-AGY-Bridge integration when agy_accounts.py is available
    agy_accounts = None
    for cand in (waha_dir, os.getcwd()):
        if cand and os.path.isfile(os.path.join(cand, "agy_accounts.py")):
            if cand not in sys.path:
                sys.path.insert(0, cand)
            try:
                import agy_accounts as _aa
                agy_accounts = _aa
                break
            except Exception:
                pass

    bucket = model_quota_bucket(active_model or "")
    if agy_accounts and agy_dir:
        agy_accounts.configure(agy_dir)
        if agy_accounts.available():
            cur, cur_err = agy_accounts.current_account()
            usage, usage_err = agy_accounts._run_agy_usage(timeout=15)
            res = {
                "profile": (cur or {}).get("profile") or "unknown",
                "email": (cur or {}).get("email") or "unknown",
                "signed_in": bool((cur or {}).get("signed_in")),
                "active_bucket": bucket,
                "usage": usage or {},
                "error": usage_err or cur_err or "",
            }
            if include_all:
                profiles, perr = agy_accounts.list_profiles()
                others = []
                cur_prof = (res["profile"] or "").lower()
                for p in profiles:
                    pname = p.get("name") or ""
                    if not pname or pname.lower() == cur_prof or not p.get("has_credential"):
                        continue
                    q = agy_accounts.get_profile_quota(pname, force=False, timeout=8)
                    others.append({
                        "profile": pname,
                        "email": p.get("email") or "",
                        "gemini": q.get("gemini"),
                        "claude": q.get("claude"),
                        "error": q.get("error") or "",
                    })
                res["other_accounts"] = others
                if perr and not others:
                    res["other_accounts_error"] = perr
            return res

    # Standalone fallback: query `agy usage --json` directly
    agy_exe = detect_agy_exe(agy_dir)
    usage, usage_err = _run_agy_usage(agy_exe, agy_dir, timeout=15)
    return {
        "profile": "active",
        "email": "",
        "signed_in": usage is not None,
        "active_bucket": bucket,
        "usage": usage or {},
        "error": usage_err,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Check AGY remaining account quota, active model, and context size.")
    parser.add_argument("--conv", default="", help="Conversation ID (use your Conversation ID from user_information).")
    parser.add_argument("--agy-dir", default=os.environ.get("AGY_DIR", ""), help="Optional path to AGY-Portable directory.")
    parser.add_argument("--waha-dir", default=os.environ.get("WAHA_DIR", ""), help="Optional path to WAHA-AGY-Bridge directory (for agy_accounts.py).")
    parser.add_argument("--brain-dir", default=detect_brain_dir(), help="Path to AGY brain directory.")
    parser.add_argument("--limit", type=int, default=0, help="Override context window limit.")
    parser.add_argument("--all-accounts", action="store_true", help="Also inspect other saved accounts via read-only CloudCode API (requires agy_accounts.py).")
    parser.add_argument("--context-only", action="store_true", help="Skip live quota lookup and only inspect transcript.jsonl.")
    parser.add_argument("--json", action="store_true", help="Output JSON.")
    args = parser.parse_args()

    ctx = read_context_info(args.conv, args.brain_dir, args.limit)
    active_model = ctx.get("model") or ""
    acct = None if args.context_only else read_account_quota(args.agy_dir, active_model, args.all_accounts, args.waha_dir)

    if args.json:
        print(json.dumps({"account": acct, "context": ctx}, indent=2))
        return 0 if not ctx.get("error") else 1

    if acct:
        if acct.get("error") and not acct.get("usage"):
            print(f"Account quota error: {acct['error']}")
        else:
            acct_label = f"{acct['profile']} ({acct['email']})" if acct.get("email") else acct["profile"]
            print(f"Account: {acct_label}")
            print(f"Active bucket: {acct['active_bucket']}")
            usage = acct.get("usage") or {}
            for label, key in (("Gemini", "gemini"), ("Claude", "claude")):
                fam = usage.get(key) or {}
                if not fam:
                    continue
                marker = " [ACTIVE]" if key == acct["active_bucket"] else ""
                parts = []
                for w_label, w_key in (("5h", "5h"), ("Weekly", "weekly")):
                    b = fam.get(w_key)
                    if not b:
                        continue
                    rst = f" (resets {b['reset_in']})" if b.get("reset_in") else ""
                    parts.append(f"{w_label}: {b['pct']:.1f}% left{rst}")
                if parts:
                    print(f"  {label}{marker}: " + " | ".join(parts))
            if acct.get("other_accounts"):
                print("Other saved accounts (read-only API):")
                for oa in acct["other_accounts"]:
                    if oa.get("error"):
                        print(f"  - {oa['profile']} ({oa['email']}): {oa['error']}")
                    else:
                        g = (oa.get("gemini") or {}).get("pct")
                        c = (oa.get("claude") or {}).get("pct")
                        g_s = f"Gemini {g:.0f}%" if g is not None else "Gemini ?"
                        c_s = f"Claude {c:.0f}%" if c is not None else "Claude ?"
                        print(f"  - {oa['profile']} ({oa['email']}): {g_s} | {c_s}")
            print()

    if ctx.get("error"):
        print(ctx["error"], file=sys.stderr)
        return 1

    lim_label = f"{ctx['context_limit'] // 1000}K" if ctx["context_limit"] < 1_000_000 else f"{ctx['context_limit'] // 1_000_000}M"
    print(f"Conversation: {ctx['conversation_id'][:8]} ({ctx['source']})")
    print(f"Model: {ctx['model'] or 'unknown'}")
    if ctx.get("previous_model"):
        print(f"Previous model (recent): {ctx['previous_model']}")
    print(f"Context: {ctx['active_context_tokens']:,} / {ctx['context_limit']:,} ({ctx['pct_used']}% of {lim_label})")
    print(f"Cached: {ctx['cache_read_tokens']:,} | New input: {ctx['input_tokens']:,} | Last output: {ctx['output_tokens']:,}")
    print(f"Headroom: {ctx.get('remaining_tokens', ctx['context_limit']):,} | Steps: {ctx['total_steps']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
