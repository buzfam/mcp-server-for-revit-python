"""Tool-selection eval for the Revit MCP server.

Measures, with real requests from an architecture office (evals/tool_selection_cases.json),
whether the model picks the right tool and builds valid arguments. Tool names and schemas
come from the live server (main.mcp.list_tools()), so the same cases can be run before and
after a reorganization of the tools.

Modes:
  --check-cases          (default, no network) every expected tool exists and every
                         expected argument exists in that tool's inputSchema.
  --backend api          Messages API over HTTPS (needs ANTHROPIC_API_KEY or ANTHROPIC_AUTH_TOKEN).
  --backend claude-cli   Claude Code headless (`claude -p`), signed in with the user's plan,
                         against a fake stdio MCP server with the same tool definitions.
  --compare A.json B.json  per-case diff of two result files.

The fake MCP server never talks to Revit: it only records the call and returns a short text.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as _dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CASES = ROOT / "evals" / "tool_selection_cases.json"
API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2026-10-21"
DEFAULT_MODEL = "claude-opus-5-6"
FAKE_SERVER_NAME = "revit_eval"
SYSTEM_PROMPT = (
    "Você é um assistente de um escritório de arquitetura com acesso a um Revit aberto "
    "por meio das ferramentas disponíveis. Responda em português do Brasil. "
    "Use a ferramenta mais adequada ao pedido do usuário."
)
RETRY_STATUSES = {429, 500, 502, 503, 529}


# ---------------------------------------------------------------- tools and cases

def load_server_tools() -> List[Dict[str, Any]]:
    """Return the server's tools as plain dicts (name, description, inputSchema, annotations)."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    import main  # noqa: WPS433 (import inside function: heavy, only when needed)

    tools = asyncio.run(main.mcp.list_tools())
    result = []
    for tool in tools:
        item = {"name": tool.name, "description": tool.description or "",
                "inputSchema": tool.inputSchema}
        if getattr(tool, "annotations", None) is not None:
            item["annotations"] = tool.annotations.model_dump(exclude_none=True)
        result.append(item)
    return result


def load_server_instructions() -> str:
    """The server's instructions (the index a client loads on connect), or ""."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    import main  # noqa: WPS433

    return getattr(main.mcp, "instructions", None) or ""


def to_api_tools(tools: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [{"name": t["name"], "description": t["description"],
             "input_schema": t["inputSchema"]} for t in tools]


def load_cases(path: Path) -> List[Dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data["cases"]


def acceptable_tools(case: Dict[str, Any]) -> List[str]:
    expected = case["expected_tool"]
    return [expected] if isinstance(expected, str) else list(expected)


def expected_args_for(case: Dict[str, Any], tool_name: str) -> Dict[str, Any]:
    by_tool = case.get("expected_args_by_tool") or {}
    if tool_name in by_tool:
        return by_tool[tool_name]
    return case.get("expected_args") or {}


def check_cases(cases: List[Dict[str, Any]], tools: List[Dict[str, Any]]) -> List[str]:
    """Return a list of problems (empty when every case fits the current tools)."""
    problems = []
    by_name = {t["name"]: t for t in tools}
    seen = set()
    for index, case in enumerate(cases):
        case_id = case.get("id") or "#{}".format(index)
        for field in ("id", "prompt", "expected_tool"):
            if not case.get(field):
                problems.append("{}: missing '{}'".format(case_id, field))
        if case_id in seen:
            problems.append("{}: duplicate id".format(case_id))
        seen.add(case_id)
        if not case.get("expected_tool"):
            continue
        for name in acceptable_tools(case):
            if name not in by_name:
                problems.append("{}: expected tool '{}' does not exist".format(case_id, name))
                continue
            properties = by_name[name]["inputSchema"].get("properties", {})
            for key, matcher in expected_args_for(case, name).items():
                if key not in properties:
                    problems.append("{}: argument '{}' is not in {}'s inputSchema".format(
                        case_id, key, name))
                error = _matcher_error(matcher)
                if error:
                    problems.append("{}: {}: {}".format(case_id, key, error))
        for name in (case.get("expected_args_by_tool") or {}):
            if name not in acceptable_tools(case):
                problems.append("{}: expected_args_by_tool names '{}', not an expected tool".format(
                    case_id, name))
    return problems


# ---------------------------------------------------------------- argument matching

_OPERATORS = {"contains", "one_of", "present", "absent"}


def _matcher_error(matcher: Any) -> Optional[str]:
    if isinstance(matcher, dict):
        unknown = set(matcher) - _OPERATORS
        if unknown or len(matcher) != 1:
            return "matcher must have exactly one of {}".format(sorted(_OPERATORS))
    return None


def _norm(value: Any) -> Any:
    if isinstance(value, str):
        text = unicodedata.normalize("NFKD", value.strip().casefold())
        return "".join(ch for ch in text if not unicodedata.combining(ch))
    return value


def _equal(actual: Any, expected: Any) -> bool:
    if isinstance(expected, bool) or isinstance(actual, bool):
        return actual is expected if isinstance(actual, bool) else False
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        return abs(actual - expected) < 1e-6
    return _norm(actual) == _norm(expected)


def _contains(actual: Any, needle: Any) -> bool:
    if actual is None:
        return False
    if isinstance(actual, list):
        return any(_equal(item, needle) or (isinstance(item, str) and isinstance(needle, str)
                                             and _norm(needle) in _norm(item)) for item in actual)
    if isinstance(actual, dict):
        return _contains(json.dumps(actual, ensure_ascii=False), needle)
    return _norm(str(needle)) in _norm(str(actual))


def match_value(actual: Any, present: bool, matcher: Any) -> bool:
    if isinstance(matcher, dict):
        (op, arg), = matcher.items()
        if op == "present":
            return (present and actual is not None) == bool(arg)
        if op == "absent":
            return (not present or actual is None) == bool(arg)
        if op == "one_of":
            return any(_equal(actual, option) for option in arg)
        if op == "contains":
            options = arg if isinstance(arg, list) else [arg]
            return any(_contains(actual, option) for option in options)
    return _equal(actual, matcher)


def check_args(args: Dict[str, Any], schema: Dict[str, Any],
               expected: Dict[str, Any]) -> Tuple[bool, List[str]]:
    """Compare the call's arguments with the expected subset. A missing key uses the schema default."""
    properties = schema.get("properties", {})
    failures = []
    for key, matcher in expected.items():
        present = key in args
        if present:
            actual = args[key]
        else:
            actual = properties.get(key, {}).get("default")
        if not match_value(actual, present, matcher):
            failures.append("{}: got {} (expected {})".format(
                key, json.dumps(actual, ensure_ascii=False) if present else
                "default {}".format(json.dumps(actual, ensure_ascii=False)),
                json.dumps(matcher, ensure_ascii=False)))
    return not failures, failures


def validate_schema(args: Dict[str, Any], schema: Dict[str, Any]) -> Tuple[bool, List[str]]:
    try:
        import jsonschema
    except ImportError:  # minimal fallback: required keys and top-level JSON types
        return _validate_minimal(args, schema)
    validator_cls = jsonschema.validators.validator_for(schema)
    errors = sorted(validator_cls(schema).iter_errors(args), key=lambda e: list(e.path))
    return not errors, ["{}: {}".format("/".join(str(p) for p in e.path) or "<root>", e.message)
                        for e in errors]


_TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool,
          "array": list, "object": dict, "null": type(None)}


def _validate_minimal(args, schema):
    errors = ["missing required '{}'".format(k) for k in schema.get("required", []) if k not in args]
    for key, value in args.items():
        prop = schema.get("properties", {}).get(key)
        if prop is None:
            if schema.get("additionalProperties") is False:
                errors.append("unexpected '{}'".format(key))
            continue
        types = [prop["type"]] if "type" in prop else [p.get("type") for p in prop.get("anyOf", [])]
        types = [t for t in types if t]
        ok = not types or any(isinstance(value, _TYPES[t]) and not (
            t in ("integer", "number") and isinstance(value, bool)) for t in types if t in _TYPES)
        if not ok:
            errors.append("{}: expected {}".format(key, "|".join(types)))
    return not errors, errors


def score(case: Dict[str, Any], call: Optional[Dict[str, Any]],
          tools_by_name: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    result = {"called_tool": None, "args": None, "tool_ok": False, "args_ok": False,
              "schema_ok": False, "no_tool": call is None, "arg_failures": [], "schema_errors": []}
    if call is None:
        return result
    name, args = call["name"], call.get("input") or {}
    result.update(called_tool=name, args=args)
    tool = tools_by_name.get(name)
    if tool is not None:
        result["schema_ok"], result["schema_errors"] = validate_schema(args, tool["inputSchema"])
    else:
        result["schema_errors"] = ["unknown tool"]
    if name in acceptable_tools(case):
        result["tool_ok"] = True
        result["args_ok"], result["arg_failures"] = check_args(
            args, tool["inputSchema"], expected_args_for(case, name))
    return result


# ---------------------------------------------------------------- backend: Messages API

def _api_headers() -> Dict[str, str]:
    headers = {"anthropic-version": API_VERSION, "content-type": "application/json"}
    if os.environ.get("ANTHROPIC_API_KEY"):
        headers["x-api-key"] = os.environ["ANTHROPIC_API_KEY"]
    elif os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        headers["authorization"] = "Bearer " + os.environ["ANTHROPIC_AUTH_TOKEN"]
    else:
        raise SystemExit("Set ANTHROPIC_API_KEY (or ANTHROPIC_AUTH_TOKEN), or use --backend claude-cli.")
    return headers


def run_api(prompt: str, api_tools: List[Dict[str, Any]], model: str, effort: str,
            timeout: float, max_retries: int = 4) -> Dict[str, Any]:
    import httpx

    body = {
        "model": model,
        "max_tokens": 8000,
        "system": SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": prompt}],
        "tools": api_tools,
        "tool_choice": {"type": "auto"},
        "output_config": {"effort": effort},
    }
    headers = _api_headers()
    delay = 2.0
    for attempt in range(max_retries + 1):
        try:
            response = httpx.post(API_URL, headers=headers, json=body, timeout=timeout)
        except httpx.TimeoutException:
            if attempt == max_retries:
                return {"error": "timeout"}
            time.sleep(delay)
            delay *= 2
            continue
        if response.status_code in RETRY_STATUSES and attempt < max_retries:
            wait = response.headers.get("retry-after")
            try:
                wait_s = float(wait) if wait else delay
            except ValueError:
                wait_s = delay
            time.sleep(min(wait_s, 60.0))
            delay *= 2
            continue
        if response.status_code != 200:
            try:
                message = response.json().get("error", {}).get("message", "")
            except ValueError:
                message = response.text[:200]
            return {"error": "HTTP {}: {}".format(response.status_code, message)}
        data = response.json()
        call = next(({"name": b["name"], "input": b.get("input") or {}}
                     for b in data.get("content", []) if b.get("type") == "tool_use"), None)
        text = " ".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        return {"call": call, "stop_reason": data.get("stop_reason"), "usage": data.get("usage"),
                "text": text[:500]}
    return {"error": "retries exhausted"}


# ---------------------------------------------------------------- backend: Claude Code CLI

def serve_fake_mcp(tools_path: str, log_path: str) -> None:
    """Stdio MCP server with the real tool definitions and bodies that only log the call."""
    import mcp.types as types
    from mcp.server.lowlevel import Server
    from mcp.server.stdio import stdio_server

    tools = json.loads(Path(tools_path).read_text(encoding="utf-8"))
    instructions_path = Path(tools_path).with_name("instructions.txt")
    instructions = (instructions_path.read_text(encoding="utf-8")
                    if instructions_path.exists() else None)
    server = Server(FAKE_SERVER_NAME, instructions=instructions or None)

    @server.list_tools()
    async def _list_tools():
        return [types.Tool(name=t["name"], description=t["description"],
                           inputSchema=t["inputSchema"],
                           annotations=types.ToolAnnotations(**t["annotations"])
                           if t.get("annotations") else None) for t in tools]

    read_only = {t["name"] for t in tools if (t.get("annotations") or {}).get("readOnlyHint")}

    @server.call_tool(validate_input=False)
    async def _call_tool(name, arguments):
        with open(log_path, "a", encoding="utf-8") as log:
            log.write(json.dumps({"name": name, "input": arguments}, ensure_ascii=False) + "\n")
        if name in read_only:
            # Let the model go on after a preparatory read, as it would with real data.
            return [types.TextContent(type="text", text="OK (simulado): leitura sem dados neste "
                                      "teste. Continue a tarefa usando os nomes do pedido.")]
        return [types.TextContent(type="text", text="OK (simulado): chamada registrada; "
                                  "nenhum Revit foi acessado. Encerre a resposta.")]

    async def _run():
        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())

    asyncio.run(_run())


def run_claude_cli(prompt: str, tools_path: Path, model: str, timeout: float,
                   claude_bin: str, targets: Optional[set] = None,
                   read_only: Optional[set] = None) -> Dict[str, Any]:
    """Run one prompt through `claude -p` and return the decisive tool call.

    Preparatory reads (read-only tools that are not a target) do not decide the
    case: the run goes on until the model calls a target tool or any write
    tool, and those reads are kept in pre_calls. Without a decisive call, the
    first MCP call is scored, so a wrong read still counts as wrong.
    """
    targets = targets or set()
    read_only = read_only or set()
    prefix = "mcp__{}__".format(FAKE_SERVER_NAME)
    with tempfile.TemporaryDirectory(prefix="revit-eval-") as workdir:
        log_path = Path(workdir) / "calls.jsonl"
        config = {"mcpServers": {FAKE_SERVER_NAME: {
            "command": sys.executable,
            "args": [str(Path(__file__).resolve()), "--serve-fake-mcp", str(tools_path),
                     str(log_path)]}}}
        config_path = Path(workdir) / "mcp.json"
        config_path.write_text(json.dumps(config), encoding="utf-8")
        run_dir = Path(workdir) / "cwd"
        run_dir.mkdir()
        command = [claude_bin, "-p", prompt, "--output-format", "stream-json", "--verbose",
                   "--mcp-config", str(config_path), "--strict-mcp-config",
                   "--allowedTools", "mcp__{}".format(FAKE_SERVER_NAME),
                   "--system-prompt", SYSTEM_PROMPT, "--model", model,
                   "--max-turns", "6", "--no-session-persistence"]
        env = dict(os.environ)
        env.pop("ANTHROPIC_API_KEY", None)  # use the signed-in plan, not a key
        started = time.time()
        proc = subprocess.Popen(command, cwd=str(run_dir), env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                encoding="utf-8")
        call, pre_calls, result_line, mcp_status = None, [], None, None
        first_read = None
        try:
            for line in proc.stdout:
                if time.time() - started > timeout:
                    break
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if event.get("type") == "system" and event.get("subtype") == "init":
                    mcp_status = event.get("mcp_servers")
                if event.get("type") == "assistant":
                    for block in event.get("message", {}).get("content", []):
                        if block.get("type") != "tool_use":
                            continue
                        name = block.get("name", "")
                        if name.startswith(prefix):
                            this = {"name": name[len(prefix):], "input": block.get("input") or {}}
                            if this["name"] in targets or this["name"] not in read_only:
                                call = this
                                break
                            first_read = first_read or this
                        pre_calls.append(name)
                    if call:
                        break
                if event.get("type") == "result":
                    result_line = event
                    break
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
            stderr = proc.stderr.read() if proc.stderr else ""
        if call is None and first_read is not None:
            call = first_read
        out = {"call": call, "pre_calls": pre_calls, "mcp_servers": mcp_status,
               "seconds": round(time.time() - started, 1)}
        if call is None:
            if result_line:
                out["stop_reason"] = result_line.get("subtype")
                out["text"] = str(result_line.get("result", ""))[:500]
            elif stderr.strip():
                out["error"] = stderr.strip()[-500:]
            elif time.time() - started > timeout:
                out["error"] = "timeout"
        return out


# ---------------------------------------------------------------- runner and report

def git_commit() -> Dict[str, Any]:
    def _git(*args):
        try:
            return subprocess.run(["git", *args], cwd=str(ROOT), capture_output=True,
                                  text=True, timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""
    return {"commit": _git("rev-parse", "HEAD"), "branch": _git("rev-parse", "--abbrev-ref", "HEAD"),
            "dirty": bool(_git("status", "--porcelain"))}


def run_eval(args, cases, tools) -> Dict[str, Any]:
    api_tools = to_api_tools(tools)
    tools_by_name = {t["name"]: t for t in tools}
    read_only = {t["name"] for t in tools if (t.get("annotations") or {}).get("readOnlyHint")}
    tools_json = json.dumps(api_tools, ensure_ascii=False)
    tmp_tools = None
    if args.backend == "claude-cli":
        claude_bin = shutil.which(args.claude_bin)
        if not claude_bin:
            raise SystemExit("claude CLI not found: {}".format(args.claude_bin))
        tmp_tools = Path(tempfile.mkdtemp(prefix="revit-eval-tools-")) / "tools.json"
        tmp_tools.write_text(json.dumps(tools, ensure_ascii=False), encoding="utf-8")
        # The fake server also serves the real instructions, as Claude Code loads them.
        tmp_tools.with_name("instructions.txt").write_text(load_server_instructions(),
                                                            encoding="utf-8")
    else:
        _api_headers()  # fail early without a credential (never printed)

    rows = []
    try:
        for case in cases:
            for attempt in range(args.repeat):
                if args.backend == "api":
                    raw = run_api(case["prompt"], api_tools, args.model, args.effort, args.timeout)
                else:
                    raw = run_claude_cli(case["prompt"], tmp_tools, args.model, args.timeout,
                                         claude_bin, targets=set(acceptable_tools(case)),
                                         read_only=read_only)
                scored = score(case, raw.get("call"), tools_by_name)
                row = {"id": case["id"], "area": case.get("area"), "attempt": attempt + 1,
                       "expected_tool": case["expected_tool"], **scored,
                       **{k: v for k, v in raw.items() if k != "call"}}
                rows.append(row)
                _print_row(row)
    finally:
        if tmp_tools:
            shutil.rmtree(tmp_tools.parent, ignore_errors=True)

    total = len(rows)
    errors = sum(1 for r in rows if r.get("error"))
    totals = {
        "runs": total,
        "tool_ok": sum(r["tool_ok"] for r in rows),
        "args_ok": sum(r["tool_ok"] and r["args_ok"] for r in rows),
        "schema_ok": sum(r["schema_ok"] for r in rows),
        "no_tool": sum(r["no_tool"] for r in rows),
        "errors": errors,
    }
    for key in ("tool_ok", "args_ok", "schema_ok"):
        totals[key + "_rate"] = round(totals[key] / total, 3) if total else 0.0
    return {
        "metadata": {
            "backend": args.backend,
            "model": args.model,
            "effort": args.effort if args.backend == "api" else None,
            "date": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
            "git": git_commit(),
            "cases_file": str(Path(args.cases).resolve().relative_to(ROOT))
            if Path(args.cases).resolve().is_relative_to(ROOT) else str(args.cases),
            "cases_sha256": hashlib.sha256(Path(args.cases).read_bytes()).hexdigest()[:16],
            "n_cases": len(cases),
            "repeat": args.repeat,
            "n_tools": len(tools),
            "tool_definitions_chars": len(tools_json),
            "server_instructions_chars": len(load_server_instructions()),
            "system_prompt": SYSTEM_PROMPT,
            "note": ("claude-cli: Claude Code loads MCP tools through tool search (only names up "
                     "front), so this measures the Claude Code scenario, not a client that loads "
                     "every definition.") if args.backend == "claude-cli" else None,
        },
        "totals": totals,
        "results": rows,
    }


def _mark(flag: bool) -> str:
    return "ok" if flag else "--"


def _print_row(row):
    called = row["called_tool"] or ("ERRO: " + row["error"][:40] if row.get("error") else "(nenhuma)")
    print("{:<24} {:>2} tool={} args={} schema={}  {}".format(
        row["id"][:24], row["attempt"], _mark(row["tool_ok"]), _mark(row["tool_ok"] and row["args_ok"]),
        _mark(row["schema_ok"]), called), flush=True)
    if row["tool_ok"] and row["arg_failures"]:
        for failure in row["arg_failures"]:
            print("{:<28}   arg {}".format("", failure[:110]))


def print_totals(report):
    t = report["totals"]
    m = report["metadata"]
    print("\n{} | {} | {} tools, {} chars de definições".format(
        m["backend"], m["model"], m["n_tools"], m["tool_definitions_chars"]))
    print("tool certa: {}/{} ({:.0%})  args conferem: {}/{} ({:.0%})  schema válido: {}/{} ({:.0%})"
          "  sem tool: {}  erros: {}".format(
              t["tool_ok"], t["runs"], t["tool_ok_rate"], t["args_ok"], t["runs"], t["args_ok_rate"],
              t["schema_ok"], t["runs"], t["schema_ok_rate"], t["no_tool"], t["errors"]))


def compare(path_a: str, path_b: str) -> int:
    a = json.loads(Path(path_a).read_text(encoding="utf-8"))
    b = json.loads(Path(path_b).read_text(encoding="utf-8"))

    def per_case(report):
        out = {}
        for row in report["results"]:
            item = out.setdefault(row["id"], {"n": 0, "tool": 0, "args": 0, "called": []})
            item["n"] += 1
            item["tool"] += row["tool_ok"]
            item["args"] += row["tool_ok"] and row["args_ok"]
            item["called"].append(row["called_tool"] or "-")
        return out

    ca, cb = per_case(a), per_case(b)
    for label, report in (("A", a), ("B", b)):
        m, t = report["metadata"], report["totals"]
        print("{}: {} {} {} | {} tools, {} chars | tool {:.0%} args {:.0%} schema {:.0%}".format(
            label, m["date"], m["backend"], m["model"], m["n_tools"], m["tool_definitions_chars"],
            t["tool_ok_rate"], t["args_ok_rate"], t["schema_ok_rate"]))
    print("\n{:<24} {:>9} {:>9}  chamadas (A -> B)".format("caso", "tool A/B", "args A/B"))
    changed = 0
    for case_id in sorted(set(ca) | set(cb)):
        ra = ca.get(case_id, {"n": 0, "tool": 0, "args": 0, "called": []})
        rb = cb.get(case_id, {"n": 0, "tool": 0, "args": 0, "called": []})
        fa = (ra["tool"] / ra["n"]) if ra["n"] else None
        fb = (rb["tool"] / rb["n"]) if rb["n"] else None
        ga = (ra["args"] / ra["n"]) if ra["n"] else None
        gb = (rb["args"] / rb["n"]) if rb["n"] else None
        flag = "" if (fa, ga) == (fb, gb) else " *"
        changed += bool(flag)
        fmt = lambda v: "-" if v is None else "{:.0%}".format(v)  # noqa: E731
        print("{:<24} {:>4}/{:<4} {:>4}/{:<4}  {} -> {}{}".format(
            case_id[:24], fmt(fa), fmt(fb), fmt(ga), fmt(gb), ",".join(sorted(set(ra["called"]))) or "-",
            ",".join(sorted(set(rb["called"]))) or "-", flag))
    print("\n{} caso(s) mudaram (*). Nomes de tools diferentes entre A e B são esperados "
          "depois de uma reorganização.".format(changed))
    return 0


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--cases", default=str(DEFAULT_CASES))
    parser.add_argument("--check-cases", action="store_true",
                        help="only validate the cases against the current tools (no network)")
    parser.add_argument("--backend", choices=("api", "claude-cli"),
                        help="run the cases against a model (api needs ANTHROPIC_API_KEY)")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--effort", default="medium",
                        choices=("low", "medium", "high", "xhigh", "max"), help="api backend only")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--only", help="comma-separated case ids")
    parser.add_argument("--out", help="write the JSON report to this file")
    parser.add_argument("--timeout", type=float, default=180.0, help="seconds per request")
    parser.add_argument("--claude-bin", default="claude")
    parser.add_argument("--compare", nargs=2, metavar=("A.json", "B.json"))
    parser.add_argument("--serve-fake-mcp", nargs=2, metavar=("TOOLS.json", "LOG.jsonl"),
                        help=argparse.SUPPRESS)
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    if args.serve_fake_mcp:
        serve_fake_mcp(*args.serve_fake_mcp)
        return 0
    if args.compare:
        return compare(*args.compare)

    cases = load_cases(Path(args.cases))
    tools = load_server_tools()
    problems = check_cases(cases, tools)
    covered = {name for case in cases if case.get("expected_tool") for name in acceptable_tools(case)}
    if args.check_cases or not args.backend:
        print("{} casos, {} tools no servidor, {} tools cobertas pelos casos".format(
            len(cases), len(tools), len(covered & {t['name'] for t in tools})))
        uncovered = sorted({t["name"] for t in tools} - covered)
        if uncovered:
            print("sem caso: " + ", ".join(uncovered))
        for problem in problems:
            print("ERRO: " + problem)
        print("OK" if not problems else "{} problema(s)".format(len(problems)))
        return 1 if problems else 0
    if problems:
        for problem in problems:
            print("ERRO: " + problem)
        return 1
    if args.only:
        wanted = [x.strip() for x in args.only.split(",") if x.strip()]
        missing = set(wanted) - {c["id"] for c in cases}
        if missing:
            raise SystemExit("unknown case id(s): " + ", ".join(sorted(missing)))
        cases = [c for c in cases if c["id"] in wanted]
    if args.repeat < 1:
        raise SystemExit("--repeat must be >= 1")

    report = run_eval(args, cases, tools)
    print_totals(report)
    if args.out:
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print("resultado: " + args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
