from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible


@deconstructible
class PrivateTaxKeyStorage(FileSystemStorage):
    """Store taxpayer signing keys under MEDIA_ROOT in a web-denied private folder."""
    def __init__(self, location=None, base_url=None):
        if location is None:
            location = settings.MEDIA_ROOT / "private" / "tax_keys"
        super().__init__(location=location, base_url=None, file_permissions_mode=0o600, directory_permissions_mode=0o700)
