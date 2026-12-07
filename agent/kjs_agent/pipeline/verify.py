"""Free contact checks: email domain (MX) and role/disposable detection; phone validity and type."""
import asyncio

import dns.asyncresolver
import dns.exception
import dns.resolver
import phonenumbers

DISPOSABLE = {"mailinator.com", "guerrillamail.com", "10minutemail.com", "tempmail.com", "temp-mail.org", "yopmail.com",
              "trashmail.com", "getnada.com", "dispostable.com", "sharklasers.com", "maildrop.cc", "throwawaymail.com"}
FREE_MAIL = {"gmail.com", "yahoo.com", "yahoo.fr", "hotmail.com", "outlook.com", "live.com", "aol.com", "icloud.com",
             "mail.ru", "yandex.com", "gmx.com", "gmx.de", "proton.me", "protonmail.com", "rediffmail.com", "zoho.com"}
ROLE = {"info", "sales", "contact", "office", "admin", "enquiry", "enquiries", "inquiry", "export", "import", "purchase",
        "purchasing", "procurement", "hello", "support", "marketing", "orders", "trade", "business"}
PHONE_TYPES = {
    phonenumbers.PhoneNumberType.MOBILE: "mobile", phonenumbers.PhoneNumberType.FIXED_LINE: "landline",
    phonenumbers.PhoneNumberType.FIXED_LINE_OR_MOBILE: "landline_or_mobile", phonenumbers.PhoneNumberType.TOLL_FREE: "toll_free",
    phonenumbers.PhoneNumberType.VOIP: "voip",
}


class Verifier:
    def __init__(self, resolver: dns.asyncresolver.Resolver | None = None):
        self.resolver = resolver or dns.asyncresolver.Resolver()
        self.resolver.lifetime = 8.0
        self._mx: dict[str, bool | None] = {}

    async def domain_accepts_mail(self, domain: str) -> bool | None:
        """True: has MX (or A fallback). False: domain does not exist / no mail. None: could not check."""
        if domain in self._mx:
            return self._mx[domain]
        result: bool | None
        try:
            answers = await self.resolver.resolve(domain, "MX")
            result = any(str(r.exchange) not in (".", "") for r in answers)  # "0 ." = null MX: no mail
        except dns.resolver.NXDOMAIN:
            result = False
        except dns.resolver.NoAnswer:
            try:
                await self.resolver.resolve(domain, "A")
                result = True
            except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
                result = False
            except (dns.exception.DNSException, asyncio.TimeoutError):
                result = None
        except (dns.exception.DNSException, asyncio.TimeoutError):
            result = None
        self._mx[domain] = result
        return result

    async def email_badge(self, email: str, company_domain: str | None, seen_on_pages: int) -> str | None:
        """Badge for a found email, or None to drop it."""
        domain = email.rsplit("@", 1)[-1]
        if domain in DISPOSABLE:
            return None
        accepts = await self.domain_accepts_mail(domain)
        if accepts is False:
            return "dead"
        own = bool(company_domain) and (domain == company_domain or domain.endswith("." + company_domain))
        if accepts and (own or seen_on_pages >= 2 or domain in FREE_MAIL):
            return "likely"
        return "unconfirmed"

    @staticmethod
    def is_role(email: str) -> bool:
        return email.split("@", 1)[0].split("+")[0] in ROLE

    @staticmethod
    def phone_info(e164: str) -> tuple[str | None, str | None]:
        """(type, ISO country) or (None, None) if invalid."""
        try:
            n = phonenumbers.parse(e164, None)
        except phonenumbers.NumberParseException:
            return None, None
        if not phonenumbers.is_valid_number(n):
            return None, None
        return PHONE_TYPES.get(phonenumbers.number_type(n), "other"), phonenumbers.region_code_for_number(n)

    @staticmethod
    def phone_badge(on_whatsapp: bool, found_on_own_site: bool, seen_count: int) -> str:
        # Free tools cannot prove a phone is switched on; WhatsApp links and repeated sightings are the best signals.
        return "likely" if on_whatsapp or (found_on_own_site and seen_count >= 2) or seen_count >= 3 else "unconfirmed"
