"""Comprehensive PII and secret scrubbing backed by Google Cloud DLP.

Integrates Google Cloud Sensitive Data Protection (`google-cloud-dlp` /
`DlpServiceClient.deidentify_content`) for production PII de-identification
(emails, phone numbers, SSNs, credit cards, IP addresses, names, API keys,
auth tokens, JWTs, encryption keys) with support for managed inspect/deidentify
templates and regional data residency.

When Cloud DLP is disabled for local development or offline tests, falls back
to a comprehensive local PII + secret scrubber (with Luhn-verified credit card
detection). Set `DLP_FAIL_CLOSED=true` in production to refuse unredacted output
if the Cloud DLP API is unavailable.
"""

from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from blog_writer_agent.config import DEFAULT_DLP_INFO_TYPES

if TYPE_CHECKING:
    from blog_writer_agent.config import AgentSettings

logger = logging.getLogger(__name__)

# Local fallback patterns ordered from most specific to most general.
_PRIVATE_KEY_RE = re.compile(
    r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"
    r"(?:[\s\S]*?-----END (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----)?"
)
_GCP_API_KEY_RE = re.compile(r"AIza[0-9A-Za-z_-]{35}")
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")
_BEARER_TOKEN_RE = re.compile(r"\b(Bearer\s+)[A-Za-z0-9._~+/=-]{20,}\b", re.IGNORECASE)
_SECRET_TOKEN_RE = re.compile(
    r"(?:\b(?:sk|ghp|gho|ghu|ghs|glpat)-[A-Za-z0-9_-]{20,}\b"
    r"|\b(?:ghp|gho|ghu|ghs)_[A-Za-z0-9]{20,}\b"
    r"|\bxox[baprs]-[A-Za-z0-9-]{10,}\b"
    r"|\bAKIA[0-9A-Z]{16}\b)"
)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_SSN_RE = re.compile(r"\b(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b")
_CREDIT_CARD_CANDIDATE_RE = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
_PHONE_RE = re.compile(r"(?<!\w)(?:\+?1[-.\s]?)?(?:\(\d{3}\)|\d{3})[-.\s]\d{3}[-.\s]\d{4}(?!\d)")
_IPV4_RE = re.compile(r"\b(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})\b")
_NON_PII_IPS = frozenset({"0.0.0.0", "127.0.0.1", "255.255.255.255"})

_IN_LOG_SCRUB = threading.local()


@dataclass(frozen=True)
class ScrubResult:
    """Structured outcome of a PII/secret scrubbing operation."""

    text: str
    redaction_count: int
    backend: str
    findings: tuple[str, ...] = ()


def _passes_luhn(digits: str) -> bool:
    """Validate candidate credit card digits with the Luhn checksum algorithm."""
    if not (13 <= len(digits) <= 19) or not digits.isdigit():
        return False
    total = 0
    reverse_digits = digits[::-1]
    for idx, ch in enumerate(reverse_digits):
        val = int(ch)
        if idx % 2 == 1:
            val *= 2
            if val > 9:
                val -= 9
        total += val
    return total % 10 == 0


def scrub_pii_local(text: str) -> ScrubResult:
    """Comprehensive local PII and secret scrubber (offline fallback for Cloud DLP)."""
    if not text:
        return ScrubResult(text=text, redaction_count=0, backend="local_fallback")

    sanitized = text
    total_redactions = 0
    findings: list[str] = []

    simple_rules: tuple[tuple[str, re.Pattern[str], str], ...] = (
        ("ENCRYPTION_KEY", _PRIVATE_KEY_RE, "[ENCRYPTION_KEY]"),
        ("GCP_API_KEY", _GCP_API_KEY_RE, "[GCP_API_KEY]"),
        ("JSON_WEB_TOKEN", _JWT_RE, "[JSON_WEB_TOKEN]"),
        ("AUTH_TOKEN", _SECRET_TOKEN_RE, "[AUTH_TOKEN]"),
        ("EMAIL_ADDRESS", _EMAIL_RE, "[EMAIL_ADDRESS]"),
        ("US_SOCIAL_SECURITY_NUMBER", _SSN_RE, "[US_SOCIAL_SECURITY_NUMBER]"),
    )

    for info_type, pattern, replacement in simple_rules:
        sanitized, count = pattern.subn(replacement, sanitized)
        if count > 0:
            total_redactions += count
            findings.append(info_type)

    sanitized, bearer_count = _BEARER_TOKEN_RE.subn(r"\1[AUTH_TOKEN]", sanitized)
    if bearer_count > 0:
        total_redactions += bearer_count
        findings.append("AUTH_TOKEN")

    cc_count = 0

    def _replace_cc(match: re.Match[str]) -> str:
        nonlocal cc_count
        raw = match.group(0)
        digits = re.sub(r"[ -]", "", raw)
        if _passes_luhn(digits):
            cc_count += 1
            return "[CREDIT_CARD_NUMBER]"
        return raw

    sanitized = _CREDIT_CARD_CANDIDATE_RE.sub(_replace_cc, sanitized)
    if cc_count > 0:
        total_redactions += cc_count
        findings.append("CREDIT_CARD_NUMBER")

    sanitized, phone_count = _PHONE_RE.subn("[PHONE_NUMBER]", sanitized)
    if phone_count > 0:
        total_redactions += phone_count
        findings.append("PHONE_NUMBER")

    ip_count = 0

    def _replace_ip(match: re.Match[str]) -> str:
        nonlocal ip_count
        ip_str = match.group(0)
        if ip_str in _NON_PII_IPS:
            return ip_str
        octets = [int(match.group(i)) for i in range(1, 5)]
        if all(0 <= octet <= 255 for octet in octets):
            ip_count += 1
            return "[IP_ADDRESS]"
        return ip_str

    sanitized = _IPV4_RE.sub(_replace_ip, sanitized)
    if ip_count > 0:
        total_redactions += ip_count
        findings.append("IP_ADDRESS")

    unique_findings = tuple(dict.fromkeys(findings))
    return ScrubResult(
        text=sanitized,
        redaction_count=total_redactions,
        backend="local_fallback",
        findings=unique_findings,
    )


class PiiScrubber:
    """Scrubs PII and credentials via Google Cloud DLP with resilient local fallback."""

    def __init__(
        self,
        *,
        enabled: bool = False,
        project_id: str | None = None,
        location: str = "global",
        info_types: tuple[str, ...] = DEFAULT_DLP_INFO_TYPES,
        min_likelihood: str = "LIKELY",
        inspect_template_name: str | None = None,
        deidentify_template_name: str | None = None,
        fail_closed: bool = False,
        dlp_client: Any = None,
    ) -> None:
        self.enabled = enabled
        self.project_id = project_id
        self.location = location or "global"
        self.info_types = info_types or DEFAULT_DLP_INFO_TYPES
        self.min_likelihood = min_likelihood or "LIKELY"
        self.inspect_template_name = inspect_template_name
        self.deidentify_template_name = deidentify_template_name
        self.fail_closed = fail_closed
        self._client: Any = dlp_client
        self._client_lock = threading.Lock()
        self._client_init_failed = False

    @classmethod
    def from_settings(
        cls,
        settings: AgentSettings | None = None,
        *,
        dlp_client: Any = None,
    ) -> PiiScrubber:
        """Build a PiiScrubber configured from AgentSettings."""
        from blog_writer_agent.config import get_settings

        cfg = settings or get_settings()
        return cls(
            enabled=cfg.dlp_enabled,
            project_id=cfg.google_cloud_project,
            location=cfg.dlp_location,
            info_types=cfg.dlp_info_types,
            min_likelihood=cfg.dlp_min_likelihood,
            inspect_template_name=cfg.dlp_inspect_template,
            deidentify_template_name=cfg.dlp_deidentify_template,
            fail_closed=cfg.dlp_fail_closed,
            dlp_client=dlp_client,
        )

    @property
    def parent(self) -> str:
        """Return the regional Cloud DLP parent resource path."""
        return f"projects/{self.project_id}/locations/{self.location}"

    def _get_dlp_client(self) -> Any:
        if self._client is not None:
            return self._client
        if self._client_init_failed:
            return None
        with self._client_lock:
            if self._client is not None:
                return self._client
            if self._client_init_failed:
                return None
            try:
                from google.cloud import dlp_v2

                self._client = dlp_v2.DlpServiceClient()
                return self._client
            except Exception as exc:
                self._client_init_failed = True
                if self.fail_closed:
                    raise RuntimeError(
                        "Google Cloud DLP client initialization failed with DLP_FAIL_CLOSED=true."
                    ) from exc
                logger.warning(
                    "Cloud DLP SDK/credentials unavailable (%s); falling back to local PII scrubber.",
                    type(exc).__name__,
                )
                return None

    def _build_deidentify_request(self, text: str) -> dict[str, Any]:
        request: dict[str, Any] = {
            "parent": self.parent,
            "item": {"value": text},
        }
        if self.inspect_template_name:
            request["inspect_template_name"] = self.inspect_template_name
        else:
            request["inspect_config"] = {
                "info_types": [{"name": name} for name in self.info_types],
                "min_likelihood": self.min_likelihood,
                "include_quote": False,
            }

        if self.deidentify_template_name:
            request["deidentify_template_name"] = self.deidentify_template_name
        else:
            request["deidentify_config"] = {
                "info_type_transformations": {
                    "transformations": [
                        {
                            "primitive_transformation": {
                                "replace_with_info_type_config": {},
                            }
                        }
                    ]
                }
            }
        return request

    def _scrub_with_cloud_dlp(self, text: str) -> ScrubResult | None:
        if not self.project_id:
            if self.fail_closed:
                raise RuntimeError("GOOGLE_CLOUD_PROJECT must be set when DLP_FAIL_CLOSED=true.")
            return None

        client = self._get_dlp_client()
        if client is None:
            return None

        try:
            response = client.deidentify_content(request=self._build_deidentify_request(text))
            deidentified_text = str(getattr(getattr(response, "item", None), "value", text))
            redaction_count = 0
            findings: list[str] = []

            overview = getattr(response, "overview", None)
            summaries = getattr(overview, "transformation_summaries", None) or []
            for summary in summaries:
                info_type_obj = getattr(summary, "info_type", None)
                info_type_name = getattr(info_type_obj, "name", None)
                results = getattr(summary, "results", None) or []
                summary_count = 0
                for item in results:
                    summary_count += int(getattr(item, "count", 0) or 0)
                if summary_count > 0:
                    redaction_count += summary_count
                    if isinstance(info_type_name, str) and info_type_name:
                        findings.append(info_type_name)

            if redaction_count == 0 and deidentified_text != text:
                redaction_count = 1

            return ScrubResult(
                text=deidentified_text,
                redaction_count=redaction_count,
                backend="cloud_dlp",
                findings=tuple(dict.fromkeys(findings)),
            )
        except Exception as exc:
            if self.fail_closed:
                raise RuntimeError(
                    "Google Cloud DLP deidentify_content failed with DLP_FAIL_CLOSED=true."
                ) from exc
            logger.warning(
                "Cloud DLP deidentify_content failed (%s); falling back to local PII scrubber.",
                type(exc).__name__,
            )
            return None

    def scrub_text(self, text: str, *, allow_remote: bool = True) -> ScrubResult:
        """Scrub PII and secrets from text using Cloud DLP (when enabled) or local fallback."""
        if not text:
            return ScrubResult(text=text, redaction_count=0, backend="noop")

        if self.enabled and allow_remote:
            dlp_result = self._scrub_with_cloud_dlp(text)
            if dlp_result is not None:
                # Run local defense-in-depth pass in case custom secret tokens weren't covered
                local_check = scrub_pii_local(dlp_result.text)
                if local_check.redaction_count > 0:
                    merged_findings = tuple(
                        dict.fromkeys((*dlp_result.findings, *local_check.findings))
                    )
                    return ScrubResult(
                        text=local_check.text,
                        redaction_count=dlp_result.redaction_count + local_check.redaction_count,
                        backend="cloud_dlp",
                        findings=merged_findings,
                    )
                return dlp_result

        return scrub_pii_local(text)

    def scrub_for_logging(self, text: str) -> ScrubResult:
        """Scrub text safely inside a logging formatter with re-entrancy protection."""
        if getattr(_IN_LOG_SCRUB, "active", False):
            return scrub_pii_local(text)
        _IN_LOG_SCRUB.active = True
        try:
            return self.scrub_text(text, allow_remote=self.enabled)
        finally:
            _IN_LOG_SCRUB.active = False

    def scrub_value(
        self,
        value: Any,
        *,
        allow_remote: bool = True,
    ) -> tuple[Any, int, tuple[str, ...]]:
        """Recursively scrub strings inside dicts, lists, and tuples."""
        if isinstance(value, str):
            res = self.scrub_text(value, allow_remote=allow_remote)
            return res.text, res.redaction_count, res.findings
        if isinstance(value, dict):
            total = 0
            all_findings: list[str] = []
            scrubbed_dict: dict[Any, Any] = {}
            for k, v in value.items():
                sv, count, found = self.scrub_value(v, allow_remote=allow_remote)
                scrubbed_dict[k] = sv
                total += count
                all_findings.extend(found)
            return scrubbed_dict, total, tuple(dict.fromkeys(all_findings))
        if isinstance(value, list):
            total = 0
            all_findings = []
            scrubbed_list: list[Any] = []
            for item in value:
                si, count, found = self.scrub_value(item, allow_remote=allow_remote)
                scrubbed_list.append(si)
                total += count
                all_findings.extend(found)
            return scrubbed_list, total, tuple(dict.fromkeys(all_findings))
        if isinstance(value, tuple):
            total = 0
            all_findings = []
            scrubbed_items: list[Any] = []
            for item in value:
                si, count, found = self.scrub_value(item, allow_remote=allow_remote)
                scrubbed_items.append(si)
                total += count
                all_findings.extend(found)
            return tuple(scrubbed_items), total, tuple(dict.fromkeys(all_findings))
        return value, 0, ()


_SCRUBBER_LOCK = threading.Lock()
_GLOBAL_SCRUBBER: PiiScrubber | None = None


def get_pii_scrubber(settings: AgentSettings | None = None) -> PiiScrubber:
    """Return the process-wide PiiScrubber (or build a custom one if settings are provided)."""
    global _GLOBAL_SCRUBBER
    if settings is not None:
        return PiiScrubber.from_settings(settings)
    if _GLOBAL_SCRUBBER is None:
        with _SCRUBBER_LOCK:
            if _GLOBAL_SCRUBBER is None:
                _GLOBAL_SCRUBBER = PiiScrubber.from_settings()
    return _GLOBAL_SCRUBBER


def reset_pii_scrubber() -> None:
    """Reset the cached global PiiScrubber (useful in tests)."""
    global _GLOBAL_SCRUBBER
    with _SCRUBBER_LOCK:
        _GLOBAL_SCRUBBER = None
