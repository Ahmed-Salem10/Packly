"""Email normalization: the one place that decides how an address is compared."""

MAX_EMAIL_LENGTH = 100  # users.email is String(100)


def normalize_email(raw: str) -> str:
    """Trim and lower-case an address that already passed syntax validation.

    Users are unique by ``lower(email)``; stored values and lookups both use
    this form, so ``Ali@Example.com`` and ``ali@example.com`` are one account.
    """
    return raw.strip().lower()


def mask_email(email: str) -> str:
    """For logs: keep the first character of the local part and the domain."""
    local, _, domain = email.partition("@")
    return f"{local[:1]}***@{domain}" if domain else "***"
