"""Pure bounded history projection used by both the host DB reader and cleanup checks."""
import re
from store import canon, digest, need
from docker_runtime_docker import HEX

def check(value):need(value,409,'DOCKER_CLEANUP_HISTORY')
def valid(pattern,value):return type(value) is str and pattern(value) is not None

_HISTORY_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}').fullmatch
# The packaged native reader allows 20 pages of 100 and requires a final short page.
_HISTORY_LIMIT = 2000


def checked_history_rows(rows):
    """Canonical inspect-native projection: full body hashes, native quote preview hashes.

    Never emit rows or message text in a receipt/error. A quote's body is the
    native LEFT(body,240) preview, not necessarily the full original's body.
    """
    check(type(rows) is list and len(rows) < _HISTORY_LIMIT)
    seen = {}; previous = 0; quotes = 0
    for row in rows:
        check(type(row) is list and len(row) == 6)
        mid, seq, author, kind, body_hash, quote = row
        check(valid(_HISTORY_ID, mid) and mid not in seen and type(seq) is int and
                previous < seq < 2**31 and valid(_HISTORY_ID, author) and
                valid(_HISTORY_ID, kind) and valid(HEX, body_hash))
        if quote is not None:
            check(type(quote) is list and len(quote) == 5 and valid(_HISTORY_ID, quote[0]) and
                    type(quote[1]) is int and quote[0] in seen and
                    seen[quote[0]] == tuple(quote[1:4]) and valid(HEX, quote[4]))
            quotes += 1
        seen[mid] = (seq, author, kind); previous = seq
    return dict(messages=len(rows), quoted_messages=quotes, history_sha256=digest(canon(rows).encode('utf-8')))


