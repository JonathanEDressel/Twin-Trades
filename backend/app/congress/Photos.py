"""Official portraits of members of Congress, for the member cards.

The app never hot-links them: the backend downloads each portrait once, checks it really
is a small JPEG, keeps it in the database and serves it itself. The photos are
public-domain official portraits.
"""
import base64
from datetime import timedelta
from typing import Optional, Tuple

from app.congress.Common import PoliteSession, SourceError

# The unitedstates/images mirror is small (225x275); the Bioguide is the fallback for
# members it doesn't have yet.
PHOTO_URLS = (
    'https://unitedstates.github.io/images/congress/225x275/{id}.jpg',
    'https://bioguide.congress.gov/photo/{id}.jpg',
)
MAX_BYTES = 300_000
RETRY_MISSING = timedelta(days=7)     # try again for members who had no photo
REFRESH_FOUND = timedelta(days=60)    # portraits rarely change
BATCH = 40                            # per job run (one polite request a second)


def is_jpeg(content_type: str, body: bytes) -> bool:
    """A real, reasonably small JPEG. Some hosts answer 200 with an HTML page."""
    return ((content_type or '').split(';')[0].strip().lower() == 'image/jpeg'
            and body[:3] == b'\xff\xd8\xff' and len(body) <= MAX_BYTES)


def fetch_photo(http: PoliteSession, bioguide_id: str) -> Tuple[str, Optional[str]]:
    """('ok', base64 JPEG) or ('missing', None). Network trouble raises SourceError."""
    for template in PHOTO_URLS:
        response = http.get(template.format(id=bioguide_id), allow_redirects=True, max_bytes=1024 * 1024)
        if response.status_code == 200 and is_jpeg(response.headers.get('Content-Type', ''), response.content):
            return 'ok', base64.b64encode(response.content).decode('ascii')
    return 'missing', None
