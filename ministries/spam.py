import hashlib
import hmac
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from django.conf import settings

from .models import InquiryBlockRule


URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>()]+", re.IGNORECASE)
PROMOTIONAL_PHRASES = (
    "buy now", "shop", "seller", "restock", "after payment", "crypto",
    "guest post", "seo service", "backlink", "marketing offer", "account age",
)


def normalize_email(value):
    return (value or "").strip().casefold()


def client_ip_hash(request):
    raw = request.META.get("HTTP_CF_CONNECTING_IP", "").strip()
    if not raw:
        raw = request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip()
    if not raw:
        raw = request.META.get("REMOTE_ADDR", "").strip()
    if not raw:
        return ""
    return hmac.new(settings.SECRET_KEY.encode(), raw.encode(), hashlib.sha256).hexdigest()


def extract_link_domains(message):
    domains = set()
    for raw in URL_RE.findall(message or ""):
        candidate = raw if raw.lower().startswith(("http://", "https://")) else f"https://{raw}"
        host = (urlsplit(candidate).hostname or "").lower().rstrip(".")
        if host.startswith("www."):
            host = host[4:]
        if host:
            domains.add(host)
    return sorted(domains)


@dataclass(frozen=True)
class SpamAssessment:
    blocked: bool
    score: int
    reason: str


def assess_inquiry(*, email, message, ip_hash=""):
    normalized_email = normalize_email(email)
    domains = extract_link_domains(message)
    active = InquiryBlockRule.objects.filter(is_active=True)
    if active.filter(kind=InquiryBlockRule.Kind.EMAIL, value=normalized_email).exists():
        return SpamAssessment(True, 100, "Blocked email address")
    if ip_hash and active.filter(kind=InquiryBlockRule.Kind.IP_HASH, value=ip_hash).exists():
        return SpamAssessment(True, 100, "Blocked network fingerprint")
    blocked_domain = active.filter(kind=InquiryBlockRule.Kind.LINK_DOMAIN, value__in=domains).first()
    if blocked_domain:
        return SpamAssessment(True, 100, f"Blocked advertised domain: {blocked_domain.value}")

    text = (message or "").casefold()
    reasons = []
    score = 0
    if domains:
        score += 3
        reasons.append("contains an unsolicited link")
    phrase_hits = [phrase for phrase in PROMOTIONAL_PHRASES if phrase in text]
    if phrase_hits:
        score += min(6, 2 + len(phrase_hits))
        reasons.append("contains promotional sales language")
    if len(domains) > 1:
        score += 2
        reasons.append("contains multiple links")
    return SpamAssessment(False, score, "; ".join(reasons)[:255])


def create_block_rules(inquiry, user):
    candidates = [(InquiryBlockRule.Kind.EMAIL, normalize_email(inquiry.email))]
    if inquiry.source_ip_hash:
        candidates.append((InquiryBlockRule.Kind.IP_HASH, inquiry.source_ip_hash))
    candidates.extend((InquiryBlockRule.Kind.LINK_DOMAIN, domain) for domain in extract_link_domains(inquiry.message))
    for kind, value in candidates:
        if value:
            InquiryBlockRule.objects.update_or_create(
                kind=kind, value=value,
                defaults={"is_active": True, "created_by": user, "reason": f"Blocked from inquiry #{inquiry.pk}"},
            )
