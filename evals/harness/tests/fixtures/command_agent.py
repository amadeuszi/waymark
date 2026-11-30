"""A tiny `command` system for the tests. Its first argument picks how it behaves."""

import json
import sys
import time

request = json.load(sys.stdin)
item, run = request["item"], request["run"]
mode = sys.argv[1] if len(sys.argv) > 1 else "good"
if mode == "crash":
    print("Traceback: something broke", file=sys.stderr)
    sys.exit(3)
if mode == "sleep":
    time.sleep(30)
if mode == "bad-json":
    print("{not json")
    sys.exit(0)
if mode == "not-an-answer":
    print(json.dumps({"item_id": item["id"], "repeat": run["repeat"], "towns": "Wieliczka"}))
    sys.exit(0)
print("thinking about", item["id"])  # logging before the answer is allowed
print(json.dumps({"item_id": item["id"], "system": "tiny", "repeat": run["repeat"], "status": "ok",
                  "nothing_fits": False, "towns": [{"name": "Wieliczka", "claims": []}],
                  "text": f"{item['question']} | {run['date']}", "usage": {"calls": [], "tool_calls": {}},
                  "seconds": None, "cost_usd": 0.0, "rounds": 1, "trace_id": None, "error": None}))
