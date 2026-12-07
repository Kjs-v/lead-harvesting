"""Same company-name normalisation as the website (backend/app/leads/normalize.py). Keep both in sync."""
import re
import unicodedata

_LEGAL = re.compile(
    r"\b(pvt|private|ltd|limited|llc|l\.l\.c|inc|incorporated|corp|corporation|co|company|plc|gmbh|ag|sa|sas|sarl|"
    r"srl|spa|bv|nv|pty|fze|fzco|fzc|llp|lp|ab|oy|as|kft|sro|sp z o o|ltda|eirl|cia|sdn bhd|bhd|pte|tbk|pt|jsc|ojsc|ooo)\b\.?"
)


def normalize_name(name: str | None) -> str:
    if not name:
        return ""
    s = "".join(ch for ch in unicodedata.normalize("NFKD", name) if not unicodedata.combining(ch)).lower()
    s = s.replace("&", " and ").replace(".", "")
    s = re.sub(r"[^\w\s]", " ", s)
    s = _LEGAL.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()
