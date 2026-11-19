"""Bounded, resumable use of existing native integer functions in a new study."""

from __future__ import annotations

import hashlib
import re
import time
from copy import deepcopy
from pathlib import Path

from . import native_math as math
from .methods import MethodCapability, MethodOutcome
from .mmt_worker import WorkerTransportError
from .semantic_session import SemanticSession, digest, merge_files
from .state import Ref, ResearchError


def _render(node):
    return node if isinstance(node, str) else "(" + " ".join(_render(x) for x in node) + ")"


def _sub(node, bindings):
    return bindings.get(node, node) if isinstance(node, str) else [_sub(x, bindings) for x in node]


def _node(translated, args):
    if len(translated["parameters"]) != len(args):
        raise ResearchError("contract parameter count mismatch")
    if any(p["sort"] != "Int" for p in translated["parameters"]):
        raise ResearchError("only integer function parameters are supported")
    return _sub(math.read_smt(translated["expression"]),
                {p["smt_name"]: a for p, a in zip(translated["parameters"], args)})


def _and(*nodes):
    values = [n for n in nodes if n != "true"]
    return "true" if not values else values[0] if len(values) == 1 else ["and", *values]


def _constants(node):
    if isinstance(node, str):
        return {str(int(node))} if re.fullmatch(r"-?[0-9]+", node) else set()
    if len(node) == 2 and node[0] == "-" and isinstance(node[1], str) and node[1].isdigit():
        return {str(-int(node[1]))}
    return set().union(*(_constants(x) for x in node[1:]))


def _check(session, record, role, node, names):
    translated = {"expression": _render(node), "parameters": [
        {"name": n, "smt_name": n, "sort": "Int"} for n in names]}
    outcome = math.check(translated, session.remaining())
    record.setdefault("method_results", []).append({"role": role, **outcome})
    return outcome["result"]


def _contract(session, query, candidate=None):
    theory = query["theory"]
    pre = session.translate(theory, ref=query["precondition_ref"])
    post = session.translate(theory, ref=query["postcondition_ref"])
    if pre["sort"] != "Bool" or post["sort"] != "Bool":
        raise ResearchError("pre/post must return Bool")
    if len(post["parameters"]) != len(pre["parameters"]) + 1:
        raise ResearchError("postcondition must append one result parameter")
    body = None
    if candidate:
        body = session.translate(theory, term=candidate["mmt_lambda"])
        roundtrip = math.source_to_mmt(candidate["source"], candidate["name"], candidate["parameters"])
        alpha = session.rpc("document.parse", {"theory": theory, "term": body["expanded_term"],
                                               "compare_term": roundtrip})
        if not alpha.get("alpha_equivalent"):
            raise ResearchError("recorded Python does not match its MMT function")
    elif query.get("function_ref"):
        body = session.translate(theory, ref=query["function_ref"])
    if body and (body["sort"] != "Int" or len(body["parameters"]) != len(pre["parameters"])):
        raise ResearchError("function signature differs from its contract")
    return pre, post, body


class AdoptionMethod:
    def describe(self):
        root = Path(__file__).parent
        paths = [root / p for p in ("adoption.py", "knowledge_query.py", "semantic_session.py", "native_math.py")]
        paths += sorted((root / "worker/src/main/scala").rglob("*.scala"))
        return MethodCapability("mmt-adoption", "1+" + hashlib.sha256(b"".join(p.read_bytes() for p in paths)).hexdigest(),
                                "mmt_research_v1")

    def ready(self, request):
        return request.family == "mmt_research_v1" and request.contents.get("spec", {}).get("query", {}).get("operation") == "adopt"

    def handle(self, request):
        data = request.contents["adoption"]
        spec = request.contents["spec"]
        previous = data.get("previous")
        progress = deepcopy(previous["progress"]) if previous else {
            "providers": [], "author_key": None, "entries": {}, "exhausted": False,
            "discovery_complete": True}
        record = {"role": "StudyRecord", "goal": spec["goal"], "problem_world": spec["problem_world"],
                  "input_refs": [r.json() for r in request.refs.values()], "worker": [], "method_results": [],
                  "diagnostics": deepcopy(data["diagnostics"]), "files": spec["files"],
                  "basis_type": "method_support", "adoption_progress": progress}
        if previous:
            record["previous_evidence_refs"] = [previous["record_ref"]]
        root = Path(__file__).parent
        record["implementation_sources"] = [{"path": str(p.relative_to(root)), "text": p.read_text(),
                "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
            for p in [root / n for n in ("adoption.py", "knowledge_query.py", "semantic_session.py", "native_math.py")]
            + sorted((root / "worker/src/main/scala").rglob("*.scala"))]
        deadline = time.monotonic() + request.timeout_ms / 1000
        results = []
        status, reason = "completed", "search_in_progress"
        checked = None
        provider = None
        discovery_failed = False
        try:
            # A discovery step freezes the actual author inputs and records real QMT responses.
            author = data.get("author")
            if author and (progress["author_key"] != author["identity"] or progress.get("author_pending") or
                           progress.get("discovery_retryable") and request.timeout_ms > progress.get("discovery_budget", 0)):
                discovery_failed = True
                if progress["author_key"] != author["identity"]:
                    progress["providers"] = [p for p in progress["providers"] if p["origin"] != "author"]
                    progress["author_offset"] = 0
                    progress["discovery_complete"] = True
                with SemanticSession(author["files"], deadline, record) as session:
                    discovered = session.rpc("contract.discover", {"archive_path": "archives/Noema/knowledge/",
                        "offset": progress.get("author_offset", 0), "limit": 32})
                for q in discovered["candidates"]:
                    paths = set(q.pop("source_paths"))
                    files = [f for f in author["files"] if f["path"] == "META-INF/MANIFEST.MF" or
                             "archives/" + f["archive"] + "/" + f["path"] in paths]
                    progress["providers"].append({"origin": "author", "query": q, "files": files,
                                                 "origin_path": author["origin_path"]})
                progress["author_key"] = author["identity"]
                record["files"] = author["files"]
                record["diagnostics"].extend(discovered["diagnostics"])
                progress["discovery_complete"] = progress["discovery_complete"] and not discovered["diagnostics"]
                progress["author_pending"] = not discovered["complete"]
                progress["author_offset"] = discovered["next_offset"]
                progress["discovery_retryable"] = False
                discovery_failed = False
                reason = "author_candidates_discovered"
            else:
                progress["providers"] = [p for p in progress["providers"] if p["origin"] == "author"] + data["providers"]
                if not author:
                    progress["providers"] = [p for p in progress["providers"] if p["origin"] != "author"]
                providers = sorted(progress["providers"], key=lambda p: (p["origin"], digest(p)))
                for p in providers:
                    key = digest(p)
                    entry = progress["entries"].setdefault(key, {"cursor": 0, "done": False, "retry": [], "budget": 0})
                    if entry["done"] and request.timeout_ms > entry["budget"] and entry.get("blocked"):
                        entry.update(done=False, blocked=False, retrying=False)
                    elif entry["done"] and request.timeout_ms > entry["budget"] and entry["retry"]:
                        entry.update(done=False, retrying=True, retry_queue=sorted(set(entry["retry"])), retry=[])
                    if not entry["done"]:
                        provider, checked = p, entry
                        break
                if provider:
                    files = merge_files(spec["files"], provider["files"])
                    record["files"] = files
                    record["provider"] = provider
                    record["inherited_conditions"] = deepcopy(provider.get("inherited_conditions", []))
                    with SemanticSession(files, deadline, record) as session:
                        results, reason = self._evaluate(session, request, provider, checked, record)
                    checked["budget"] = request.timeout_ms
                else:
                    reason = "search_exhausted"
        except (ResearchError, OSError, ValueError, RuntimeError, TimeoutError) as exc:
            results = record.pop("partial_results", [])
            transient = isinstance(exc, (OSError, TimeoutError, WorkerTransportError))
            status = "failed" if transient else "unsupported"
            reason = "execution_incomplete" if transient else "candidate_unavailable"
            record["diagnostics"].append({"category": "worker" if transient else "adoption", "message": str(exc)})
            if discovery_failed:
                progress["author_key"] = data["author"]["identity"]
                progress["discovery_complete"] = False
                progress["discovery_retryable"] = transient
                progress["discovery_budget"] = request.timeout_ms
                progress["author_pending"] = False
            if checked is not None:
                checked["done"] = True
                checked["budget"] = request.timeout_ms
                checked["cursor"] = checked.get("current", checked["cursor"])
                checked["blocked"] = transient
                checked["unavailable"] = not transient
        if record.get("diagnostics"):
            progress.setdefault("diagnostics", []).extend(deepcopy(record["diagnostics"]))
        record.pop("partial_results", None)
        complete = bool(results and any(r["answered"] for r in results))
        pending_conditions = progress.setdefault("candidate_conditions", {})
        for result in results:
            pending_conditions[result["candidate"]["adoption_key"]] = result["open_conditions"]
        # A completed target does not claim exhaustive discovery or a unique provider.
        progress["exhausted"] = (reason == "search_exhausted")
        progress["corpus_key"] = data["corpus_key"]
        record["search"] = {"exhausted": progress["exhausted"],
                            "complete": progress["exhausted"] and progress["discovery_complete"] and
                                not data["diagnostics"] and not any(x["retry"] or x.get("unavailable") or x.get("blocked") for x in progress["entries"].values()),
                            "scope": "current workspace and declared local author archive",
                            "unique": "not_claimed", "reason": reason}
        obligations = results[-1]["obligations"] if results else deepcopy(spec["obligations"])
        outcome = {"operation_status": status, "method_result": "supported" if complete else "incomplete",
                   "contribution": "answered" if complete else "conditional_result" if results else "inconclusive",
                   "reason": "target_supported_within_declared_encoding" if complete else reason,
                   "obligations": obligations,
                   "open_conditions": ([] if complete else list(dict.fromkeys(
                       condition for conditions in pending_conditions.values() for condition in conditions))),
                   "search": record["search"]}
        record["outcome"] = outcome
        return self._outcome(request, provider, results, record)

    def _evaluate(self, session, request, provider, entry, record):
        spec = request.contents["spec"]
        target = spec["query"]
        source = provider["query"]
        for theory in dict.fromkeys([target["theory"], source["theory"]]):
            session.rpc("document.check", {"document_uri": theory})
        tp, tq, _ = _contract(session, target)
        sp, sq, body = _contract(session, source, provider.get("candidate"))
        if body is None:
            raise ResearchError("provider has no function")
        count = len(tp["parameters"])
        names = ["x" + str(i) for i in range(count)]
        result_name = "answer"
        domain = _node(tp, names)
        need = _node(tq, [*names, result_name])
        source_names = ["s" + str(i) for i in range(len(sp["parameters"]))]
        source_pre = _node(sp, source_names)
        source_body = _node(body, source_names)
        source_post = _node(sq, [*source_names, source_body])
        source_conditions = []
        for uri in [*source.get("assumptions", []), *source.get("conditions", [])]:
            try:
                term = session.translate(source["theory"], ref=uri)
                if term["sort"] != "Bool":
                    raise ResearchError("condition must be Boolean")
                source_conditions.append((uri, term))
            except ResearchError:
                source_conditions.append((uri, None))
        for inherited in provider.get("inherited_conditions", []):
            try:
                term = session.translate(source["theory"], term=inherited["term"]) if inherited["term"] else None
            except ResearchError:
                term = None
            source_conditions.append((inherited["uri"], term))
        target_conditions = []
        for uri in [*target.get("assumptions", []), *target.get("conditions", [])]:
            try:
                term = session.translate(target["theory"], ref=uri)
                if term["sort"] != "Bool":
                    raise ResearchError("condition must be Boolean")
                target_conditions.append((uri, term))
            except ResearchError:
                target_conditions.append((uri, None))
        source_domain = _and(source_pre, *[_node(t, source_names) for _, t in source_conditions if t])
        target_domain_status = _check(session, record, "target_domain", domain, names)
        if target_domain_status != "sat":
            entry["done"] = True
            entry["blocked"] = target_domain_status == "unknown"
            return [], "target_domain_not_established"
        source_domain_status = _check(session, record, "source_domain", source_domain, source_names)
        if source_domain_status != "sat":
            entry["done"] = True
            entry["blocked"] = source_domain_status == "unknown"
            return [], "source_domain_not_established"
        valid = _check(session, record, "source_contract", _and(source_domain, ["not", source_post]), source_names)
        if valid != "unsat":
            entry["done"] = True
            if valid == "unknown":
                entry["blocked"] = True
            return [], "source_contract_" + valid
        constants = sorted(_constants(domain) | _constants(need), key=int)
        values = [*names, *constants]
        total = len(values) ** len(source_names)
        entry["total"] = total
        output = []
        record["partial_results"] = output
        indices = list(entry.get("retry_queue", [])) if entry.get("retrying") else range(entry["cursor"], total)
        for position, index in enumerate(indices):
            if position >= 64 or session.remaining() < 250:
                return output, "search_budget_yield"
            entry["cursor"] = index
            entry["current"] = index
            n = index
            args = [None] * len(source_names)
            for i in range(len(args) - 1, -1, -1):
                args[i] = values[n % len(values)]; n //= len(values)
            binding = dict(zip(source_names, args))
            bound_pre = _sub(source_pre, binding)
            conditions = []
            for uri, term in source_conditions:
                conditions.append((uri, _node(term, args) if term else None))
            for uri, term in target_conditions:
                conditions.append((uri, _node(term, names) if term else None))
            open_conditions = []
            for uri, condition in conditions:
                if condition is None or _check(session, record, "condition:" + uri,
                        _and(domain, ["not", condition]), names) != "unsat":
                    open_conditions.append(uri)
            applicable = _check(session, record, "source_applicability", _and(domain, ["not", bound_pre]), names)
            guaranteed = _node(sq, [*args, result_name])
            bridge = _check(session, record, "contract_bridge",
                            _and(domain, guaranteed, ["not", need]), [*names, result_name])
            entry["cursor"] = index + 1
            if entry.get("retrying") and index in entry["retry_queue"]:
                entry["retry_queue"].remove(index)
            if index in entry["retry"]:
                entry["retry"].remove(index)
            if "unknown" in (applicable, bridge):
                entry["retry"].append(index)
            if applicable != "unsat" or bridge != "unsat":
                continue
            instantiated = session.instantiate(source["theory"], body["expanded_term"], args, names)
            source_text = math.function_source(instantiated["expression"], instantiated["parameters"], target.get("name", "adopted"))
            candidate = {"role": "python_function", "name": target.get("name", "adopted"),
                "source": source_text, "mmt_lambda": instantiated["expanded_term"],
                "parameters": instantiated["parameters"], "source_identity": hashlib.sha256(source_text.encode()).hexdigest()}
            roundtrip = math.source_to_mmt(source_text, candidate["name"], candidate["parameters"])
            comparison = session.rpc("document.parse", {"theory": source["theory"], "term": candidate["mmt_lambda"], "compare_term": roundtrip})
            if not comparison.get("alpha_equivalent"):
                raise ResearchError("adopted Python/MMT roundtrip failed")
            reparsed = session.translate(source["theory"], term=roundtrip)
            final = _check(session, record, "final_source", _and(domain, ["not", _node(tq, [*names, _node(reparsed, names)])]), names)
            if final != "unsat":
                if final == "unknown": entry["retry"].append(index)
                continue
            obligations = {"consistency": "established", "coverage": "unknown", "non_augmentation": "unknown"}
            goal = spec["goal"]
            if (goal.get("formal_target") == target["postcondition_ref"] and
                goal.get("interpretation_basis") == "explicit_formal_target" and
                not any(goal.get(k) for k in ("constraints", "preferences", "restrictions"))):
                obligations["coverage"] = "established"
                if goal.get("formal_domain") == target["precondition_ref"]:
                    obligations["non_augmentation"] = "established" if not open_conditions else "conditional"
            answered = not open_conditions and all(v == "established" for v in obligations.values()) and "method_support" in goal.get("acceptable_evidence", ["method_support"])
            key = digest({"provider": provider, "bindings": args})
            candidate["adoption_key"] = key
            candidate["adoption_contract"] = {"query": deepcopy(target), "files": record["files"],
                "inherited_conditions": [{"uri": uri, "theory": source["theory"],
                    "term": session.instantiate(source["theory"], term["expanded_term"], args, names)["expanded_term"] if term else None}
                    for uri, term in source_conditions]}
            output.append({"candidate": candidate, "bindings": args, "answered": answered,
                           "obligations": obligations, "open_conditions": open_conditions})
            if answered:
                return output, "verified_witness"
            if open_conditions:
                entry["retry"].append(index)
        entry.update(done=True, retrying=False)
        return output, "provider_evaluated"

    def _outcome(self, request, provider, results, record):
        outcome = record["outcome"]
        declarations = [{"local_id": "adoption_record", "kind": "evidence", "content": record}]
        names, judgments, existing, imports = [], [], [], []
        if provider and provider.get("source_ref"):
            imports.append(Ref(**provider["source_ref"]))
            imports.extend(Ref(**r) for r in provider.get("judgment_refs", []) + provider.get("evidence_refs", []))
        if results and provider and not provider.get("source_ref"):
            declarations.append({"local_id": "source_fragment", "kind": "knowledge", "content": {
                "role": "KnowledgeFragment", "query": provider["query"], "files": provider["files"]}})
        for i, item in enumerate(results):
            candidate = item["candidate"]
            prior = request.contents["adoption"].get("existing_candidates", {}).get(candidate["adoption_key"])
            identity = (provider.get("candidate") and item["bindings"] == ["x" + str(k) for k in range(len(candidate["parameters"]))]
                        and len(provider["candidate"]["parameters"]) == len(candidate["parameters"]))
            result_ref = prior or (provider.get("source_ref") if identity else None)
            if result_ref:
                ref = Ref(**result_ref); existing.append(ref); imports.append(ref)
                target = result_ref
            else:
                name = "adopted_" + str(i)
                declarations.append({"local_id": name, "kind": "knowledge", "content": candidate})
                names.append(name); target = {"local_id": name}
            judgment = "adoption_judgment_" + str(i)
            declarations.append({"local_id": judgment, "kind": "judgment", "target_ref": target,
                "assessment": "supports_within_formal_encoding", "claim": "Checked use in this exact target contract and domain.",
                "basis_refs": [{"local_id": "adoption_record"}], "content": {"basis_type": "method_support",
                    "spec_ref": request.refs["spec"].json(), "obligations": item["obligations"], "open_conditions": item["open_conditions"]}})
            judgments.append(judgment)
            declarations.append({"local_id": "adoption_relation_" + str(i), "kind": "semantic_relation",
                "relation_type": "checked_function_adoption", "explanation": "Explicit parameter binding and independent target evaluation.",
                "participants": [{"role": "source", "ref": provider.get("source_ref") or {"local_id": "source_fragment"}},
                    {"role": "result", "ref": target}, {"role": "problem", "ref": request.problem_ref.json()}],
                "basis_refs": [{"local_id": "adoption_record"}, {"local_id": judgment}],
                "content": {"bindings": item["bindings"], "open_conditions": item["open_conditions"], "adoption_key": candidate["adoption_key"]}})
        return MethodOutcome(outcome["operation_status"], outcome["contribution"], outcome["reason"], tuple(declarations),
            tuple(names), ("adoption_record",), tuple(judgments), outcome["reason"],
            existing_result_refs=tuple(dict.fromkeys(existing)), imported_refs=tuple(dict.fromkeys(imports)))
