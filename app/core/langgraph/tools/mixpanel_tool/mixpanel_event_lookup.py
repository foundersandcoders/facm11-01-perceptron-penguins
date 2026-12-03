# Tool: what ZIM's Mixpanel events mean, found by meaning (embeddings) from the local catalogue; makes no Mixpanel queries.
# If you change this file, also check app/services/mixpanel_semantic.py. Unit tests: tests/zim/unit/mixpanel_event_lookup/; integration: tests/zim/integration/mixpanel_event_lookup/.
import json

from langchain_core.tools import tool

from app.services import mixpanel_semantic as ms


@tool
def mixpanel_event_lookup(question: str, project: str | None = None, limit: int = 6) -> str:
    """What ZIM's Mixpanel events mean and their exact names, searched by meaning. Use it at any step: before reading or
    counting events, to understand what a flow records (login, purchase, cancel, eSIM install, promo, referral, B2B), or
    to learn what a missing event does or doesn't prove. question is plain English ("customer charged but no eSIM",
    "can't cancel subscription") or an event name. project optionally narrows to zim_app, sbb_app, zim_b2b,
    softbank_webapp or akwaabasim. Returns JSON: matching events (kind, meaning, whether it fires before/after the backend
    call, related backend route, properties, caveats) plus context notes. Makes no Mixpanel queries."""
    try:
        return json.dumps(ms.search(question, project, limit), indent=1)
    except (ms.CatalogueError, ms.EmbeddingsUnavailableError, ValueError) as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error: {type(e).__name__}: {e}"
