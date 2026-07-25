from fastapi import FastAPI
from pydantic import BaseModel
from typing import Any, Dict, List
import json
import re

app = FastAPI(title="Run Budget & Loop Guard")


class Step(BaseModel):
    step_number: int
    tool: str
    args: Dict[str, Any]
    tokens_used: int


class Request(BaseModel):
    budget_tokens: int
    steps: List[Step]


def normalize_string(value: str) -> str:
    # Collapse all whitespace runs to a single space.
    return re.sub(r"\s+", " ", value).strip()


def canonicalize(obj):
    """
    Remove request_id recursively.
    Normalize whitespace in strings.
    Sort dictionary keys.
    """
    if isinstance(obj, dict):
        result = {}
        for k in sorted(obj.keys()):
            if k == "request_id":
                continue
            result[k] = canonicalize(obj[k])
        return result

    if isinstance(obj, list):
        return [canonicalize(x) for x in obj]

    if isinstance(obj, str):
        return normalize_string(obj)

    return obj


def signature(step: Step):
    return (
        step.tool,
        json.dumps(canonicalize(step.args), sort_keys=True, separators=(",", ":")),
    )


@app.get("/")
def root():
    return {"status": "ok"}


@app.post("/run-guard")
def run_guard(req: Request):

    total = sum(step.tokens_used for step in req.steps)

    if total >= req.budget_tokens:
        return {
            "decision": "halt",
            "reason": f"Cumulative tokens_used ({total}) has reached the budget ({req.budget_tokens}).",
        }

    sigs = [signature(s) for s in req.steps]

    #
    # Rule 1:
    # Same tool + identical args 3+ consecutive times
    #
    streak = 1
    for i in range(1, len(sigs)):
        if sigs[i] == sigs[i - 1]:
            streak += 1
            if streak >= 3:
                return {
                    "decision": "halt",
                    "reason": "Repeated identical tool call detected.",
                }
        else:
            streak = 1

    #
    # Rule 2:
    # Alternating A,B,A,B,A,B...
    # Need at least 6 trailing steps.
    #
    if len(sigs) >= 6:
        tail = sigs[-6:]

        a = tail[0]
        b = tail[1]

        if a != b and tail[0] == tail[2] == tail[4] and tail[1] == tail[3] == tail[5]:
            return {
                "decision": "halt",
                "reason": "Alternating two-step cycle detected.",
            }

        #
        # Support longer alternating tails (8,10,...)
        #
        n = len(sigs)
        if n >= 8:
            for length in range(8, n + 1, 2):
                tail = sigs[-length:]
                a = tail[0]
                b = tail[1]

                if a == b:
                    continue

                ok = True
                for i in range(length):
                    if tail[i] != (a if i % 2 == 0 else b):
                        ok = False
                        break

                if ok:
                    return {
                        "decision": "halt",
                        "reason": "Alternating two-step cycle detected.",
                    }

    return {"decision": "continue", "reason": "Budget available and no loop detected."}
