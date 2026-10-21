import re
import unicodedata


def slugify(text: str) -> str:
    """
    Convert any text into a URL-safe kebab-case slug.
    Handles unicode by normalizing and stripping non-ASCII.
    """
    if not text:
        return ""

    # Normalize unicode to ASCII approximation
    normalized = unicodedata.normalize("NFKD", text)
    ascii_only = normalized.encode("ascii", "ignore").decode("ascii")

    # Lowercase, replace non-alphanumerics with hyphens
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", ascii_only.lower())

    # Strip leading/trailing hyphens and collapse multiples
    slug = re.sub(r"-+", "-", slug).strip("-")

    return slug or "opportunity"