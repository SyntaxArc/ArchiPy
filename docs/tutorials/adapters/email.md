---
title: Email Adapter Tutorial
description: Practical examples for using the ArchiPy email adapter.
---

# Email Adapter Tutorial

Send a plain-text message to a test mailbox and check that your SMTP server accepted it.
You’ll need a development SMTP server and a sender address it permits.

## Installation

The SMTP adapter ships in the core package.

```bash
uv add archipy
```

## Configuration

Configure the email adapter via environment variables or an `EmailConfig` object.

### Environment Variables

Put these values in a local `.env` file and replace the example host and address.
For authenticated SMTP, supply both `EMAIL__USERNAME` and `EMAIL__PASSWORD` through the process environment.
Set `EMAIL__TLS__CA_FILE` only if you need a custom CA bundle.

```bash
EMAIL__SMTP_SERVER=smtp.example.com
EMAIL__SMTP_PORT=587
EMAIL__POOL__SIZE=5  # at least 1
EMAIL__FROM_ADDRESS=noreply@example.org  # defaults to USERNAME; set it when USERNAME is not an address
EMAIL__POOL__CONNECTION_TIMEOUT=30  # seconds, greater than 0
EMAIL__POOL__CONNECTION_REFRESH_SECONDS=300  # reconnect pooled connections idle longer than this
EMAIL__TLS__MODE=starttls  # starttls (default), implicit or none
# EMAIL__TLS__CA_FILE=/etc/ssl/smtp-ca.pem  # optional CA bundle that verifies the server
```

### Transport Security

`EMAIL__TLS__MODE` selects how the SMTP session is protected:

| Mode | Behavior |
|------|----------|
| `starttls` | Default. Requires the server to offer STARTTLS and the upgrade to succeed. |
| `implicit` | Opens a TLS connection from the start (SMTPS, usually port 465). |
| `none` | Allows unauthenticated SMTP in clear text. |

Both TLS modes verify the certificate and hostname using system CAs or the bundle specified by `EMAIL__TLS__CA_FILE`.
Set `USERNAME` and `PASSWORD` together. SMTP authentication requires either `starttls` or `implicit`.

`EMAIL__LOCAL_HOSTNAME` sets the name sent in `EHLO`, and `EMAIL__SOURCE_ADDRESS` with
`EMAIL__SOURCE_PORT` binds the local end of the connection.

### Direct Configuration

To configure a single adapter, pass `config` explicitly. This example uses a server that accepts
unauthenticated mail over STARTTLS.

```python
from archipy.adapters.email.adapters import EmailAdapter
from archipy.configs.config_template import EmailConfig

config = EmailConfig(
    SMTP_SERVER="smtp.example.com",
    SMTP_PORT=587,
    FROM_ADDRESS="noreply@example.org",
)
email_adapter = EmailAdapter(config=config)
```

## Basic Usage

### Initializing the Adapter

The default constructor reads `BaseConfig.global_config().EMAIL`. Register settings once before
creating the adapter. A configuration error here can indicate that only one credential was supplied.

### Sending Simple Emails

Save the following as `send_demo.py` and replace the recipient with your test mailbox.

```python
# send_demo.py
import logging

from archipy.adapters.email.adapters import EmailAdapter
from archipy.configs.base_config import BaseConfig
from archipy.models.errors import UnavailableError

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger(__name__)
BaseConfig.set_global(BaseConfig())
email_adapter = EmailAdapter()

try:
    email_adapter.send_email(
        to_email="recipient@example.com",
        subject="ArchiPy SMTP check",
        body="This message came from the email tutorial.",
    )
except UnavailableError:
    logger.error("SMTP send failed")
    raise
else:
    logger.info("SMTP server accepted the message")
```

Run `uv run python send_demo.py` once. Check the server log or test mailbox for `ArchiPy SMTP check`.
An SMTP acknowledgement does not guarantee inbox delivery. The next examples assume the same global setup.

### Sending Emails with CC and BCC

```python
import logging

from archipy.adapters.email.adapters import EmailAdapter
from archipy.models.errors import UnavailableError

# Configure logging
logger = logging.getLogger(__name__)

email_adapter = EmailAdapter()

# Single recipient or list for to_email, cc, and bcc
try:
    email_adapter.send_email(
        to_email=["primary@example.com"],
        subject="Important Notification",
        body="This message has CC and BCC recipients",
        cc=["cc1@example.com", "cc2@example.com"],
        bcc="bcc@example.com",
    )
except UnavailableError as e:
    logger.error(f"Failed to send email with CC/BCC: {e}")
    raise
else:
    logger.info("Email sent with CC and BCC recipients")
```

### Sending HTML Emails

```python
import logging

from archipy.adapters.email.adapters import EmailAdapter
from archipy.models.errors import UnavailableError

# Configure logging
logger = logging.getLogger(__name__)

email_adapter = EmailAdapter()

html_content = """
<html>
  <body>
    <h1>Welcome to ArchiPy!</h1>
    <p>This is an <strong>HTML</strong> email.</p>
  </body>
</html>
"""

try:
    email_adapter.send_email(
        to_email="user@example.com",
        subject="HTML Email",
        body=html_content,
        html=True,
    )
except UnavailableError as e:
    logger.error(f"Failed to send HTML email: {e}")
    raise
else:
    logger.info("HTML email sent successfully")
```

### Sending Emails with Attachments

Pass file paths as strings or `EmailAttachmentDTO` objects in the `attachments` list:

```python
import logging

from archipy.adapters.email.adapters import EmailAdapter
from archipy.models.errors import InvalidArgumentError, UnavailableError

# Configure logging
logger = logging.getLogger(__name__)

email_adapter = EmailAdapter()

try:
    email_adapter.send_email(
        to_email="user@example.com",
        subject="Email with Attachment",
        body="Please find the attached document.",
        attachments=["/path/to/document.pdf", "/path/to/image.png"],
    )
except InvalidArgumentError as e:
    logger.error(f"Invalid attachment: {e}")
    raise
except UnavailableError as e:
    logger.error(f"Failed to send email with attachments: {e}")
    raise
else:
    logger.info("Email with attachments sent successfully")
```

## Integration with FastAPI

Install `archipy[fastapi]`. Use a synchronous route for the blocking SMTP call.
Restrict who can call this endpoint and which recipients they can contact before exposing it.

```python
import logging

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, EmailStr

from archipy.adapters.email.adapters import EmailAdapter
from archipy.models.errors import InvalidArgumentError, UnavailableError

# Configure logging
logger = logging.getLogger(__name__)

app = FastAPI()
email_adapter = EmailAdapter()


class EmailRequest(BaseModel):
    to: list[EmailStr]
    subject: str
    body: str
    cc: list[EmailStr] | None = None
    bcc: list[EmailStr] | None = None


@app.post("/send-email")
def send_email(email_request: EmailRequest) -> dict[str, str]:
    """Send an email via API endpoint.

    Args:
        email_request: Email details including recipients, subject, and body.

    Returns:
        Status message.

    Raises:
        HTTPException: If sending fails.
    """
    try:
        email_adapter.send_email(
            to_email=email_request.to,
            subject=email_request.subject,
            body=email_request.body,
            cc=email_request.cc,
            bcc=email_request.bcc,
        )
    except InvalidArgumentError as e:
        logger.error(f"Invalid email request: {e}")
        raise HTTPException(status_code=400, detail="Invalid email parameters") from e
    except UnavailableError as e:
        logger.error(f"Failed to send email: {e}")
        raise HTTPException(status_code=500, detail="Failed to send email") from e
    else:
        logger.info(f"Email sent to {len(email_request.to)} recipient(s)")
        return {"message": "Email sent successfully"}
```

## Error Handling

```python
import logging

from archipy.adapters.email.adapters import EmailAdapter
from archipy.models.errors import ConfigurationError, InvalidArgumentError, UnavailableError

# Configure logging
logger = logging.getLogger(__name__)


def send_notification_email(recipient: str, subject: str, body: str) -> bool:
    """Send a notification email with comprehensive error handling.

    Args:
        recipient: Email address of the recipient.
        subject: Email subject line.
        body: Email body content.

    Returns:
        True if the email was sent successfully.

    Raises:
        ConfigurationError: If the email adapter cannot be initialised.
        InvalidArgumentError: If email parameters are invalid.
        UnavailableError: If the email service fails.
    """
    try:
        email_adapter = EmailAdapter()
    except ConfigurationError as e:
        logger.error(f"Email adapter configuration failed: {e}")
        raise

    try:
        email_adapter.send_email(
            to_email=recipient,
            subject=subject,
            body=body,
        )
    except InvalidArgumentError as e:
        logger.error(f"Invalid email parameters: {e}")
        raise
    except UnavailableError as e:
        logger.error(f"Failed to send email: {e}")
        raise
    else:
        logger.info(f"Notification email sent to {recipient}")
        return True
```

## Tracing

No OpenTelemetry instrumentor exists for `smtplib`, so the adapter creates its own span. With
`OTEL__IS_ENABLED=true` and `OTEL__TRACES_ENABLED=true`, every `send_email` call emits one
client span:

| Span         | Attribute                | Value                                                |
|--------------|--------------------------|------------------------------------------------------|
| `email.send` | `network.protocol.name`  | `smtp`                                               |
|              | `server.address`         | Configured SMTP host                                 |
|              | `server.port`            | Configured SMTP port                                 |
|              | `email.tls_mode`         | `starttls`, `implicit` or `none`, as negotiated with the server  |
|              | `email.recipient_count`  | Number of to, cc and bcc recipients                  |
|              | `email.attachment_count` | Number of attachments                                |

A failed send (unreachable server, rejected credentials) marks the span as an error and records the
`UnavailableError`. Credentials, addresses, subjects and bodies are never added to spans.

### Delivery Semantics

`MAX_RETRIES` is the number of send attempts. Delivery is at-least-once: if the connection drops after the
server received the message but before it confirmed, the retry can deliver a duplicate. Permanent (5xx)
rejections are not retried. A header that cannot be encoded (for example a subject with a line break) raises
`InvalidArgumentError`.

### URL Attachments

URL attachments accept `http` and `https` only, are downloaded with the `EMAIL__ATTACHMENTS__URL_TIMEOUT`
timeout, and stop once `EMAIL__ATTACHMENTS__MAX_SIZE` is exceeded. Set `EMAIL__ATTACHMENTS__URL_ALLOWED_HOSTS` when the
URL can come from user input, to avoid server-side request forgery.

## See Also

- [Error Handling](../error_handling.md) — Exception handling patterns with proper chaining
- [Configuration Management](../config_management.md) — Email configuration setup
- [BDD Testing](../testing_strategy.md) — Testing email operations
- BDD feature files — [`email_adapter.feature`](https://github.com/SyntaxArc/ArchiPy/blob/master/features/email_adapter.feature), [`email_adapter_apm.feature`](https://github.com/SyntaxArc/ArchiPy/blob/master/features/email_adapter_apm.feature)
- [API Reference](../../api_reference/adapters/email.md) — Full Email adapter API documentation
