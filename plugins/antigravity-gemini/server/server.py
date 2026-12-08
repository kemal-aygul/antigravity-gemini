# /// script
# requires-python = ">=3.10"
# dependencies = ["mcp>=2.3,<3"]
# ///
"""MCP stdio bridge for invoking Google Antigravity CLI (agy) agents."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
from pathlib import Path
from typing import Any

from mcp.server import MCPServer


def _default_agy_paths() -> list[str]:
    """Default install locations of the Antigravity CLI, without user-specific paths."""
    paths: list[str] = []
    local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app_data:
        paths.append(str(Path(local_app_data) / "agy" / "bin" / "agy.exe"))
    home = Path.home()
    paths.append(str(home / "AppData" / "Local" / "agy" / "bin" / "agy.exe"))
    paths.append(str(home / ".local" / "bin" / "agy"))
    return paths


VALID_EFFORTS = {"low", "medium", "high", "xhigh", "max"}
VALID_MODES = {"accept-edits", "auto", "plan"}
FRONTMATTER_KEYS = {"name", "description", "model", "mainAgent", "subagent"}
BATCH_SUFFIXES = {".cmd", ".bat"}
AUTH_HINT_TOKENS = (
    "not signed in",
    "sign in",
    "sign-in",
    "login",
    "log in",
    "unauthenticated",
    "authentication",
    "credential",
)
QUOTA_HINT_TOKENS = (
    "quota",
    "exhausted",
    "rate limit",
    "resource_exhausted",
    "429",
)
SECRET_ENV_VARS = (
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "GOOGLE_GENAI_API_KEY",
    "GOOGLE_CLOUD_ACCESS_TOKEN",
)
_GOOGLE_API_KEY_RE = re.compile(r"AIza[0-9A-Za-z_\-]{35}")
_BEARER_TOKEN_RE = re.compile(r"\b(Bearer[ \t]+)[0-9A-Za-z_\-.~+/=]+")
_OAUTH_TOKEN_RE = re.compile(r"ya29\.[0-9A-Za-z_\-\.]+")
# Claude Code cuts every tool call at the "timeout" in .mcp.json (960 s); keep
# agy's own limit plus the 15 s grace period below it.
MAX_TIMEOUT_SECONDS = 940
MAX_OUTPUT_BYTES = 4 * 1024 * 1024
_OUTPUT_TRUNCATED_SUFFIX = "\n[output truncated at 4 MiB]"
# Windows CreateProcess command line limit is 32767 chars; agy gets the prompt as one argument.
MAX_PROMPT_CHARS = 30000

mcp = MCPServer(
    name="antigravity-bridge",
    instructions=(
        "Bridge to invoke local Google Antigravity CLI (agy) agents, models, "
        "and custom subagents from Claude Code."
    ),
)


def redact_secrets(text: str) -> str:
    """Replace sensitive env var values, API keys, Bearer tokens, and OAuth tokens."""
    if not text:
        return text

    env_secrets: list[str] = []
    for var_name in SECRET_ENV_VARS:
        val = os.environ.get(var_name, "").strip()
        if len(val) >= 8:
            env_secrets.append(val)
    for secret in sorted(set(env_secrets), key=len, reverse=True):
        text = text.replace(secret, "[REDACTED]")

    text = _GOOGLE_API_KEY_RE.sub("[REDACTED]", text)
    text = _BEARER_TOKEN_RE.sub(r"\1[REDACTED]", text)
    text = _OAUTH_TOKEN_RE.sub("[REDACTED]", text)
    return text


def _error_payload(
    message: str,
    error_type: str,
    retryable: bool,
    **extra: Any,
) -> str:
    """Serialize a structured MCP tool error response.

    error_type is one of: "validation", "binary_missing", "auth",
    "timeout", "quota", "runtime".
    """
    payload: dict[str, Any] = {
        "ok": False,
        "error": redact_secrets(message),
        "error_type": error_type,
        "retryable": retryable,
        **extra,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _classify_cli_error(stdout: str, stderr: str) -> tuple[str, bool]:
    """Classify a failed agy invocation into (error_type, retryable)."""
    combined = f"{stderr}\n{stdout}".lower()
    if any(tok in combined for tok in AUTH_HINT_TOKENS):
        return "auth", False
    if any(tok in combined for tok in QUOTA_HINT_TOKENS):
        return "quota", True
    return "runtime", True


def _truncate_output(text: str) -> str:
    """Cap decoded subprocess output at MAX_OUTPUT_BYTES characters."""
    if len(text) > MAX_OUTPUT_BYTES:
        return text[:MAX_OUTPUT_BYTES] + _OUTPUT_TRUNCATED_SUFFIX
    return text


def resolve_agy_binary() -> str:
    """Resolve the path to agy.exe using env, PATH, or default install path."""
    candidates = [
        os.environ.get("AGY_BIN", "").strip(),
        shutil.which("agy") or "",
        *_default_agy_paths(),
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            if Path(candidate).suffix.lower() in BATCH_SUFFIXES:
                # cmd.exe would interpret &, |, % and similar characters inside the
                # prompt, so batch wrappers are never run. The official CLI is agy.exe.
                continue
            return str(Path(candidate))
    raise FileNotFoundError(
        "Antigravity CLI (agy) not found. Install it, sign in once by running "
        "'agy' in a terminal, or set the AGY_BIN environment variable to the full "
        "path of the agy executable (not a .cmd or .bat wrapper)."
    )


def parse_frontmatter(path: Path) -> dict[str, str]:
    """Extract top-level frontmatter fields from a markdown agent file.

    Handles plain values and YAML block scalars (>, >-, |, |-) whose text sits on
    the following indented lines. Indented lines never set a top-level key.
    """
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}

    meta: dict[str, str] = {}
    block_key = ""
    block_style = ""
    block_lines: list[str] = []

    for line in [*lines[1:], "---"]:
        is_end = line.strip() == "---"
        if not is_end and line[:1] in (" ", "\t"):
            if block_key:
                block_lines.append(line.strip())
            continue
        if block_key:
            joiner = "\n" if block_style.startswith("|") else " "
            meta[block_key] = joiner.join(block_lines).strip()
            block_key, block_style, block_lines = "", "", []
        if is_end:
            break
        stripped = line.strip()
        if ":" not in stripped or stripped.startswith("#"):
            continue
        key, _, value = stripped.partition(":")
        key = key.strip()
        value = value.strip()
        if key not in FRONTMATTER_KEYS:
            continue
        if value in (">", ">-", ">+", "|", "|-", "|+"):
            block_key, block_style = key, value
        else:
            meta[key] = value.strip("'\"")
    return meta


def _scan_agent_dirs(workspace_dir: str) -> list[dict[str, Any]]:
    """Discover markdown custom agent definitions globally and in workspace."""
    roots: list[tuple[str, Path]] = [
        ("global", Path.home() / ".gemini" / "config" / "agents"),
    ]
    if workspace_dir.strip():
        ws = Path(workspace_dir.strip())
        roots.append(("workspace", ws / ".agents" / "agents"))
        roots.append(("workspace", ws / ".agent" / "agents"))

    agents: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    for scope, directory in roots:
        if not directory.is_dir():
            continue
        for md_file in sorted(directory.glob("*.md")):
            resolved = str(md_file.resolve())
            if resolved in seen_paths:
                continue
            seen_paths.add(resolved)
            meta = parse_frontmatter(md_file)
            agents.append(
                {
                    "name": meta.get("name") or md_file.stem,
                    "description": meta.get("description", ""),
                    "model": meta.get("model", "inherit"),
                    "mainAgent": meta.get("mainAgent", "true"),
                    "subagent": meta.get("subagent", "true"),
                    "scope": scope,
                    "path": resolved,
                }
            )
    return agents


def _kill_process_tree(pid: int) -> None:
    """Kill a process and every child it started; ignore processes already gone."""
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        return
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)


async def _run_subprocess(
    args: list[str],
    cwd: str | None = None,
    timeout_seconds: int = 300,
) -> tuple[int, str, str]:
    """Run a subprocess without a shell, enforce the timeout, and clean up children.

    The process gets its own process group, so on timeout or cancellation the
    whole tree (agy and anything it started) is killed, not only agy itself.
    """
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"

    kwargs: dict[str, Any] = {}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True

    proc = await asyncio.create_subprocess_exec(
        *args,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=cwd or None,
        env=env,
        **kwargs,
    )
    try:
        stdout_bytes, stderr_bytes = await asyncio.wait_for(
            proc.communicate(),
            timeout=timeout_seconds,
        )
    except (TimeoutError, asyncio.CancelledError):
        _kill_process_tree(proc.pid)
        with contextlib.suppress(TimeoutError, ProcessLookupError):
            await asyncio.wait_for(proc.wait(), timeout=5)
        raise

    return (
        proc.returncode if proc.returncode is not None else -1,
        _truncate_output(stdout_bytes.decode("utf-8", errors="replace")),
        _truncate_output(stderr_bytes.decode("utf-8", errors="replace")),
    )


def _extract_json_payload(stdout: str) -> Any:
    """Parse agy's JSON result from stdout, skipping any status lines around it.

    When several JSON values appear, the last one wins: agy prints its result
    last, and earlier status lines may also look like JSON.
    """
    text = stdout.strip()
    if not text:
        return None
    with contextlib.suppress(json.JSONDecodeError):
        return json.loads(text)

    decoder = json.JSONDecoder()
    found: Any = None
    idx = 0
    while idx < len(text):
        if text[idx] in "{[":
            try:
                obj, end = decoder.raw_decode(text, idx)
            except json.JSONDecodeError:
                idx += 1
                continue
            found = obj
            idx = end
        else:
            idx += 1
    return found


@mcp.tool()
async def list_antigravity_agents(workspace_dir: str = "") -> str:
    """List available Antigravity CLI and custom markdown agents.

    Args:
        workspace_dir: Optional project directory to also scan .agents/agents/*.md.
    """
    if workspace_dir.strip() and not Path(workspace_dir.strip()).is_dir():
        return _error_payload(
            f"workspace_dir does not exist or is not a directory: {workspace_dir}",
            "validation",
            False,
        )

    try:
        agy_bin = resolve_agy_binary()
    except FileNotFoundError as exc:
        return _error_payload(str(exc), "binary_missing", False)

    try:
        cli_exit, cli_agents_output, cli_stderr = await _run_subprocess(
            [agy_bin, "agents"],
            cwd=workspace_dir.strip() or None,
            timeout_seconds=20,
        )
    except TimeoutError:
        return _error_payload(
            "Antigravity CLI timed out while listing agents.",
            "timeout",
            True,
        )
    except Exception as exc:  # noqa: BLE001
        return _error_payload(str(exc), "runtime", True)

    custom_agents = _scan_agent_dirs(workspace_dir)
    redacted_output = redact_secrets(cli_agents_output.strip())
    redacted_stderr = redact_secrets(cli_stderr.strip())
    note = (
        "Passing agent='' runs Antigravity's default primary agent, which "
        "can also spawn built-in 'research' and 'browser' subagents."
    )
    if cli_exit != 0:
        error_type, retryable = _classify_cli_error(cli_agents_output, cli_stderr)
        extra: dict[str, Any] = {
            "agy_binary": agy_bin,
            "cli_exit_code": cli_exit,
            "cli_agents_output": redacted_output,
            "custom_agents": custom_agents,
            "note": note,
        }
        if redacted_stderr:
            extra["cli_stderr"] = redacted_stderr
        return _error_payload(
            f"Antigravity CLI 'agents' exited with code {cli_exit}.",
            error_type,
            retryable,
            **extra,
        )

    payload: dict[str, Any] = {
        "ok": True,
        "agy_binary": agy_bin,
        "cli_exit_code": cli_exit,
        "cli_agents_output": redacted_output,
        "custom_agents": custom_agents,
        "note": note,
    }
    if redacted_stderr:
        payload["cli_stderr"] = redacted_stderr
    return json.dumps(payload, ensure_ascii=False, indent=2)


@mcp.tool()
async def list_antigravity_models() -> str:
    """List available models from the installed Antigravity CLI."""
    try:
        agy_bin = resolve_agy_binary()
    except FileNotFoundError as exc:
        return _error_payload(str(exc), "binary_missing", False)

    try:
        exit_code, stdout, stderr = await _run_subprocess(
            [agy_bin, "models"],
            timeout_seconds=20,
        )
    except TimeoutError:
        return _error_payload(
            "Antigravity CLI timed out while listing models.",
            "timeout",
            True,
        )
    except Exception as exc:  # noqa: BLE001
        return _error_payload(str(exc), "runtime", True)

    models: list[dict[str, str]] = []
    for line in stdout.splitlines():
        if "\t" in line:
            model_id, _, label = line.partition("\t")
            if model_id.strip():
                models.append({"id": model_id.strip(), "label": label.strip()})

    redacted_raw = redact_secrets(stdout.strip()) if (not models and stdout.strip()) else ""
    redacted_stderr = redact_secrets(stderr.strip())
    if exit_code != 0:
        error_type, retryable = _classify_cli_error(stdout, stderr)
        extra: dict[str, Any] = {
            "exit_code": exit_code,
            "models": models,
        }
        if redacted_raw:
            extra["raw_output"] = redacted_raw
        if redacted_stderr:
            extra["stderr"] = redacted_stderr
        return _error_payload(
            f"Antigravity CLI 'models' exited with code {exit_code}.",
            error_type,
            retryable,
            **extra,
        )

    payload: dict[str, Any] = {
        "ok": True,
        "exit_code": exit_code,
        "models": models,
    }
    if redacted_raw:
        payload["raw_output"] = redacted_raw
    if redacted_stderr:
        payload["stderr"] = redacted_stderr
    return json.dumps(payload, ensure_ascii=False, indent=2)


def parse_usage_output(stdout: str) -> list[dict[str, Any]]:
    """Parse `agy -p /usage` lines: group<TAB>limit<TAB>percent%<TAB>reset time."""
    rows: list[dict[str, Any]] = []
    for line in stdout.splitlines():
        parts = [part.strip() for part in line.split("\t")]
        if len(parts) != 4 or not parts[2].endswith("%"):
            continue
        try:
            remaining = float(parts[2].rstrip("%"))
        except ValueError:
            continue
        rows.append(
            {
                "group": parts[0],
                "limit": parts[1],
                "remaining_percent": int(remaining) if remaining.is_integer() else remaining,
                "resets_at": parts[3],
            }
        )
    return rows


@mcp.tool()
async def get_antigravity_usage() -> str:
    """Show the remaining Antigravity quota for this account (no model call, no quota used).

    Returns one row per model group and limit window (for example "Gemini Models",
    "Weekly Limit Remaining"), with the remaining percent and the UTC reset time.
    Accounts connected with a GEMINI_API_KEY have no account quota; check AI Studio instead.
    """
    try:
        agy_bin = resolve_agy_binary()
    except FileNotFoundError as exc:
        return _error_payload(str(exc), "binary_missing", False)

    try:
        exit_code, stdout, stderr = await _run_subprocess(
            [agy_bin, "-p", "/usage", "--print-timeout", "30s"],
            timeout_seconds=45,
        )
    except TimeoutError:
        return _error_payload(
            "Antigravity CLI timed out while fetching usage.",
            "timeout",
            True,
        )
    except Exception as exc:  # noqa: BLE001
        return _error_payload(str(exc), "runtime", True)

    rows = parse_usage_output(stdout)
    ok = exit_code == 0 and bool(rows)
    payload: dict[str, Any] = {
        "ok": ok,
        "exit_code": exit_code,
        "usage": rows,
    }
    if not rows:
        payload["raw_output"] = redact_secrets(stdout.strip())[:2000]
        payload["hint"] = (
            "No quota rows found. Accounts using a GEMINI_API_KEY have no account quota "
            "(see AI Studio); otherwise run '/usage' inside an interactive 'agy' session."
        )
    redacted_stderr = redact_secrets(stderr.strip())
    if redacted_stderr:
        payload["stderr"] = redacted_stderr[:2000]
    if not ok:
        error_type, retryable = _classify_cli_error(stdout, stderr)
        payload["error_type"] = error_type
        payload["retryable"] = retryable
        if error_type == "auth":
            payload["hint"] = (
                "Authentication may be missing. Run 'agy' interactively once in a terminal "
                "to sign in with your Google account."
            )
    return json.dumps(payload, ensure_ascii=False, indent=2)


def build_run_command(
    agy_bin: str,
    prompt: str,
    *,
    agent: str = "",
    model: str = "",
    effort: str = "",
    mode: str = "",
    sandbox: bool = True,
    skip_permissions: bool = False,
    conversation_id: str = "",
    timeout_seconds: int = 300,
) -> list[str]:
    """Build the agy command for one headless task.

    Slash commands are disabled so a prompt that starts with "/" (for example
    "/swarm ...") is sent to the model as text instead of running a CLI command.
    """
    cmd = [agy_bin, "-p", prompt, "--output-format", "json", "--disable-slash-commands"]
    if agent.strip():
        cmd.extend(["--agent", agent.strip()])
    if model.strip():
        cmd.extend(["--model", model.strip()])
    if effort:
        cmd.extend(["--effort", effort])
    if mode:
        cmd.extend(["--mode", mode])
    if sandbox:
        cmd.append("--sandbox")
    if skip_permissions:
        cmd.append("--dangerously-skip-permissions")
    if conversation_id.strip():
        cmd.extend(["--conversation", conversation_id.strip()])
    cmd.extend(["--print-timeout", f"{int(timeout_seconds)}s"])
    return cmd


@mcp.tool()
async def run_antigravity_agent(
    prompt: str,
    agent: str = "",
    model: str = "",
    effort: str = "",
    mode: str = "",
    cwd: str = "",
    sandbox: bool = True,
    skip_permissions: bool = False,
    conversation_id: str = "",
    timeout_seconds: int = 900,
) -> str:
    """Run a task on an Antigravity agent in non-interactive headless mode.

    Args:
        prompt: Instruction or task prompt for the Antigravity agent (at most 30000 chars;
            put larger content in files under cwd and reference their paths instead).
        agent: Optional custom agent name (from list_antigravity_agents).
        model: Optional model ID (from list_antigravity_models).
        effort: Optional reasoning effort: low, medium, high, xhigh, max.
        mode: Optional execution mode: accept-edits, auto, plan.
        cwd: Optional working directory for the agent.
        sandbox: Run with Antigravity terminal sandbox enabled (default True).
        skip_permissions: Auto-approve tool permission requests (default False).
        conversation_id: Optional conversation ID to resume.
        timeout_seconds: Maximum execution time in seconds (default 900, at most 940).
    """
    if not prompt.strip():
        return _error_payload("prompt cannot be empty", "validation", False)

    if len(prompt) > MAX_PROMPT_CHARS:
        return _error_payload(
            f"Prompt is too long ({len(prompt)} chars, limit {MAX_PROMPT_CHARS}) for a "
            "command-line argument. Put large content in files under `cwd` and reference "
            "their paths in the prompt instead.",
            "validation",
            False,
        )

    work_dir: str | None = None
    if cwd.strip():
        candidate = Path(cwd.strip())
        if not candidate.is_dir():
            return _error_payload(
                f"cwd does not exist or is not a directory: {cwd}",
                "validation",
                False,
            )
        work_dir = str(candidate)

    effort_clean = effort.strip().lower()
    if effort_clean and effort_clean not in VALID_EFFORTS:
        return _error_payload(
            f"Invalid effort '{effort}'. Must be one of: {sorted(VALID_EFFORTS)}",
            "validation",
            False,
        )

    mode_clean = mode.strip().lower()
    if mode_clean and mode_clean not in VALID_MODES:
        return _error_payload(
            f"Invalid mode '{mode}'. Must be one of: {sorted(VALID_MODES)}",
            "validation",
            False,
        )

    if timeout_seconds <= 0:
        return _error_payload("timeout_seconds must be > 0", "validation", False)
    timeout_note = ""
    if timeout_seconds > MAX_TIMEOUT_SECONDS:
        timeout_note = (
            f"timeout_seconds {timeout_seconds} lowered to {MAX_TIMEOUT_SECONDS}, the most "
            "Claude Code's MCP tool timeout allows; split longer tasks."
        )
        timeout_seconds = MAX_TIMEOUT_SECONDS

    try:
        agy_bin = resolve_agy_binary()
    except FileNotFoundError as exc:
        return _error_payload(str(exc), "binary_missing", False)

    cmd = build_run_command(
        agy_bin,
        prompt,
        agent=agent,
        model=model,
        effort=effort_clean,
        mode=mode_clean,
        sandbox=sandbox,
        skip_permissions=skip_permissions,
        conversation_id=conversation_id,
        timeout_seconds=timeout_seconds,
    )

    try:
        exit_code, stdout, stderr = await _run_subprocess(
            cmd,
            cwd=work_dir,
            timeout_seconds=int(timeout_seconds) + 15,
        )
    except TimeoutError:
        return _error_payload(
            f"Antigravity CLI timed out after {timeout_seconds}s.",
            "timeout",
            True,
        )
    except Exception as exc:  # noqa: BLE001
        return _error_payload(str(exc), "runtime", True)

    parsed = _extract_json_payload(stdout)
    result_value: Any = parsed if parsed is not None else stdout.strip()
    if isinstance(result_value, str):
        result_value = redact_secrets(result_value)
    elif isinstance(result_value, dict) and isinstance(result_value.get("response"), str):
        result_value = dict(result_value)
        result_value["response"] = redact_secrets(result_value["response"])

    ok = exit_code == 0
    payload: dict[str, Any] = {
        "ok": ok,
        "exit_code": exit_code,
        "result": result_value,
    }
    redacted_stderr = redact_secrets(stderr.strip())
    if redacted_stderr or not ok:
        payload["stderr"] = redacted_stderr
    if timeout_note:
        payload["note"] = timeout_note

    if not ok:
        error_type, retryable = _classify_cli_error(stdout, stderr)
        payload["error_type"] = error_type
        payload["retryable"] = retryable
        if error_type == "auth":
            payload["hint"] = (
                "Authentication may be missing. Run 'agy' interactively once in a terminal "
                "to sign in with your Google account."
            )

    return json.dumps(payload, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    mcp.run(transport="stdio")
