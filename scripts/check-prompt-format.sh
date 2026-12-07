#!/usr/bin/env bash
# Tool versions come from flake.lock. Start with the new Phase 1 modules.
set -euo pipefail
cpp=(src/agentprompt.cpp src/agentprompt.h tests/tst_prompt.cpp)
style='{BasedOnStyle: LLVM, IndentWidth: 4, ColumnLimit: 110}'
clang-format --dry-run --Werror --style="$style" "${cpp[@]}"
ruff check --isolated --no-cache scripts/benchmark-prompt-workflows.py
ruff format --isolated --no-cache --check scripts/benchmark-prompt-workflows.py
