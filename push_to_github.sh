#!/usr/bin/env bash
# One-shot script to initialize the codebase-rag repo and push it to GitHub.
#
# Usage:
#   cd "/Users/aj/Engineering_manager/talk_preparation/AI Powered Codebase Understanding/AI Powered codebase Understanding/codebase-rag"
#   bash push_to_github.sh
#
# Requirements:
#   - Your SSH key for the `personal.github.com` host alias is set up
#     (your URL is git@personal.github.com:AjinathGhodake/understanding_codebase.git)
#   - The empty repo already exists on GitHub.
#
# What it does:
#   1. Wipes any partial .git left over from a previous attempt.
#   2. git init -b main, sets your name/email.
#   3. Stages everything (respecting .gitignore — data/, .venv, node_modules
#      are NOT committed).
#   4. Sanity-checks that nothing huge slipped in.
#   5. Initial commit.
#   6. Adds the remote and pushes.

set -euo pipefail

REMOTE_URL="git@personal.github.com:AjinathGhodake/understanding_codebase.git"
GIT_USER_NAME="Ajinath Ghodake"
GIT_USER_EMAIL="ajinath.ghodake@coditas.com"

echo "==> Working in: $(pwd)"

# 1. Clean any partial git state.
if [[ -d .git ]]; then
  echo "==> Removing existing .git directory"
  rm -rf .git
fi

# 2. Init.
git init -b main
git config user.name  "$GIT_USER_NAME"
git config user.email "$GIT_USER_EMAIL"

# 3. Stage everything (gitignore handles the heavy stuff).
git add -A

# 4. Sanity-check: no data/, .venv, node_modules, *.sqlite3, microservices-demo
#    files should be staged. If something leaked in, abort before committing.
LEAKED=$(git ls-files | grep -E '(^|/)(data|\.venv|node_modules|microservices-demo|chroma|chroma-ms|langchain-ai_langchain|GoogleCloudPlatform_microservices-demo)/' || true)
if [[ -n "$LEAKED" ]]; then
  echo ""
  echo "!! ABORT: the following paths leaked past .gitignore:"
  echo "$LEAKED"
  echo ""
  echo "Fix .gitignore (or the path) and re-run."
  exit 1
fi

# Also abort if the staged tree is suspiciously large.
STAGED_BYTES=$(git ls-files -z | xargs -0 -I {} stat -f%z "{}" 2>/dev/null | awk '{s+=$1} END {print s+0}')
STAGED_MB=$(( STAGED_BYTES / 1024 / 1024 ))
echo "==> Staged size: ~${STAGED_MB} MB across $(git ls-files | wc -l | tr -d ' ') files"
if (( STAGED_MB > 50 )); then
  echo "!! ABORT: staged size > 50 MB — likely a large file leaked. Inspect with 'git ls-files | xargs -I{} du -h {} | sort -h | tail -20'"
  exit 1
fi

# 5. Commit.
git commit -m "Initial commit: AgentCamp Pune 2026 — AST + RAG codebase understanding

Reference implementation for the AgentCamp 2026 talk
'AI-Powered Codebase Understanding: AST + LLM for Service Dependency Mapping'.

Backend (FastAPI + Typer CLI, uv-managed):
  - Multi-language AST parsing (Python ast + tree-sitter for Go/Java/JS/TS/C#)
  - Symbol-level chunking
  - Three provider modes: stub | local (bge-small + Ollama) | bedrock (Titan v2 + Claude 3.5 Sonnet)
  - ChromaDB vector store
  - NetworkX dependency graph (import-resolved + runtime gRPC edges)
  - RAG query engine with grounded answers + source references

Frontend (Vite + React + TypeScript):
  - Natural-language query UI with sources
  - React Flow service dependency graph (fan-in sizing, animated cycle edges)
  - AST explorer

Talk: AgentCamp Pune 2026, 25 April 2026."

# 6. Remote + push.
git remote add origin "$REMOTE_URL"
echo "==> Remote: $(git remote get-url origin)"
echo "==> Pushing to main..."
git push -u origin main

echo ""
echo "✓ Done. Repo is live at:"
echo "  https://github.com/AjinathGhodake/understanding_codebase"
