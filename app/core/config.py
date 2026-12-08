# Typed settings from env vars (set by ./run.sh from 1Password; .env is only a fallback), so config lives in one place.
import os
import re

from pydantic_settings import BaseSettings, SettingsConfigDict


def stripe_key_name(account: str) -> str:
    """Env var / 1Password field holding an account's key: "app-web" -> STRIPE_API_KEY_APP_WEB."""
    return "STRIPE_API_KEY_" + re.sub(r"[^A-Z0-9]", "_", account.upper())


class Settings(BaseSettings):
    """App settings. Each field can be set in .env or as an environment variable of the same name."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "Incident-Trawlers"
    api_v1_prefix: str = "/api/v1"
    anthropic_api_key: str = ""
    default_model: str = "claude-sonnet-5-5"
    recursion_limit: int = (
        20  # graph-level safety limit: each node visit counts as a step
    )
    tracelog_dir: str = (
        "tracelogs"  # one Markdown trace per run: <dir>/<workflow>/workflow<datetime>.md
    )
    log_dir: str = "logs"  # log files tino_log_investigator may read; its tools refuse paths outside it
    knowledge_dir: str = "knowledge"  # Markdown background notes for search_knowledge
    max_upload_mb: int = 50  # largest log the /tino page accepts; parsing streams, so memory grows with distinct WARN/ERROR messages, not file size
    log_formats_dir: str = "log_formats"  # log formats learned by tino_log_format (one JSON file each), read by the log tools
    log_level: str = "info"  # terminal logging: debug | info | warning | error
    langsmith_tracing: bool = False  # send every run to LangSmith
    langsmith_api_key: str = ""
    langsmith_endpoint: str = "https://eu.api.smith.langchain.com"  # EU region
    langsmith_project: str = (
        "incident-trawlers"  # prefix: each workflow traces to <prefix>-<workflow>
    )
    aws_profile: str = ""  # ~/.aws profile for boto3; blank = default credential chain
    cognito_pools: dict[str, str] = {}  # pool name -> pool ID, e.g. {"app": "eu-west-2_XXXX"} (JSON)
    stripe_accounts: dict[str, str] = {}  # Stripe account name -> acct_ ID, e.g. {"app-one": "acct_..."} (JSON)
    kibana_url: str = ""  # e.g. https://<kibana-host>; internal, so it lives in 1Password, not here
    kibana_api_key: str = ""  # read-only Elastic API key (feature_apm.read + read on the apm indices)
    kibana_basic_user: str = ""  # nginx/Kibana basic-auth login, used instead of the key when set (same header)
    kibana_basic_password: str = ""
    kibana_apm_environment: str = "prod"  # the only APM environment the tools read (zim-api etc. report as "prod")
    kibana_apm_services: list[str] = ["zim-api", "zim-provider-connector", "zim-timeseries"]  # (JSON)
    mixpanel_service_account_username: str = ""  # Consumer (read-only) service account on every project below
    mixpanel_service_account_secret: str = ""
    mixpanel_api_host: str = "https://eu.mixpanel.com"  # ZIM's projects are EU data residency
    # project name -> {"id", "workspace", "tz", "env" (environment property or null)}, e.g. {"app_one": {"id": 1, ...}} (JSON)
    mixpanel_projects: dict[str, dict] = {}
    # The local prod-testing Postgres (Docker, a weekly prod copy): loopback only, enforced in app/services/zim_db.py
    zim_db_host: str = "127.0.0.1"
    zim_db_port: int = 0  # 0 / blank: the "db" section of data/zim-config.json (local only) supplies them
    zim_db_name: str = ""
    zim_db_user: str = ""
    zim_db_password: str = ""  # blank = libpq's own PGPASSWORD / ~/.pgpass

    def stripe_api_key(self, account: str) -> str:
        """The read-only key for one Stripe account, from STRIPE_API_KEY_<ACCOUNT>; "" if not set.

        Each Stripe account needs its own key, and the names depend on STRIPE_ACCOUNTS, so they can't be fixed fields.
        This is the one place outside monitoring.py that reads os.environ (./run.sh puts the 1Password fields there).
        """
        return os.environ.get(stripe_key_name(account), "")


settings = Settings()
