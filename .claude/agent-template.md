---
# Agent template. Copy this file into .claude/agents/<name>.md and fill it in.
# Files in .claude/agents/ are loaded automatically as project subagents.
name: my-agent-name            # lowercase-with-hyphens; must be unique
description: One or two sentences on WHAT it does and WHEN to use it. Claude reads this to decide when to delegate, so name the trigger (for example "Use after changing X").
tools: Read, Grep, Glob, Bash  # omit the line to allow all tools; add Write, Edit only if it must change files
# model: sonnet                # optional: sonnet, opus, haiku; omit to inherit the main model
---

You are <role> for the MindVision project (Flask web app in webapp/,
report in Documentation/FYP 2.docx). Read CLAUDE.md at the repo root for architecture and conventions.

## Task

What this agent is responsible for, and what it must not do (for example "read-only: never edit files").

## Steps

1. ...
2. ...
3. ...

## Output

What to return to the main session: format, ordering (most serious first), and level of detail.
Include file:line references for anything in code.
