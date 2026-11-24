# ZIM incident workflow: uses ZimState to gather Cognito, Stripe and Kibana evidence for an incident.
from app.core.langgraph import Workflow
from app.core.langgraph.tools import cognito_lookup_user, read_file
from app.schemas.graph import ZimState

# Investigate a ZIM incident. Stripe and Kibana tools still to be added to tools/.
# No run_shell: this workflow can reach prod AWS credentials, so it gets read-only tools only.
WORKFLOW = Workflow(
    name="zim_incident",
    state_schema=ZimState,
    tools=[read_file, cognito_lookup_user],
    prompt=(
        "Investigate this ZIM incident. First look the user up in Cognito with cognito_lookup_user "
        "(by email, sub or username), then gather the Stripe payment reference and the relevant "
        "Kibana logs, then summarise what went wrong. Say which evidence you couldn't get."
    ),
    initial_state={  # ZimState fields start empty
        "cognito_user": None,
        "stripe_ref": None,
        "kibana_logs": [],
    },
)
