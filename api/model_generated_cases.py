"""The generated-model cases both test suites read (#544): the layouts
api.model_generated gives a few types, stored in
frontend/src/components/floorplan3d/model-generated.cases.json so the
browser's builder is tested on the server's real output.
``python manage.py shell -c "from api.model_generated_cases import write; write()"``
rewrites the file after a layout change; api.tests_model_generated checks
it is current."""
from __future__ import annotations

import json
from pathlib import Path

from django.conf import settings

CASES_PATH = (Path(settings.BASE_DIR) / "frontend" / "src" / "components" / "floorplan3d"
              / "model-generated.cases.json")


def _ports(kind, n, type_, face="front", fmt="{}"):
    return [{"kind": kind, "name": fmt.format(i + 1), "type": type_, "face": face,
             "mgmt": False} for i in range(n)]


def _device(ports=(), bays=(), **kw):
    spec = {"kind": "device", "u": 1, "rack_width": "full", "width_mm": None,
            "height_mm": None, "depth_mm": None, "ears": None, "ear_mm": None,
            "ports": list(ports), "bays": [{"name": b, "position": p} for b, p in bays]}
    spec.update(kw)
    return spec


def cases() -> dict:
    from .model_generated import layout

    insert = layout(_device(bays=[("Slot 1", "1"), ("Slot 2", "2"), ("Slot 3", "3")]))
    lc = layout({"kind": "module", "bays": [],
                 "ports": _ports("front-port", 6, "lc", fmt="{{module}}/{}")
                 + _ports("rear-port", 1, "mpo", "rear", "{{module}}/R")},
                insert["bays"]["Slot 2"]["slot"])
    return {
        "panel24": layout(_device(_ports("front-port", 24, "8p8c")
                                  + _ports("rear-port", 24, "8p8c", "rear", "R{}"))),
        "switch8": layout(_device(_ports("interface", 8, "1000base-t", fmt="Gi1/0/{}")
                                  + _ports("interface", 2, "10gbase-x-sfpp", fmt="Te1/1/{}")
                                  + _ports("power-port", 1, "iec-60320-c14", "rear", "PS1"),
                                  u=0, width_mm=250, height_mm=40, depth_mm=200)),
        "insert3": insert,
        "lc6": lc,
    }


def dumps(data: dict) -> str:
    return json.dumps(data, sort_keys=True, indent=1) + "\n"


def write() -> None:
    CASES_PATH.write_text(dumps(cases()))
