# Jira Task to Feature — Claude Code Skill

A Claude Code skill that fetches a Jira issue and bootstraps an implementation-ready workspace: markdown brief, image attachments, feature branch, English translation, and an implementation plan — then starts coding.

## Installation

1. Copy the `jira-task-to-feature/` folder into your Claude Code skills directory:

```bash
# Clone the repo
git clone https://github.com/<YOUR_ORG>/jira-task-to-feature.git

# Copy to Claude Code skills
cp -r jira-task-to-feature ~/.claude/skills/jira-task-to-feature
```

2. Set the required environment variables in your shell profile (`~/.zshrc` or `~/.bashrc`):

```bash
export JIRA_BASE_URL="https://your-company.atlassian.net"
export JIRA_EMAIL="your-email@company.com"
export JIRA_API_TOKEN="your-jira-api-token"
```

> To generate a Jira API token, go to: https://id.atlassian.com/manage-profile/security/api-tokens

3. Reload your shell:

```bash
source ~/.zshrc
```

## Usage

In any Claude Code session, run:

```
/jira-task-to-feature ORD-123
```

Or with a full Jira URL:

```
/jira-task-to-feature https://your-company.atlassian.net/browse/ORD-123
```

## What It Does

1. **Fetches** the Jira issue (summary, description, acceptance criteria, attachments)
2. **Creates** a local markdown brief at `.jira-tasks/<ISSUE_KEY>/<ISSUE_KEY>.md`
3. **Downloads** image attachments to `.jira-tasks/<ISSUE_KEY>/attachments/`
4. **Creates** a context-based git branch (`feature/*`, `fix/*`, or `enhance/*`)
5. **Translates** non-English ticket text to English (preserving keys, URLs, code, JSON)
6. **Generates** an implementation prompt with scope, edge cases, file suggestions, and test checklist
7. **Asks** blocking clarification questions if needed
8. **Starts implementation** immediately after answers

## Folder Structure

```
jira-task-to-feature/
├── SKILL.md                          # Skill definition (Claude reads this)
├── README.md                         # This file
└── scripts/
    └── jira_fetch_and_prompt.py      # Jira API fetcher (Python 3, stdlib only)
```

## Requirements

- **Python 3.10+** (uses stdlib only — no pip install needed)
- **Git** (for branch creation)
- **Claude Code** CLI
- **Jira Cloud** account with API token access

## Generated Files

After running the skill, your repo will have:

```
your-repo/
├── .jira-tasks/
│   └── ORD-123/
│       ├── ORD-123.md                # Execution-ready markdown brief
│       └── attachments/
│           ├── screenshot1.png
│           └── mockup.jpg
```

> Add `.jira-tasks/` to your `.gitignore` if you don't want to commit these files.

## Troubleshooting

| Problem | Fix |
|---------|-----|
| `Missing Jira credentials` | Set `JIRA_BASE_URL`, `JIRA_EMAIL`, `JIRA_API_TOKEN` env vars |
| `401 / 403 auth error` | Verify your API token and email; check project permissions |
| `404 not found` | Confirm the issue key exists and `JIRA_BASE_URL` is correct |
| `429 rate limited` | Wait a moment and retry |
| Skill not showing up | Ensure folder is at `~/.claude/skills/jira-task-to-feature/` with `SKILL.md` inside |
