---
name: jira-task-to-feature
description: Convert a Jira issue key or issue URL into an execution-ready feature workflow. Use when the user wants Jira details fetched, non-English ticket text translated to English while preserving keys/IDs/URLs/code/JSON, image attachments exported into a local markdown brief, a feature branch created, clarification questions asked, then implementation started immediately after answers.
argument-hint: <ISSUE_KEY_OR_URL>
allowed-tools:
  - Bash
  - Read
  - Edit
  - Write
  - Glob
  - Grep
---

# Jira Task to Feature

## Workflow

1. Run the helper script from the active repo root:
   ```
   python3 ~/.claude/skills/jira-task-to-feature/scripts/jira_fetch_and_prompt.py "<ISSUE_KEY_OR_URL>" --repo-root "$PWD" --write-md --create-branch --download-binary-images
   ```
2. Read the script output payload (JSON).
3. Confirm side effects completed:
   - markdown brief created under `.jira-tasks/<ISSUE_KEY>/<ISSUE_KEY>.md`
   - image attachments copied to `.jira-tasks/<ISSUE_KEY>/attachments/`
   - branch checked out (`<feature|fix|enhance>/<issue-key>-<slug>` unless overridden)
4. Translate non-English prose to English.
5. Preserve these values exactly as-is:
   - issue keys and IDs
   - URLs
   - code blocks
   - JSON snippets
6. Summarize UI implications from issue text and attachments:
   - screens involved
   - layout clues
   - loading/empty/error states
   - key copy text
7. Produce output with the exact headings and order below.
8. Write/overwrite `.jira-tasks/<ISSUE_KEY>/<ISSUE_KEY>.md` with the translated final output sections so the file is execution-ready (not raw Jira text).
9. If there are open questions, ask concise blocking questions.
10. After user answers, execute implementation immediately in the checked-out branch.

## Output Format

Always return Markdown with these headings in this exact order:

## English Spec

Create a clean structured English spec from Jira fields (summary, description, acceptance criteria, context).

## UI / Attachments Summary

Summarize what UI artifacts imply. Reference exported image paths from `.jira-tasks/<ISSUE_KEY>/attachments/`.

## Implementation Prompt

Provide a coding-start prompt tailored to the active repo that includes:
- scope
- assumptions
- edge cases
- suggested files to inspect
- step-by-step plan
- test checklist
- for `feature/*` branches: create a new component/module with clean structure, focused responsibilities, and readable code

## Open Questions / Assumptions

List unresolved product/technical ambiguities and assumptions.

## Execution Rule

- If open questions are blocking, ask them first.
- After the user answers, start implementation immediately without asking for another confirmation.
- If there are no blocking questions, start implementation immediately.
- Branch naming default must be context-based without prefix: `feature/*`, `fix/*`, `enhance/*`.

## Notes

- The Python script performs deterministic Jira fetching plus workspace preparation (markdown, attachments, branch).
- Do not claim visual details that are not inferable from ticket content or attachments.
- If Jira fetch is partial or fails, still return all four sections and explain what is missing.
- Required environment variables: `JIRA_BASE_URL`, `JIRA_EMAIL`, `JIRA_API_TOKEN`.
