# Tool: what the ZIM database's tables, columns and statuses mean, found by meaning from the local catalogue
# (app/services/zim_db_semantic.py); makes no DB calls. Unit tests: tests/zim/unit/db_tool/.
import json

from langchain_core.tools import tool

from app.services import zim_db_semantic as sem


@tool
def db_schema_lookup(question: str) -> str:
    """What ZIM's database tables mean and how to query them, searched by meaning. Use it before db_query. question is
    plain English ("plans sold last month by app", "user paid but no eSIM", "referrals") or a table name. Returns JSON:
    the rules every query must follow (quoting, default exclusions, UK days, app per user), verified example SQL for the
    closest business metrics, and the matching tables with column and status meanings."""
    try:
        return json.dumps(sem.search(question), indent=1)
    except (sem.CatalogueError, sem.EmbeddingsUnavailableError, ValueError) as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error: {type(e).__name__}: {e}"
