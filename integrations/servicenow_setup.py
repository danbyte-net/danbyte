"""The scripts an admin pastes into ServiceNow to set up, or undo, the
integration user.

Plain text from fixed templates. Nothing here talks to ServiceNow, and the
user name is the only value that comes from outside.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

DEFAULT_USER = "danbyte.sync"
USER_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,39}")

#: The role the script creates, and the mark on everything it can mark.
ROLE = "danbyte_read"
MARK = "Made by the Danbyte setup script. Do not edit."
#: Existing roles to grant. Never one that can write.
GRANT_ROLES = ("cmdb_read",)
#: Tables ``cmdb_read`` does not open; ``ROLE`` gets read rules on them.
#: ServiceNow drops a reference field whose target table is closed, so column
#: types need ``sys_glide_object``.
READ_TABLES = ("core_company", "sys_dictionary", "sys_db_object", "sys_glide_object")
PROPERTY = "glide.oauth.inbound.client.credential.grant_type.enabled"

TEMPLATES = Path(__file__).resolve().parent / "servicenow_scripts"
PLACEHOLDER = "__DANBYTE_CONFIG__"


def valid_user_name(value: str) -> bool:
    return bool(USER_NAME.fullmatch(value))


def _render(name: str, config: dict) -> str:
    template = (TEMPLATES / f"{name}.js").read_text(encoding="utf-8")
    return template.replace(PLACEHOLDER, json.dumps(config))


def build_scripts(user: str) -> dict[str, str]:
    """``setup`` and ``undo`` for one integration user name."""
    if not valid_user_name(user):
        raise ValueError("Use up to 40 letters, digits, dots, dashes or underscores.")
    config = {
        "user": user, "roles": GRANT_ROLES, "tables": READ_TABLES,
        "role": ROLE, "mark": MARK, "property": PROPERTY,
    }
    return {name: _render(name, config) for name in ("setup", "undo")}
