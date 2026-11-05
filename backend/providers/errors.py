from backend.app.godaddy_client import GoDaddyAPIError


class ProviderAPIError(GoDaddyAPIError):
    """Provider-neutral API error preserving the existing HTTP error contract."""
