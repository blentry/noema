"""Canonical run reports, concise Markdown and a derived recent-work index."""

from __future__ import annotations

from copy import deepcopy
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .model import ContractError, canonical, digest, pointer as select


def _atomic(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        name = Path(temporary.name)
        temporary.write(content)
    try:
        os.replace(name, path)
    finally:
        name.unlink(missing_ok=True)


def paths(request: str) -> dict:
    name = digest(request)[7:]
    return {"report": f".noema/reports/{name}.md", "record": f".noema/reports/{name}.json"}


def compact(result: dict) -> dict:
    """Project a committed result without changing its identity or stored bytes."""
    projected = {name: deepcopy(value) for name, value in result.items()
                 if name not in {"outputs", "judgments"}}
    projected["outputs"] = {}
    for name, value in result.get("outputs", {}).items():
        path = "/run/detail/outputs/" + name.replace("~", "~0").replace("/", "~1")
        item = {"pointer": path}
        if value is None or type(value) in (int, float, bool) or isinstance(value, str) and len(value) <= 240:
            item["value"] = deepcopy(value)
        projected["outputs"][name] = item
    projected["judgments"] = [{
        **{key: deepcopy(judgment[key]) for key in (
            "id", "component", "revision", "invocation", "relation", "scope", "proposition",
            "verdict", "expected", "required", "conditions", "limits", "conclusion") if key in judgment},
        "pointer": "/run/detail/judgments/" + str(index),
    } for index, judgment in enumerate(result.get("judgments", []))]
    return projected


def recent(project_root: Path | str, limit: int = 12) -> list[dict]:
    path = Path(project_root) / ".noema" / "recent.json"
    return json.loads(path.read_bytes())[:limit] if path.is_file() else []


def for_run(project_root: Path | str, run: str) -> dict | None:
    path = Path(project_root) / ".noema" / "report-index.json"
    return json.loads(path.read_bytes()).get(run) if path.is_file() else None


def _short(value, length=700):
    text = value if isinstance(value, str) else canonical(value).decode()
    return text if len(text) <= length else text[:length] + "..."


def _markdown(record: dict) -> bytes:
    summary = record["summary"]
    acceptance = summary.get("acceptance", {})
    lines = [f"# {summary['component']}", "", f"Run `{summary['run']}`",
             f"Request `{summary['request']}`", f"Status `{summary['status']}`",
             f"Acceptance `{acceptance.get('status', 'undetermined')}`",
             f"Recorded `{summary['recorded_at']}`", "",
             f"[Full record]({Path(summary['record']).name})", ""]
    if record["run"].get("simulation"):
        lines.extend(["Simulation", ""])
    for title, field in (("Results", "outputs"), ("New Work", "work"),
                         ("Reused Work", "reused"), ("Conditions", "conditions"),
                         ("Open Items", "pending"), ("Error", "error")):
        value = summary.get(field)
        if value:
            lines.extend([f"## {title}", "", "```json", _short(value), "```", ""])
    if summary.get("judgments"):
        lines.extend(["## Judgments", ""])
        for judgment in summary["judgments"]:
            lines.append(f"- `{judgment.get('id')}` `{judgment.get('verdict', 'unknown')}`")
        lines.append("")
    return "\n".join(lines).encode()


def write(ledger, result: dict) -> dict:
    """Publish a request's immutable report after its receipt has committed."""
    if not all(field in result for field in ("run", "request", "component", "recorded_at")):
        raise ContractError("A report requires a committed run result")
    root = ledger.root.parent
    references = paths(result["request"])
    path = root / references["record"]
    if path.is_file():
        record = json.loads(path.read_bytes())
        if canonical(record["summary"]) != canonical(result):
            raise ContractError("A report request is already bound to a different result")
    else:
        run = ledger.run(result["run"])
        record = {"format": "noema.report/1", "summary": deepcopy(result), "run": run,
                  "program": ledger.frames(result["run"]).get("$program"),
                  "events": ledger.events(result["run"]),
                  "questions": ledger.questions(result["run"], pending_only=False),
                  "judgments": ledger.findings(result["run"]),
                  "artifacts": [dict(item) for item in ledger.artifacts(result["run"])]}
        _atomic(path, canonical(record))
    markdown = root / references["report"]
    if not markdown.is_file():
        _atomic(markdown, _markdown(record))
    pending = result.get("questions", []) or ([result["pending"]] if result.get("pending") else [])
    card = {"run": result["run"], "request": result["request"], "component": result["component"],
            "revision": result["revision"], "status": result["status"],
            "recorded_at": result["recorded_at"], **references,
            "accepted": result.get("acceptance", {}).get("accepted"), "pending": pending,
            "conditions": result.get("conditions", []),
            "files": [item["ref"] for item in record["artifacts"]]}
    index_path = ledger.root / "report-index.json"
    index = json.loads(index_path.read_bytes()) if index_path.is_file() else {}
    previous = index.get(result["run"])
    def order(item):
        return item["recorded_at"], item["request"]
    if previous is None or order(previous) <= order(card):
        index[result["run"]] = card
        _atomic(index_path, canonical(index))
    latest = sorted(index.values(), key=order, reverse=True)[:12]
    _atomic(ledger.root / "recent.json", canonical(latest))
    return card


def page(value, *, pointer="", offset=0, limit=None) -> dict:
    selected = select(value, pointer)
    if limit is None:
        return {"pointer": pointer, "value": selected}
    if type(offset) is not int or offset < 0 or type(limit) is not int or limit <= 0:
        raise ContractError("Pagination requires a nonnegative offset and a positive limit")
    if isinstance(selected, list):
        items = selected[offset:offset + limit]
    elif isinstance(selected, dict):
        items = {key: selected[key] for key in sorted(selected)[offset:offset + limit]}
    else:
        raise ContractError("Pagination requires an array or object")
    end = min(offset + limit, len(selected))
    return {"pointer": pointer, "offset": offset, "total": len(selected), "items": items,
            "next_offset": end if end < len(selected) else None}
