# Per-run PII vault: swaps emails, names, phones etc. for tokens like <EMAIL_1@gmail.com> so Claude, trace files and the API
# only see tokens; the real values live in memory for one run and are only sent to LangSmith (see Workflow.run).
import json
import re
from contextvars import ContextVar
from urllib.parse import quote

# JSON keys (any depth, any case) whose string value is personal, and the token kind it gets.
PII_FIELDS = {
    "email": "EMAIL",
    "phone_number": "PHONE",
    "phone": "PHONE",
    "given_name": "NAME",
    "family_name": "NAME",
    "middle_name": "NAME",
    "first_name": "NAME",
    "last_name": "NAME",
    "nickname": "NAME",
    "address": "ADDRESS",
    "birthdate": "BIRTHDATE",
    "inviter_name": "NAME",  # mixpanel_top_inviters
    "inviter_email": "EMAIL",
    "$email": "EMAIL",  # Mixpanel profile fields
    "$name": "NAME",
    "distinct_id": "ID",  # Mixpanel user and device ids
    "$distinct_id": "ID",
    "$device_id": "ID",
    "$user_id": "ID",
    "$city": "ADDRESS",
    "uuid": "ID",  # zim-api DB: Users.uuid (Cognito sub) and Stripe customer ids
    "stripeid": "ID",
    "stripe_id": "ID",
}
# A plain "name" key is only a person's name when the same object also has one of these keys (a Cognito attributes dict
# has sub and email); otherwise it's e.g. an APM route name or a Mixpanel project name, which must stay readable.
PERSON_KEYS = {"email", "phone_number", "phone", "given_name", "family_name", "sub", "username", "first_name", "last_name",
               "customer_id"}

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"\+\d[\d ().-]{6,}\d")  # needs a leading +, so amounts, timestamps and ids don't match
PHONE_MIN_DIGITS = 8
TOKEN_RE = re.compile(r"<(?:EMAIL|NAME|PHONE|ADDRESS|BIRTHDATE|ID)_\d+(?:@[^<>\s\"']+)?>")
MIN_VALUE_LENGTH = 2  # shorter values would replace too much text


class PiiVault:
    """Token <-> value for one run. In memory only; thrown away when the run ends."""

    def __init__(self):
        self.tokens: dict[str, str] = {}  # normalised value -> token
        self.values: dict[str, str] = {}  # token -> real value
        self.counts: dict[str, int] = {}  # kind -> last number used
        self._pattern: re.Pattern | None = None  # every known value, rebuilt when a value is added

    def token_for(self, value: str, kind: str) -> str:
        """The token for value, made on first sight. Emails are matched case-insensitively."""
        key = value.lower() if kind == "EMAIL" else value
        if key in self.tokens:
            return self.tokens[key]
        self.counts[kind] = self.counts.get(kind, 0) + 1
        n = self.counts[kind]
        token = f"<EMAIL_{n}@{value.split('@', 1)[1].lower()}>" if kind == "EMAIL" else f"<{kind}_{n}>"
        self.tokens[key] = token
        self.values[token] = value
        self._pattern = None
        return token

    def remember(self, value, kind: str) -> None:
        """Register a value found by a field name or detector, so every later copy of it is replaced."""
        if not isinstance(value, str):
            return
        value = value.strip()
        if len(value) < MIN_VALUE_LENGTH or TOKEN_RE.fullmatch(value):
            return
        if kind == "EMAIL" and "@" not in value:
            return
        self.token_for(value, kind)

    def tokenise(self, obj):
        """Replace personal values in a string, dict or list (tool output, prompt, log line). Other types pass through."""
        self._learn(obj)
        return self._replace(obj)

    def detokenise(self, obj):
        """Swap tokens back to real values in a string, dict or list (tool args, the final answer). Unknown tokens stay."""
        if isinstance(obj, str):
            return TOKEN_RE.sub(lambda m: self.values.get(m.group(0), m.group(0)), obj)
        if isinstance(obj, dict):
            return {k: self.detokenise(v) for k, v in obj.items()}
        if isinstance(obj, list | tuple):
            return type(obj)(self.detokenise(v) for v in obj)
        return obj

    def token_map(self) -> dict[str, str]:
        """token -> real value, for the LangSmith parent run only."""
        return dict(self.values)

    # Finding values

    def _learn(self, obj) -> None:
        if isinstance(obj, str):
            parsed = _parse_json(obj)
            if parsed is not None:
                self._learn_fields(parsed)
            for m in EMAIL_RE.finditer(obj):
                self.remember(m.group(0), "EMAIL")
            for m in PHONE_RE.finditer(obj):
                if sum(c.isdigit() for c in m.group(0)) >= PHONE_MIN_DIGITS:
                    self.remember(m.group(0), "PHONE")
        elif isinstance(obj, dict | list | tuple):
            self._learn_fields(obj)
            for v in obj.values() if isinstance(obj, dict) else obj:
                if isinstance(v, str):
                    self._learn(v)

    def _learn_fields(self, obj) -> None:
        """Values of PII_FIELDS keys at any depth (and "name" next to a person key)."""
        if isinstance(obj, dict):
            keys = {str(k).lower() for k in obj}
            for k, v in obj.items():
                key = str(k).lower()
                if key in PII_FIELDS:
                    self.remember(v, PII_FIELDS[key])
                elif key == "name" and keys & PERSON_KEYS:
                    self.remember(v, "NAME")
                else:
                    self._learn_fields(v)
        elif isinstance(obj, list | tuple):
            for v in obj:
                self._learn_fields(v)

    # Replacing values

    def _replace(self, obj):
        if isinstance(obj, str):
            pattern, lookup = self._compiled()
            return pattern.sub(lambda m: lookup[m.group(0).lower()], obj) if pattern else obj
        if isinstance(obj, dict):
            return {k: self._replace(v) for k, v in obj.items()}
        if isinstance(obj, list | tuple):
            return type(obj)(self._replace(v) for v in obj)
        return obj

    def _compiled(self) -> tuple[re.Pattern | None, dict[str, str]]:
        """One regex for every known value in every form it may appear in: raw, URL-encoded and JSON-escaped."""
        lookup: dict[str, str] = {}
        for token, value in self.values.items():
            for form in (value, quote(value, safe=""), quote(value), json.dumps(value)[1:-1]):
                lookup.setdefault(form.lower(), token)
        if not lookup:
            return None, lookup
        if self._pattern is None:
            alternatives = "|".join(re.escape(f) for f in sorted(lookup, key=len, reverse=True))  # longest first
            # not inside a longer word, so a short name doesn't eat part of another word
            self._pattern = re.compile(rf"(?<![\w]){'(?:' + alternatives + ')'}(?![\w])", re.I)
        return self._pattern, lookup


def _parse_json(text: str):
    text = text.strip()
    if not text or text[0] not in "{[":
        return None
    try:
        return json.loads(text)
    except ValueError:
        return None


# The vault of the run happening right now. Set by Workflow.run(); tools run in copies of the same context.
current_vault: ContextVar[PiiVault | None] = ContextVar("current_vault", default=None)


def tokenise_text(text: str) -> str:
    """Tokenise with the current run's vault (for log lines and trace files); unchanged outside a run."""
    vault = current_vault.get()
    return vault.tokenise(text) if vault and isinstance(text, str) else text
