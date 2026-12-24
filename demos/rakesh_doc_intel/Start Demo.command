#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
export PATH="$HOME/.local/bin:/opt/homebrew/bin:$PATH"
export LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false DOC_INTEL_REPORT_SUBDIR=false
exec uv run --frozen --inexact python -m demos.rakesh_doc_intel.server
