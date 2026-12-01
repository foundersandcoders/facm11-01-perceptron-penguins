# Tool: look up background notes (e.g. how YARN or HDFS work) in the knowledge folder; one tool per file so tools are easy to find, add and reuse.
import json

from langchain_core.tools import tool

from app.services.knowledge import retrieve


@tool
def search_knowledge(query: str) -> str:
    """Search the background knowledge notes for sections matching query (e.g. a component or error name).
    This is general background, not evidence about this incident."""
    try:
        chunks = retrieve(query)
        if not chunks:
            return "No matching knowledge."
        return json.dumps(chunks, indent=2)

    except Exception as e:
        return f"Error: {type(e).__name__}: {e}"
