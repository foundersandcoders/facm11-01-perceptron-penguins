# Shared unit-test fixtures: the fake Kibana (kibana_setup) used by every apm_* tool folder and kibana_apm/.
from tests.zim.unit.apm_fakes import kibana_setup  # noqa: F401  (registers the fixture for all unit tests)
