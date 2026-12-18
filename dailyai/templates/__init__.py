"""Jinja2 email templates."""

from pathlib import Path
from urllib.parse import urlsplit

from jinja2 import Environment, FileSystemLoader

TEMPLATE_DIR = Path(__file__).parent


def safe_href(url: object) -> str:
    """Only http(s) links reach the email; anything else (javascript:, data:, ...) becomes '#'.

    Evidence links come from third-party search results, so they are untrusted.
    """
    text = str(url or "").strip()
    try:
        scheme = urlsplit(text).scheme.lower()
    except ValueError:
        return "#"
    return text if scheme in ("http", "https") else "#"


def get_template_environment() -> Environment:
    """Create Jinja2 template environment."""
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATE_DIR)),
        # Escape HTML templates only: escaping the plain-text email turned
        # "&" into "&amp;" for every reader.
        autoescape=lambda name: name is None or "html" in name,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["safe_href"] = safe_href
    return env
