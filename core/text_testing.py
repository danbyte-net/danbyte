"""Looking for a value in an answer that also has ids in it."""
from __future__ import annotations

import json
import re

_UUID = re.compile(r"[0-9a-f]{8}-?(?:[0-9a-f]{4}-?){3}[0-9a-f]{12}", re.I)


def without_ids(answer) -> str:
    """``answer`` as text with every UUID taken out: a number like 4321 can be
    part of one by chance. A response, a text, or anything JSON can hold."""
    answer = getattr(answer, "content", answer)
    if isinstance(answer, bytes):
        answer = answer.decode()
    if not isinstance(answer, str):
        answer = json.dumps(answer, default=str)
    return _UUID.sub("<id>", answer)
