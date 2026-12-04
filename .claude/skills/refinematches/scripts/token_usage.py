#!/usr/bin/env python3
"""A refinematches agent's token use and API-price estimate, from its transcript (a subagent .jsonl under
~/.claude/projects/<project>/<session>/subagents/, or a headless `claude -p --output-format stream-json` log), with the
tool output it read broken down by source.

Usage: token_usage.py <agent transcript.jsonl> [--checkout <module checkout path>]...
Prices: Claude Opus 5.5 API list prices ($4/M input, $20/M output, $0.20/M cache reads; cache writes at 1.25x input
for the 5-minute cache, 2x for the 1-hour one, by each request's cache_creation breakdown: subagents use the first,
headless runs the second). Each API request's usage is counted once (a request's content blocks repeat it). A
stream-json log's final "result" event has the run's own totals and cost: those are used instead when present (the
log's per-message usage is a streaming snapshot). Tool output is measured in
characters / 4 (approximate tokens). Module code = Read of a file under a --checkout (default: the Prometheus checkout, plus the Go module cache, where the
module's dependencies are), or a Bash/Grep search naming one."""
import argparse, collections, json, re

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("transcript")
ap.add_argument("--checkout", action="append")
a = ap.parse_args()
checkouts = [c.rstrip("/") for c in a.checkout or ["/home/emily/projects/config_tracing/prometheus"]] + \
    ["/home/emily/go/pkg/mod"]
usage, cat_of, out, calls = {}, {}, collections.Counter(), collections.Counter()
result = None
for line in open(a.transcript):
    try:
        d = json.loads(line)
    except ValueError:
        continue
    m = d.get("message") or {}
    if d.get("type") == "result":
        result = d
    if d.get("type") == "assistant":
        if m.get("id") and m.get("usage"):
            usage[m["id"]] = m["usage"]
        for b in m.get("content") or []:
            if b.get("type") != "tool_use":
                continue
            i, name = b.get("input", {}), b["name"]
            s = " ".join(str(v) for v in i.values())
            if any(c + "/" in s or s.rstrip("/").endswith(c) for c in checkouts):
                cat = "module code: Read" if name == "Read" else "module code: search"
            elif "query_evidence" in s:
                cat = "query_evidence.py"
            elif "query_key" in s:
                cat = "query_key.py"
            elif name == "Read":
                cat = "Read: other files (brief, docs, own files)"
            elif name in ("Write", "Edit"):
                cat = "Write/Edit"
            else:
                cat = f"{name}: other (own scripts, parsing)"
            cat_of[b["id"]] = cat
            calls[cat] += 1
    elif d.get("type") == "user" and isinstance(m.get("content"), list):
        for b in m["content"]:
            if b.get("type") == "tool_result":
                c = b.get("content")
                out[cat_of.get(b.get("tool_use_id"), "?")] += len(c if isinstance(c, str) else json.dumps(c))
tot = collections.Counter()
for u in ([result["usage"]] if result and result.get("usage") else usage.values()):
    for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens"):
        tot[k] += u.get(k) or 0
    cc = u.get("cache_creation") or {}
    tot["write_1h"] += cc.get("ephemeral_1h_input_tokens") or 0
tot["write_5m"] = tot["cache_creation_input_tokens"] - tot["write_1h"]
cost = (tot["input_tokens"] * 4 + tot["cache_read_input_tokens"] * 0.2 + tot["write_5m"] * 5 + tot["write_1h"] * 8
        + tot["output_tokens"] * 20) / 1e6
if result and result.get("total_cost_usd") is not None:
    cost = result["total_cost_usd"]
if result:
    usage = range(result.get("num_turns") or 0)  # (requests: the run's turns)
print(f"requests {len(usage)}; input {tot['input_tokens']:,}; cache reads {tot['cache_read_input_tokens']:,}; "
      f"cache writes {tot['cache_creation_input_tokens']:,}; output {tot['output_tokens']:,}; ~${cost:.2f}")
T = sum(out.values()) or 1
print(f"tool calls {sum(calls.values())}; tool output {sum(out.values()):,} characters (a baseline budget's two numbers)")
for k, v in out.most_common():
    print(f"  {k:45s} {calls[k]:4d} calls  ~{v / 4000:6.1f}k tokens ({100 * v / T:4.1f}%)")
