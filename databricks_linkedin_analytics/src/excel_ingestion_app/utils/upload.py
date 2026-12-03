"""Land one validated workbook without replacing an existing acquisition."""
from io import BytesIO

from .file_validation import FilenameValidator


def upload_workbook(client, filename, contents, *, catalog, schema, volume, folder):
    if not FilenameValidator(filename).is_valid_format():
        raise ValueError("Invalid daily export filename")
    for component in (catalog, schema, volume, folder):
        if (not isinstance(component, str) or not component.strip() or component in (".", "..")
                or any(c in component for c in ("/", "\\"))
                or any(ord(c) < 32 or ord(c) == 127 for c in component)):
            raise ValueError("Landing configuration requires single path components")
    path = f"/Volumes/{catalog}/{schema}/{volume}/{folder}/{filename}"
    # Let the service enforce no replacement; a preflight existence check races.
    # Unknown outcomes propagate. Do not retry, delete, or choose a new filename.
    with BytesIO(contents) as stream:
        client.files.upload(path, stream, overwrite=False)
    return path
