#!/usr/bin/env bash
# Open, update or close the single feed alert issue.
# Usage: alert.sh <check exit code> <report file>
# Needs GH_TOKEN with issues:write, GH_REPO and RUN_URL.
set -euo pipefail

status=$1
report=$2
title="HECM index feed needs attention"

# --app limits this to issues the workflow opened, so nobody can hijack the alert by reusing the title.
number=$(gh issue list --state open --app github-actions --limit 100 --json number,title \
  --jq "[.[] | select(.title == \"$title\")][0].number // empty")

body=$(mktemp)
trap 'rm -f "$body"' EXIT
{
  cat "$report"
  printf '\n[Check run](%s). See "When an alert opens" in the README.\n' "$RUN_URL"
} > "$body"

if [ "$status" -ne 0 ]; then
  if [ -n "$number" ]; then
    gh issue comment "$number" --body-file "$body"
  else
    gh issue create --title "$title" --body-file "$body"
  fi
elif [ -n "$number" ]; then
  gh issue comment "$number" --body-file "$body"
  gh issue close "$number" --reason completed
fi
