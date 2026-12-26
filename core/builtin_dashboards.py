"""The dashboards Danbyte ships, defined in code.

Each is named by a word instead of an id (``/dashboards/sites``). There is no
row and nothing is seeded: an upgrade changes it for everyone, and Duplicate
makes an ordinary private dashboard of it. ``offered`` says who it is for; for
anyone else it does not exist.

The widget ids are the catalog's (frontend/src/components/dashboard/catalog.tsx).
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class BuiltInDashboard:
    key: str
    name: str
    items: tuple[dict, ...]
    offered: Callable[[object, object], bool]
    refresh_seconds: int = 300
    frame: str = "7d"

    @property
    def layout(self) -> dict:
        return {"v": 2, "items": [dict(i) for i in self.items]}

    def payload(self) -> dict:
        """As ``DashboardSerializer`` writes a named one."""
        return {
            "id": self.key, "name": self.name, "description": "", "owner_name": "",
            "mine": False, "built_in": True, "visibility": "tenant", "groups": [],
            "layout": self.layout, "scope": {}, "frame": self.frame,
            "refresh_seconds": self.refresh_seconds, "created_at": None, "updated_at": None,
        }


def _many_sites(user, tenant) -> bool:
    from api.site_overview import sees_many_sites

    return sees_many_sites(user, tenant)


def _item(wid, x, y, w, h, **config) -> dict:
    return {"id": wid, "x": x, "y": y, "w": w, "h": h, **({"config": config} if config else {})}


BUILT_IN: dict[str, BuiltInDashboard] = {
    b.key: b
    for b in (
        BuiltInDashboard(
            key="sites",
            name="Sites",
            offered=_many_sites,
            items=(
                _item("sites-risk", 0, 0, 2, 3),
                _item("sites-attention", 2, 0, 4, 3),
                _item("map", 0, 3, 3, 3, risk=True),
                _item("sites-arriving", 3, 3, 3, 3),
                _item("sites-fullest", 0, 6, 2, 3),
                _item("alerts-severity", 2, 6, 2, 3),
                _item("my-tasks", 4, 6, 2, 3),
            ),
        ),
    )
}
