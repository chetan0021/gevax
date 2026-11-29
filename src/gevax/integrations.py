"""Backend-only adapters for external providers."""

from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass

import httpx

logger = logging.getLogger("gevax.integrations")


class IntegrationFailure(Exception):
    def __init__(self, code: str, message: str, status_code: int | None = None):
        self.code = code
        self.message = message
        self.status_code = status_code
        super().__init__(message)


def slack_fingerprint(webhook_url: str) -> str:
    return hashlib.sha256(webhook_url.encode()).hexdigest()


def valid_slack_webhook(url: str) -> bool:
    parsed = httpx.URL(url)
    return (
        parsed.scheme == "https"
        and parsed.host in {"hooks.slack.com", "hooks.slack-gov.com"}
        and parsed.path.startswith("/services/")
        and not parsed.query
        and not parsed.fragment
        and not parsed.username
        and not parsed.password
    )


@dataclass(frozen=True)
class SlackResult:
    status_code: int
    duration_ms: int


def send_slack_message(webhook_url: str, message: str, timeout_seconds: int) -> SlackResult:
    if not valid_slack_webhook(webhook_url):
        raise IntegrationFailure("invalid_configuration", "Slack webhook configuration is invalid")
    start = time.monotonic()
    try:
        # No redirects or automatic retries: delivery can succeed even if the response is lost.
        response = httpx.post(
            webhook_url,
            json={"text": message},
            timeout=timeout_seconds,
            follow_redirects=False,
        )
    except httpx.TimeoutException:
        raise IntegrationFailure("timeout", "Slack did not respond before the timeout") from None
    except httpx.RequestError:
        raise IntegrationFailure("network_error", "Could not reach Slack") from None
    elapsed = int((time.monotonic() - start) * 1000)
    logger.info(
        "integration_request provider=slack status=%s duration_ms=%s", response.status_code, elapsed
    )
    if response.status_code == 429:
        raise IntegrationFailure(
            "rate_limited", "Slack rate limit reached; wait before trying again", 429
        )
    if response.status_code != 200 or response.text.strip() != "ok":
        raise IntegrationFailure(
            "provider_error", "Slack rejected the message", response.status_code
        )
    return SlackResult(response.status_code, elapsed)
