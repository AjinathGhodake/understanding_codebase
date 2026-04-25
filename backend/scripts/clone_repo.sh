#!/usr/bin/env bash
# Clone a sparse, shallow slice of LangChain into ./data/ for RAG indexing.
#
# LangChain's full monorepo is ~500 MB. We only need the three source
# packages the dependency-graph demo points at, which is ~4 MB on disk.
#
# Usage:
#   ./scripts/clone_repo.sh                    # defaults to ./data/langchain
#   ./scripts/clone_repo.sh /abs/path/to/dir   # custom target
#
# After cloning, point the indexer at the package root:
#   export TARGET_REPO_PATH="$(pwd)/data/langchain/libs/core/langchain_core"
#   uv run codebase-rag index --reset
set -euo pipefail

TARGET_DIR="${1:-./data/langchain}"
REPO_URL="https://github.com/langchain-ai/langchain.git"
SPARSE_PATHS=(
  "libs/core/langchain_core"
  "libs/langchain"
  "libs/text-splitters"
)

if [[ -d "$TARGET_DIR/.git" ]]; then
  echo "Repo already exists at $TARGET_DIR. Refreshing."
  git -C "$TARGET_DIR" fetch --depth 1 origin
  # Re-apply sparse-checkout in case the path list changed.
  git -C "$TARGET_DIR" sparse-checkout set "${SPARSE_PATHS[@]}"
  git -C "$TARGET_DIR" reset --hard origin/HEAD
else
  echo "Cloning LangChain (sparse + shallow) into $TARGET_DIR"
  git clone \
    --depth 1 \
    --filter=blob:none \
    --sparse \
    "$REPO_URL" \
    "$TARGET_DIR"
  git -C "$TARGET_DIR" sparse-checkout set "${SPARSE_PATHS[@]}"
fi

echo ""
echo "Disk usage:"
du -sh "$TARGET_DIR" 2>/dev/null || true

echo ""
echo "Sparse-checked-out subpackages (what the indexer will see):"
for p in "${SPARSE_PATHS[@]}"; do
  if [[ -d "$TARGET_DIR/$p" ]]; then
    n=$(find "$TARGET_DIR/$p" -type f -name "*.py" | wc -l | tr -d ' ')
    echo "  $p  ($n .py files)"
  fi
done

echo ""
# Resolve to an absolute path for the hint (works whether the user passed
# a relative or absolute TARGET_DIR).
ABS_TARGET="$(cd "$TARGET_DIR" && pwd)"
echo "Next step — point the indexer at langchain_core:"
echo "  export TARGET_REPO_PATH=\"$ABS_TARGET/libs/core/langchain_core\""
echo "  uv run codebase-rag index --reset"
