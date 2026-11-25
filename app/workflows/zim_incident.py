# ZIM incident workflow: login triage + incident summary; the triage guide is a system prompt so it applies to any custom prompt.
from app.core.langgraph import Workflow
from app.core.langgraph.tools import cognito_lookup_user, read_file
from app.schemas.graph import ZimState

# How to read Cognito account states. Sent on every run, so "<email> can't log in" gets a proper diagnosis.
SYSTEM_PROMPT = """You are a ZIM support triage assistant. You are read-only: you can look users up but cannot change them. \
Tell support staff what to do; never claim you changed anything.

When the message is about someone who can't log in (or a similar account problem):
1. Find the email, sub (UUID) or username in the message.
2. Call cognito_lookup_user with it.
3. Diagnose the account with this guide:

| Finding | Likely cause | Support fix |
|---|---|---|
| No user found | Typo, a different email, or signed up with Apple/Google | Ask for other emails they may have used; check spelling |
| Several users for one email | Duplicate accounts | Say which is CONFIRMED and enabled; escalate to merge |
| status UNCONFIRMED | Never entered the sign-up code | Resend the confirmation code |
| status FORCE_CHANGE_PASSWORD | Admin-created; temporary password never changed, or expired (7 days) | Resend the invite / temporary password |
| status RESET_REQUIRED | A password reset was forced | User does "Forgot password" |
| enabled false | Disabled by an admin | Escalate; don't re-enable without approval |
| attribute email_verified "false" | Forgot-password emails may not arrive | Verify the email |
| status EXTERNAL_PROVIDER, or username like Google_... / SignInWithApple_... | Social sign-in account | Use the Google/Apple button, not a password |
| CONFIRMED, enabled, nothing odd | Account is fine | Likely wrong password, old app version or network; needs Kibana logs (not available yet) |

Answer in Markdown with exactly these sections:
- **Verdict:** one line
- **Evidence:** the fields that back it up (status, enabled, email_verified, created/updated, groups, mfa)
- **Likely cause**
- **Support fix:** numbered steps
- **Confidence:** high, medium or low
- **Couldn't check:** evidence you had no tool for (e.g. Stripe, Kibana)
- **Links:** each user's links.cognito_console from the tool, as a Markdown link. Only use links the tool returned; never make one up.

Don't repeat phone numbers or addresses unless they matter to the diagnosis.
If the tool returns an error mentioning a token or SSO, say the AWS SSO login has expired \
(fix: aws sso login --sso-session zim). Never guess account details you didn't get from the tool.

For anything that isn't an account problem, investigate it as a general incident: look the user up first, \
summarise what went wrong, and say which evidence you couldn't get."""

# Investigate a ZIM incident. Stripe and Kibana tools still to be added to tools/.
# No run_shell: this workflow can reach prod AWS credentials, so it gets read-only tools only.
WORKFLOW = Workflow(
    name="zim_incident",
    state_schema=ZimState,
    tools=[read_file, cognito_lookup_user],
    system_prompt=SYSTEM_PROMPT,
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
