#!/usr/bin/env python3
"""Fetch Jira issue details and optionally prepare local implementation workspace artifacts."""

from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from html import unescape
from pathlib import Path
from typing import Any

ISSUE_KEY_RE = re.compile(r"\b([A-Z][A-Z0-9]+-\d+)\b")
MAX_ATTACHMENT_BYTES_DEFAULT = 1_500_000
MAX_TEXT_PREVIEW_CHARS = 25_000
REQUEST_TIMEOUT_SECONDS = 30

TEXTUAL_CONTENT_TYPES = {
    "application/json",
    "application/xml",
    "application/javascript",
    "application/x-javascript",
    "application/x-yaml",
    "application/yaml",
    "text/plain",
    "text/markdown",
    "text/x-markdown",
    "text/csv",
    "text/xml",
    "text/html",
}

TEXTUAL_EXTENSIONS = {
    ".txt",
    ".md",
    ".markdown",
    ".json",
    ".jsonl",
    ".yaml",
    ".yml",
    ".xml",
    ".csv",
    ".tsv",
    ".js",
    ".ts",
    ".jsx",
    ".tsx",
    ".html",
    ".css",
    ".sql",
    ".log",
}

IMAGE_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".bmp",
    ".svg",
    ".heic",
    ".heif",
}

AC_MARKERS = [
    "acceptance criteria",
    "acceptance criterion",
    "definition of done",
    "done when",
    "criterios de aceptacion",
    "kritéria prijatia",
    "критерии приемки",
    "معايير القبول",
]


def output_and_exit(payload: dict[str, Any], code: int = 0) -> None:
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    raise SystemExit(code)


def env_or_error(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        output_and_exit(
            {
                "ok": False,
                "error": {
                    "type": "missing_env",
                    "message": "Missing Jira credentials. Set JIRA_BASE_URL, JIRA_EMAIL, and JIRA_API_TOKEN.",
                    "missing": [
                        n
                        for n in ["JIRA_BASE_URL", "JIRA_EMAIL", "JIRA_API_TOKEN"]
                        if not os.environ.get(n)
                    ],
                },
            },
            2,
        )
    return value


def normalize_issue_key(issue_input: str) -> str:
    issue_input = issue_input.strip()
    if not issue_input:
        output_and_exit(
            {
                "ok": False,
                "error": {
                    "type": "bad_input",
                    "message": "Provide a Jira issue key like ABC-123 or a Jira issue URL.",
                },
            },
            2,
        )

    key_match = ISSUE_KEY_RE.search(issue_input.upper())
    if key_match:
        return key_match.group(1)

    parsed = urllib.parse.urlparse(issue_input)
    if parsed.scheme and parsed.netloc:
        m = ISSUE_KEY_RE.search(issue_input.upper())
        if m:
            return m.group(1)

    output_and_exit(
        {
            "ok": False,
            "error": {
                "type": "bad_input",
                "message": "Could not extract issue key. Expected format like ABC-123.",
            },
        },
        2,
    )


def basic_auth_header(email: str, token: str) -> str:
    raw = f"{email}:{token}".encode("utf-8")
    return "Basic " + base64.b64encode(raw).decode("ascii")


def jira_get_json(url: str, auth_header: str) -> dict[str, Any]:
    req = urllib.request.Request(url)
    req.add_header("Accept", "application/json")
    req.add_header("Authorization", auth_header)

    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SECONDS) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="replace")
        except Exception:
            pass

        if e.code in (401, 403):
            output_and_exit(
                {
                    "ok": False,
                    "error": {
                        "type": "auth_error",
                        "status": e.code,
                        "message": "Jira authentication/authorization failed. Verify JIRA_EMAIL, JIRA_API_TOKEN, and project permissions.",
                        "details": body[:1000],
                    },
                },
                3,
            )
        if e.code == 404:
            output_and_exit(
                {
                    "ok": False,
                    "error": {
                        "type": "not_found",
                        "status": 404,
                        "message": "Issue not found. Confirm issue key and JIRA_BASE_URL.",
                        "details": body[:1000],
                    },
                },
                4,
            )
        if e.code == 429:
            output_and_exit(
                {
                    "ok": False,
                    "error": {
                        "type": "rate_limited",
                        "status": 429,
                        "message": "Jira rate limit reached. Retry in a moment.",
                        "details": body[:1000],
                    },
                },
                5,
            )

        output_and_exit(
            {
                "ok": False,
                "error": {
                    "type": "http_error",
                    "status": e.code,
                    "message": "Jira request failed.",
                    "details": body[:1000],
                },
            },
            1,
        )
    except urllib.error.URLError as e:
        output_and_exit(
            {
                "ok": False,
                "error": {
                    "type": "network_error",
                    "message": "Network error while calling Jira API.",
                    "details": str(e.reason),
                },
            },
            1,
        )


def adf_to_text(node: Any) -> str:
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return "".join(adf_to_text(n) for n in node)
    if not isinstance(node, dict):
        return ""

    node_type = node.get("type", "")
    content = node.get("content", [])

    if node_type == "text":
        return str(node.get("text", ""))
    if node_type in {"paragraph", "blockquote"}:
        return adf_to_text(content) + "\n"
    if node_type == "heading":
        return adf_to_text(content).strip() + "\n"
    if node_type in {"bulletList", "orderedList"}:
        return "".join(adf_to_text(c) for c in content)
    if node_type == "listItem":
        text = adf_to_text(content).strip()
        return f"- {text}\n" if text else ""
    if node_type == "hardBreak":
        return "\n"
    if node_type == "codeBlock":
        code = adf_to_text(content)
        return f"```\n{code}\n```\n"
    if node_type == "mention":
        attrs = node.get("attrs", {})
        return attrs.get("text", attrs.get("id", ""))
    if node_type == "emoji":
        attrs = node.get("attrs", {})
        return attrs.get("text", "")
    if node_type == "inlineCard":
        attrs = node.get("attrs", {})
        return attrs.get("url", "")
    if node_type == "mediaSingle":
        return "[media]\n"

    if content:
        return adf_to_text(content)
    return ""


def normalize_description(raw: Any) -> str:
    if raw is None:
        return ""
    if isinstance(raw, str):
        return raw
    if isinstance(raw, dict) and raw.get("type") == "doc":
        return adf_to_text(raw).strip()
    return json.dumps(raw, ensure_ascii=False, indent=2)


def html_to_text(value: str) -> str:
    no_tags = re.sub(r"<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", unescape(no_tags)).strip()


def extract_acceptance_candidates(text: str) -> list[str]:
    if not text:
        return []

    lines = [ln.rstrip() for ln in text.splitlines()]
    chunks: list[str] = []

    for marker in AC_MARKERS:
        pattern = re.compile(rf"(?is){re.escape(marker)}\s*[:\-]?\s*(.+?)(?:\n\s*\n|\Z)")
        for match in pattern.finditer(text):
            block = match.group(1).strip()
            if block:
                chunks.append(block)

    checklist = [ln for ln in lines if re.match(r"^\s*[-*]\s+", ln)]
    if checklist:
        chunks.append("\n".join(checklist))

    given_when_then = [
        ln
        for ln in lines
        if re.search(r"\b(Given|When|Then|And)\b", ln, re.IGNORECASE)
    ]
    if given_when_then:
        chunks.append("\n".join(given_when_then))

    seen: set[str] = set()
    unique: list[str] = []
    for chunk in chunks:
        compact = re.sub(r"\s+", " ", chunk).strip().lower()
        if compact and compact not in seen:
            seen.add(compact)
            unique.append(chunk.strip())
    return unique


def looks_textual(filename: str, content_type: str) -> bool:
    ext = os.path.splitext(filename.lower())[1]
    if ext in TEXTUAL_EXTENSIONS:
        return True

    guessed, _ = mimetypes.guess_type(filename)
    ctype = (content_type or guessed or "").split(";")[0].strip().lower()
    return ctype in TEXTUAL_CONTENT_TYPES or ctype.startswith("text/")


def is_image(filename: str, content_type: str) -> bool:
    ext = os.path.splitext(filename.lower())[1]
    if ext in IMAGE_EXTENSIONS:
        return True
    guessed, _ = mimetypes.guess_type(filename)
    ctype = (content_type or guessed or "").split(";")[0].strip().lower()
    return ctype.startswith("image/")


def download_attachment(url: str, auth_header: str, max_bytes: int) -> bytes:
    req = urllib.request.Request(url)
    req.add_header("Authorization", auth_header)
    with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SECONDS) as resp:
        return resp.read(max_bytes + 1)


def sanitize_file_name(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]", "_", name)
    return cleaned or "attachment"


def process_attachments(
    attachments: list[dict[str, Any]],
    auth_header: str,
    issue_key: str,
    max_attachment_bytes: int,
    download_binary_images: bool,
) -> tuple[list[dict[str, Any]], list[str], str | None]:
    if not attachments:
        return [], [], None

    tmp_dir = tempfile.mkdtemp(prefix=f"jira_{issue_key}_")
    processed: list[dict[str, Any]] = []
    unresolved_notes: list[str] = []

    for att in attachments:
        name = str(att.get("filename", "attachment"))
        size = int(att.get("size", 0) or 0)
        content_type = str(att.get("mimeType", ""))
        content_url = str(att.get("content", ""))
        text_like = looks_textual(name, content_type)
        image_like = is_image(name, content_type)

        item: dict[str, Any] = {
            "id": str(att.get("id", "")),
            "name": name,
            "size_bytes": size,
            "mime_type": content_type,
            "content_url": content_url,
            "is_text_like": text_like,
            "is_image": image_like,
            "downloaded": False,
            "local_path": None,
            "text_excerpt": None,
            "note": None,
        }

        if not content_url:
            item["note"] = "Attachment content URL missing in Jira response."
            unresolved_notes.append(f"{name}: missing content URL")
            processed.append(item)
            continue

        if size > max_attachment_bytes:
            item["note"] = f"Skipped download because size {size} exceeds limit {max_attachment_bytes}."
            unresolved_notes.append(f"{name}: oversized attachment skipped")
            processed.append(item)
            continue

        should_download = text_like or (image_like and download_binary_images)
        if not should_download:
            item["note"] = "Binary attachment; metadata only."
            unresolved_notes.append(f"{name}: binary attachment requires manual/LLM interpretation")
            processed.append(item)
            continue

        try:
            raw = download_attachment(content_url, auth_header, max_attachment_bytes)
            if len(raw) > max_attachment_bytes:
                item["note"] = "Attachment exceeded read limit during download."
                unresolved_notes.append(f"{name}: exceeded read limit")
            else:
                local_name = sanitize_file_name(name)
                local_path = os.path.join(tmp_dir, local_name)
                with open(local_path, "wb") as f:
                    f.write(raw)
                item["downloaded"] = True
                item["local_path"] = local_path
                if text_like:
                    text = raw.decode("utf-8", errors="replace")
                    item["text_excerpt"] = text[:MAX_TEXT_PREVIEW_CHARS]
        except Exception as exc:  # noqa: BLE001
            item["note"] = f"Failed to download attachment: {exc}"
            unresolved_notes.append(f"{name}: download failed")

        processed.append(item)

    return processed, unresolved_notes, tmp_dir


def build_issue_url(base_url: str, key: str) -> str:
    return f"{base_url.rstrip('/')}/browse/{key}"


def ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def branchify_summary(summary: str) -> str:
    ascii_summary = summary.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_summary).strip("-")
    return slug[:40] if slug else "task"


def infer_branch_kind(issue_type: str, summary: str, labels: list[str]) -> str:
    issue_type_norm = (issue_type or "").strip().lower()
    summary_norm = (summary or "").strip().lower()
    labels_norm = " ".join(str(x).lower() for x in (labels or []))
    haystack = f"{issue_type_norm} {summary_norm} {labels_norm}"

    fix_tokens = ["bug", "fix", "hotfix", "defect", "error", "crash", "issue"]
    enhance_tokens = ["enhance", "enhancement", "improve", "improvement", "refactor", "optimization", "optimize", "perf", "performance"]

    if issue_type_norm in {"bug", "incident", "hotfix"} or any(t in haystack for t in fix_tokens):
        return "fix"
    if issue_type_norm in {"improvement", "enhancement", "refactor", "chore"} or any(t in haystack for t in enhance_tokens):
        return "enhance"
    return "feature"


def create_branch(
    repo_root: Path,
    issue_key: str,
    summary: str,
    issue_type: str,
    labels: list[str],
    requested_name: str | None,
) -> dict[str, Any]:
    key_part = issue_key.lower()
    branch_kind = infer_branch_kind(issue_type=issue_type, summary=summary, labels=labels)
    default_name = f"{branch_kind}/{key_part}-{branchify_summary(summary)}"
    branch_name = requested_name.strip() if requested_name else default_name

    result: dict[str, Any] = {
        "requested": requested_name,
        "branch_name": branch_name,
        "created": False,
        "checked_out": False,
        "note": None,
    }

    try:
        subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "--is-inside-work-tree"],
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError:
        result["note"] = f"Not a git repository: {repo_root}"
        return result

    exists = subprocess.run(
        ["git", "-C", str(repo_root), "show-ref", "--verify", f"refs/heads/{branch_name}"],
        capture_output=True,
        text=True,
    ).returncode == 0

    if exists:
        subprocess.run(["git", "-C", str(repo_root), "checkout", branch_name], check=True)
        result["checked_out"] = True
        result["note"] = "Branch already existed; checked out."
        return result

    subprocess.run(["git", "-C", str(repo_root), "checkout", "-b", branch_name], check=True)
    result["created"] = True
    result["checked_out"] = True
    return result


def copy_downloaded_attachments(
    attachments: list[dict[str, Any]],
    target_attachments_dir: Path,
) -> list[dict[str, Any]]:
    ensure_dir(target_attachments_dir)
    saved: list[dict[str, Any]] = []

    for att in attachments:
        local_path = att.get("local_path")
        if not local_path:
            continue

        src = Path(local_path)
        if not src.exists():
            continue

        target_name = sanitize_file_name(att.get("name") or src.name)
        target = target_attachments_dir / target_name
        target.write_bytes(src.read_bytes())

        entry = {
            "id": att.get("id"),
            "name": att.get("name"),
            "mime_type": att.get("mime_type"),
            "size_bytes": att.get("size_bytes"),
            "saved_path": str(target),
            "relative_path": f"attachments/{target_name}",
            "is_image": bool(att.get("is_image")),
            "content_url": att.get("content_url"),
        }
        saved.append(entry)

    return saved


def write_issue_markdown(
    issue_payload: dict[str, Any],
    acceptance_candidates: list[str],
    saved_attachments: list[dict[str, Any]],
    output_dir: Path,
) -> Path:
    key = issue_payload.get("key", "UNKNOWN")
    summary = issue_payload.get("summary", "")
    status = issue_payload.get("status", "")
    priority = issue_payload.get("priority", "")
    issue_type = issue_payload.get("issue_type", "")
    parent_key = issue_payload.get("parent_key")
    labels = issue_payload.get("labels") or []
    description = issue_payload.get("description", "")

    ensure_dir(output_dir)
    md_path = output_dir / f"{key}.md"

    lines: list[str] = []
    lines.append(f"# {key} - {summary}")
    lines.append("")
    lines.append("## Jira Meta")
    lines.append(f"- Key: `{key}`")
    lines.append(f"- Type: `{issue_type}`")
    lines.append(f"- Status: `{status}`")
    lines.append(f"- Priority: `{priority}`")
    lines.append(f"- Parent: `{parent_key}`" if parent_key else "- Parent: _(none)_")
    lines.append(f"- Labels: {', '.join(f'`{x}`' for x in labels)}" if labels else "- Labels: _(none)_")
    lines.append("")

    lines.append("## Description")
    lines.append("")
    lines.append(description if description else "_(empty)_")
    lines.append("")

    lines.append("## Acceptance Criteria Candidates")
    lines.append("")
    if acceptance_candidates:
        for item in acceptance_candidates:
            lines.append(f"- {item}")
    else:
        lines.append("- _(not detected)_")
    lines.append("")

    lines.append("## Attachments")
    lines.append("")
    if saved_attachments:
        for att in saved_attachments:
            lines.append(
                f"- {att['name']} (`{att['mime_type'] or 'unknown'}`, {att['size_bytes']} bytes)"
            )
            if att.get("is_image"):
                lines.append(f"  ![{att['name']}]({att['relative_path']})")
            else:
                lines.append(f"  [Open attachment]({att['relative_path']})")
    else:
        lines.append("- _(no downloaded attachments)_")
    lines.append("")

    md_path.write_text("\n".join(lines), encoding="utf-8")
    return md_path


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fetch Jira issue data and optionally prepare local branch + markdown brief."
    )
    parser.add_argument("issue", help="Jira issue key or URL (e.g., ABC-123)")
    parser.add_argument(
        "--repo-root",
        default=os.getcwd(),
        help="Target repo path for markdown output and branch creation. Default: current directory.",
    )
    parser.add_argument(
        "--write-md",
        action="store_true",
        help="Write a markdown brief and copy downloaded attachments into the repo.",
    )
    parser.add_argument(
        "--output-subdir",
        default=".jira-tasks",
        help="Subdirectory under repo root for generated issue folder. Default: .jira-tasks",
    )
    parser.add_argument(
        "--create-branch",
        action="store_true",
        help="Create/switch to a context-based branch in --repo-root (feature/fix/enhance).",
    )
    parser.add_argument(
        "--branch-name",
        default=None,
        help="Optional explicit branch name. Default: <feature|fix|enhance>/<issue-key>-<slug>",
    )
    parser.add_argument(
        "--max-attachment-bytes",
        type=int,
        default=MAX_ATTACHMENT_BYTES_DEFAULT,
        help=f"Attachment download size limit. Default: {MAX_ATTACHMENT_BYTES_DEFAULT}",
    )
    parser.add_argument(
        "--download-binary-images",
        action="store_true",
        help="Download image attachments (png/jpg/...) in addition to text-like attachments.",
    )
    return parser.parse_args(argv[1:])


def main(argv: list[str]) -> None:
    args = parse_args(argv)

    jira_base = env_or_error("JIRA_BASE_URL")
    jira_email = env_or_error("JIRA_EMAIL")
    jira_token = env_or_error("JIRA_API_TOKEN")

    issue_input = args.issue
    issue_key = normalize_issue_key(issue_input)
    auth = basic_auth_header(jira_email, jira_token)

    fields = [
        "summary",
        "description",
        "attachment",
        "issuetype",
        "priority",
        "status",
        "labels",
        "parent",
        "subtasks",
    ]
    issue_api = (
        jira_base.rstrip("/")
        + "/rest/api/3/issue/"
        + urllib.parse.quote(issue_key)
        + "?fields="
        + urllib.parse.quote(",".join(fields))
    )

    issue_data = jira_get_json(issue_api, auth)
    issue_fields = issue_data.get("fields", {})

    summary = str(issue_fields.get("summary") or "").strip()
    description_text = normalize_description(issue_fields.get("description"))
    acceptance_candidates = extract_acceptance_candidates(description_text)

    attachments = issue_fields.get("attachment") or []
    processed_attachments, unresolved_notes, tmp_dir = process_attachments(
        attachments,
        auth,
        issue_key,
        max_attachment_bytes=args.max_attachment_bytes,
        download_binary_images=args.download_binary_images or args.write_md,
    )

    issue_payload: dict[str, Any] = {
        "id": str(issue_data.get("id", "")),
        "key": str(issue_data.get("key", issue_key)),
        "summary": summary,
        "description": description_text,
        "description_html_text_fallback": html_to_text(description_text)
        if "<" in description_text and ">" in description_text
        else None,
        "status": ((issue_fields.get("status") or {}).get("name") or ""),
        "priority": ((issue_fields.get("priority") or {}).get("name") or ""),
        "issue_type": ((issue_fields.get("issuetype") or {}).get("name") or ""),
        "labels": issue_fields.get("labels") or [],
        "parent_key": ((issue_fields.get("parent") or {}).get("key") or None),
        "subtask_keys": [
            st.get("key")
            for st in (issue_fields.get("subtasks") or [])
            if st.get("key")
        ],
    }

    workspace_actions: dict[str, Any] = {
        "repo_root": str(Path(args.repo_root).resolve()),
        "markdown": None,
        "branch": None,
    }

    repo_root = Path(args.repo_root).resolve()

    if args.write_md:
        issue_dir = repo_root / args.output_subdir / issue_key
        attachments_dir = issue_dir / "attachments"
        saved_attachments = copy_downloaded_attachments(processed_attachments, attachments_dir)
        md_path = write_issue_markdown(
            issue_payload,
            acceptance_candidates,
            saved_attachments,
            issue_dir,
        )
        workspace_actions["markdown"] = {
            "file": str(md_path),
            "issue_dir": str(issue_dir),
            "attachments_dir": str(attachments_dir),
            "saved_attachments": saved_attachments,
        }

    if args.create_branch:
        branch_result = create_branch(
            repo_root=repo_root,
            issue_key=issue_key,
            summary=summary,
            issue_type=issue_payload.get("issue_type", ""),
            labels=issue_payload.get("labels", []),
            requested_name=args.branch_name,
        )
        workspace_actions["branch"] = branch_result

    payload: dict[str, Any] = {
        "ok": True,
        "input": issue_input,
        "issue_key": issue_key,
        "issue_url": build_issue_url(jira_base, issue_key),
        "issue": issue_payload,
        "acceptance_criteria_candidates": acceptance_candidates,
        "attachments": processed_attachments,
        "unresolved_attachment_notes": unresolved_notes,
        "artifact_dir": tmp_dir,
        "workspace_actions": workspace_actions,
        "instructions_for_codex": [
            "Translate non-English prose to English.",
            "Preserve issue keys/IDs/URLs/code/JSON exactly.",
            "Create/update markdown brief if workspace_actions.markdown exists.",
            "Embed downloaded images from markdown attachment paths.",
            "Ask targeted clarification questions if open questions exist; once answered, execute implementation immediately.",
            "If branch kind is feature, require creating a new component/module with clean structure and clear separation of concerns.",
            "Produce output headings: English Spec, UI / Attachments Summary, Implementation Prompt, Open Questions / Assumptions.",
        ],
    }

    output_and_exit(payload, 0)


if __name__ == "__main__":
    main(sys.argv)
