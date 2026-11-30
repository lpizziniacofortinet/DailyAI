"""Jinja2 email templates."""

from pathlib import Path

from jinja2 import Environment, FileSystemLoader

TEMPLATE_DIR = Path(__file__).parent


def get_template_environment() -> Environment:
    """Create Jinja2 template environment."""
    return Environment(
        loader=FileSystemLoader(str(TEMPLATE_DIR)),
        # Escape HTML templates only: escaping the plain-text email turned
        # "&" into "&amp;" for every reader.
        autoescape=lambda name: name is None or "html" in name,
        trim_blocks=True,
        lstrip_blocks=True,
    )
