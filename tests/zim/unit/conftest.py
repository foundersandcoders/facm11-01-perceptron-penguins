# Shared unit-test fixtures: the fake Kibana (kibana_setup) for the apm_* folders and the fake Mixpanel (mixpanel_setup) for the mixpanel_* folders.
from tests.zim.unit.apm_fakes import kibana_setup  # noqa: F401  (registers the fixture for all unit tests)
from tests.zim.unit.mixpanel_fakes import mixpanel_setup  # noqa: F401  (registers the fixture for all unit tests)
