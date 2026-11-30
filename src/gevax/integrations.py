"""Backend-only adapters for external providers."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from dataclasses import dataclass
from urllib.parse import quote, urlparse

import httpx

logger = logging.getLogger("gevax.integrations")


class IntegrationFailure(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        status_code: int | None = None,
        *,
        outcome_uncertain: bool = False,
    ):
        self.code = code
        self.message = message
        self.status_code = status_code
        self.outcome_uncertain = outcome_uncertain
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
        raise IntegrationFailure(
            "timeout",
            "Slack did not respond before the timeout",
            outcome_uncertain=True,
        ) from None
    except httpx.RequestError:
        raise IntegrationFailure(
            "network_error", "Could not reach Slack", outcome_uncertain=True
        ) from None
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
            "provider_error",
            "Slack rejected the message",
            response.status_code,
            outcome_uncertain=response.status_code >= 500,
        )
    return SlackResult(response.status_code, elapsed)


@dataclass(frozen=True)
class ProviderResult:
    status_code: int
    duration_ms: int
    data: dict


def secret_fingerprint(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def valid_telegram_token(token: str) -> bool:
    return bool(re.fullmatch(r"\d{5,}:[A-Za-z0-9_-]{20,}", token))


def valid_github_repository(repository: str) -> bool:
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}", repository):
        return False
    return all(part not in {".", ".."} for part in repository.split("/"))


def valid_discord_webhook(url: str) -> bool:
    parsed = urlparse(url)
    return (
        parsed.scheme == "https"
        and parsed.hostname == "discord.com"
        and re.fullmatch(r"/api/webhooks/\d+/[A-Za-z0-9._-]+", parsed.path) is not None
        and not parsed.username
        and not parsed.password
        and not parsed.fragment
    )


def _provider_request(
    provider: str,
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    json_body: dict | None = None,
    timeout_seconds: int = 8,
    uncertain_on_transport: bool = False,
) -> ProviderResult:
    started = time.monotonic()
    try:
        response = httpx.request(
            method,
            url,
            headers=headers,
            json=json_body,
            timeout=timeout_seconds,
            follow_redirects=False,
        )
    except httpx.TimeoutException:
        raise IntegrationFailure(
            "timeout",
            f"{provider} did not respond before the timeout",
            outcome_uncertain=uncertain_on_transport,
        ) from None
    except httpx.RequestError:
        raise IntegrationFailure(
            "network_error",
            f"Could not reach {provider}",
            outcome_uncertain=uncertain_on_transport,
        ) from None
    elapsed = int((time.monotonic() - started) * 1000)
    logger.info(
        "integration_request provider=%s status=%s duration_ms=%s",
        provider,
        response.status_code,
        elapsed,
    )
    if response.status_code == 429:
        raise IntegrationFailure("rate_limited", f"{provider} rate limit reached", 429)
    if not 200 <= response.status_code < 300:
        code = "invalid_credentials" if response.status_code in {401, 403} else "provider_error"
        raise IntegrationFailure(
            code,
            f"{provider} rejected the request",
            response.status_code,
            outcome_uncertain=uncertain_on_transport and response.status_code >= 500,
        )
    try:
        data = response.json() if response.content else {}
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        raise IntegrationFailure("invalid_response", f"{provider} returned an invalid response")
    return ProviderResult(response.status_code, elapsed, data)


def test_telegram(token: str, timeout_seconds: int = 8) -> ProviderResult:
    if not valid_telegram_token(token):
        raise IntegrationFailure("invalid_configuration", "Telegram bot token is invalid")
    result = _provider_request(
        "telegram", "GET", f"https://api.telegram.org/bot{token}/getMe", timeout_seconds=timeout_seconds
    )
    if result.data.get("ok") is not True or not isinstance(result.data.get("result"), dict):
        raise IntegrationFailure("invalid_response", "Telegram returned an invalid bot identity")
    return result


def send_telegram_message(token: str, chat_id: str, text: str, timeout_seconds: int = 8) -> ProviderResult:
    if not valid_telegram_token(token):
        raise IntegrationFailure("invalid_configuration", "Telegram bot token is invalid")
    result = _provider_request(
        "telegram",
        "POST",
        f"https://api.telegram.org/bot{token}/sendMessage",
        json_body={"chat_id": chat_id, "text": text},
        timeout_seconds=timeout_seconds,
        uncertain_on_transport=True,
    )
    if result.data.get("ok") is not True or not isinstance(result.data.get("result"), dict):
        raise IntegrationFailure(
            "invalid_response", "Telegram returned an invalid send result", outcome_uncertain=True
        )
    return result


def test_github(token: str, repository: str, timeout_seconds: int = 8) -> ProviderResult:
    if not token or not valid_github_repository(repository):
        raise IntegrationFailure("invalid_configuration", "GitHub token or repository is invalid")
    result = _provider_request(
        "github",
        "GET",
        f"https://api.github.com/repos/{repository}",
        headers={"Accept": "application/vnd.github+json", "Authorization": f"Bearer {token}", "X-GitHub-Api-Version": "2026-03-10"},
        timeout_seconds=timeout_seconds,
    )
    full_name = result.data.get("full_name")
    if not isinstance(full_name, str) or full_name.lower() != repository.lower():
        raise IntegrationFailure("invalid_response", "GitHub returned a different repository")
    return result


def create_github_issue(
    token: str, repository: str, title: str, body: str, marker: str, timeout_seconds: int = 10
) -> ProviderResult:
    if not token or not valid_github_repository(repository):
        raise IntegrationFailure("invalid_configuration", "GitHub token or repository is invalid")
    result = _provider_request(
        "github",
        "POST",
        f"https://api.github.com/repos/{repository}/issues",
        headers={"Accept": "application/vnd.github+json", "Authorization": f"Bearer {token}", "X-GitHub-Api-Version": "2026-03-10"},
        json_body={"title": title, "body": f"{body}\n\n<!-- gevax-execution:{marker} -->"},
        timeout_seconds=timeout_seconds,
        uncertain_on_transport=True,
    )
    if not isinstance(result.data.get("number"), int) or not isinstance(result.data.get("html_url"), str):
        raise IntegrationFailure(
            "invalid_response", "GitHub returned an invalid issue result", outcome_uncertain=True
        )
    return result


def test_discord(webhook_url: str, timeout_seconds: int = 8) -> ProviderResult:
    if not valid_discord_webhook(webhook_url):
        raise IntegrationFailure("invalid_configuration", "Discord webhook URL is invalid")
    result = _provider_request("discord", "GET", webhook_url, timeout_seconds=timeout_seconds)
    if not result.data.get("id"):
        raise IntegrationFailure("invalid_response", "Discord returned an invalid webhook identity")
    return result


def send_discord_message(webhook_url: str, text: str, timeout_seconds: int = 8) -> ProviderResult:
    if not valid_discord_webhook(webhook_url):
        raise IntegrationFailure("invalid_configuration", "Discord webhook URL is invalid")
    separator = "&" if "?" in webhook_url else "?"
    result = _provider_request(
        "discord",
        "POST",
        f"{webhook_url}{separator}wait=true",
        json_body={"content": text},
        timeout_seconds=timeout_seconds,
        uncertain_on_transport=True,
    )
    if not result.data.get("id"):
        raise IntegrationFailure(
            "invalid_response", "Discord returned an invalid message result", outcome_uncertain=True
        )
    return result


def test_notion(token: str, timeout_seconds: int = 8) -> ProviderResult:
    if not token:
        raise IntegrationFailure("invalid_configuration", "Notion token is not configured")
    result = _provider_request(
        "notion",
        "GET",
        "https://api.notion.com/v1/users/me",
        headers={"Authorization": f"Bearer {token}", "Notion-Version": "2026-03-11"},
        timeout_seconds=timeout_seconds,
    )
    if not result.data.get("id"):
        raise IntegrationFailure("invalid_response", "Notion returned an invalid integration identity")
    return result


def create_notion_page(
    token: str, parent_page_id: str, title: str, body: str, timeout_seconds: int = 10
) -> ProviderResult:
    if not token or not re.fullmatch(r"[0-9a-fA-F-]{32,36}", parent_page_id):
        raise IntegrationFailure("invalid_configuration", "Notion token or parent page ID is invalid")
    result = _provider_request(
        "notion",
        "POST",
        "https://api.notion.com/v1/pages",
        headers={"Authorization": f"Bearer {token}", "Notion-Version": "2026-03-11"},
        json_body={
            "parent": {"type": "page_id", "page_id": parent_page_id},
            "properties": {"title": {"title": [{"text": {"content": title}}]}},
            "children": [
                {"object": "block", "type": "paragraph", "paragraph": {"rich_text": [{"type": "text", "text": {"content": body[:2000]}}]}}
            ],
        },
        timeout_seconds=timeout_seconds,
        uncertain_on_transport=True,
    )
    if not isinstance(result.data.get("id"), str):
        raise IntegrationFailure(
            "invalid_response", "Notion returned an invalid page result", outcome_uncertain=True
        )
    return result


def _google_sheets_access_token(service_account_json: str) -> str:
    try:
        from google.auth.exceptions import GoogleAuthError, TransportError
        from google.auth.transport.requests import Request
        from google.oauth2 import service_account
    except ImportError:
        raise IntegrationFailure("dependency_missing", "Install google-auth to use Google Sheets") from None
    try:
        info = json.loads(service_account_json)
        credentials = service_account.Credentials.from_service_account_info(
            info,
            scopes=["https://www.googleapis.com/auth/spreadsheets"],
        )
        credentials.refresh(Request())
    except TransportError:
        raise IntegrationFailure("network_error", "Could not reach Google authorization service") from None
    except (GoogleAuthError, KeyError, TypeError, ValueError):
        raise IntegrationFailure(
            "invalid_credentials", "Google Sheets service-account credentials could not be used"
        ) from None
    if not credentials.token:
        raise IntegrationFailure("invalid_credentials", "Google did not issue a Sheets access token")
    return credentials.token


def test_google_sheets(
    service_account_json: str, spreadsheet_id: str, timeout_seconds: int = 10
) -> ProviderResult:
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,200}", spreadsheet_id):
        raise IntegrationFailure("invalid_configuration", "Google spreadsheet ID is invalid")
    token = _google_sheets_access_token(service_account_json)
    result = _provider_request(
        "google_sheets",
        "GET",
        f"https://sheets.googleapis.com/v4/spreadsheets/{spreadsheet_id}?fields=spreadsheetId,properties.title",
        headers={"Authorization": f"Bearer {token}"},
        timeout_seconds=timeout_seconds,
    )
    if result.data.get("spreadsheetId") != spreadsheet_id:
        raise IntegrationFailure("invalid_response", "Google returned a different spreadsheet")
    return result


def append_google_sheets_rows(
    service_account_json: str,
    spreadsheet_id: str,
    range_name: str,
    values: list[list[str | int | float | bool | None]],
    timeout_seconds: int = 15,
) -> ProviderResult:
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,200}", spreadsheet_id):
        raise IntegrationFailure("invalid_configuration", "Google spreadsheet ID is invalid")
    if not re.fullmatch(
        r"(?:'[A-Za-z0-9 _-]{1,100}'|[A-Za-z0-9_ -]{1,100})!\$?[A-Z]{1,3}\$?\d*(?::\$?[A-Z]{1,3}\$?\d*)?",
        range_name,
    ):
        raise IntegrationFailure("invalid_parameters", "Google Sheets range must use a valid A1 range")
    token = _google_sheets_access_token(service_account_json)
    encoded_range = quote(range_name, safe="!:$'")
    result = _provider_request(
        "google_sheets",
        "POST",
        f"https://sheets.googleapis.com/v4/spreadsheets/{spreadsheet_id}/values/{encoded_range}:append?valueInputOption=RAW&insertDataOption=INSERT_ROWS",
        headers={"Authorization": f"Bearer {token}"},
        json_body={"majorDimension": "ROWS", "values": values},
        timeout_seconds=timeout_seconds,
        uncertain_on_transport=True,
    )
    updates = result.data.get("updates", {})
    if not isinstance(updates, dict):
        raise IntegrationFailure(
            "invalid_response", "Google Sheets returned an invalid append result", outcome_uncertain=True
        )
    result_data = {
        **result.data,
        "updatedRange": updates.get("updatedRange", ""),
        "updatedRows": updates.get("updatedRows", 0),
    }
    return ProviderResult(result.status_code, result.duration_ms, result_data)
