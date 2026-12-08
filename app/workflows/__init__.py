# Registry of every workflow by name, so the API can list and run them without knowing each one.
from . import default, rakesh_doc_intel, tino_log_format, tino_log_investigator, zim_incident, zim_insights

# Every workflow the API can run, by name. Add new ones here.
WORKFLOWS = {w.name: w for w in [default.WORKFLOW, zim_incident.WORKFLOW, zim_insights.WORKFLOW,
                                    rakesh_doc_intel.WORKFLOW, tino_log_investigator.WORKFLOW,
                                    tino_log_format.WORKFLOW]}
