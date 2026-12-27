"""Explicit, user-safe errors for Gmail integration operations."""

class GmailError(RuntimeError):
    """Base class for expected Gmail integration failures."""


class GmailNotConfiguredError(GmailError):
    """Google OAuth is not configured yet."""


class GmailNotFoundError(GmailError):
    """A message ID wasn't found or isn't accessible."""


class GmailProviderError(GmailError):
    """The provider could not complete a read-only request."""
