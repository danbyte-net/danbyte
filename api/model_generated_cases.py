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


def _onto(ports, rear):
    """Front ports mapped to rear ports: ``rear(i)`` is the i-th's rear
    port and position."""
    for i, p in enumerate(ports):
        p["rear"], p["rear_position"] = rear(i)
    return ports


def _device(ports=(), bays=(), **kw):
    spec = {"kind": "device", "u": 1, "rack_width": "full", "width_mm": None,
            "height_mm": None, "depth_mm": None, "ears": None, "ear_mm": None,
            "ports": list(ports), "bays": [{"name": b, "position": p} for b, p in bays]}
    spec.update(kw)
    return spec


#: A tenant's port parts as api.port_parts.catalog gives them: the
#: pack's rj45, sfp and lc-duplex (index sizes, model boxes).
PARTS = {
    "rj45": {"id": "00000000-0000-4000-8000-000000000001", "sha256": "a" * 64,
             "opening": [14.1, 13.7], "pitch": [14.1, 13.7], "depth": 15.3,
             "seat": [-1.8, 0.09], "types": ["1000base-t", "10gbase-t", "8p8c"],
             "covers": [], "box": [[-0.00705, -0.00685, -0.0153], [0.00705, 0.00685, 0.0]]},
    "sfp": {"id": "00000000-0000-4000-8000-000000000002", "sha256": "b" * 64,
            "opening": [14.15, 9.5], "pitch": [14.24, 14.9], "depth": 56.3,
            "seat": [-0.7, 0.0], "types": ["1000base-x-sfp", "10gbase-x-sfpp"],
            "covers": [], "box": [[-0.007075, -0.00475, -0.0563], [0.007075, 0.00475, 0.0]]},
    "lc-duplex": {"id": "00000000-0000-4000-8000-000000000003", "sha256": "c" * 64,
                  "opening": [13.8, 9.8], "pitch": [14.0, 12.0], "depth": 21.0,
                  "seat": [4.5, 0.0], "types": ["lc-duplex"], "covers": ["cap"],
                  "box": [[-0.00695, -0.0058, -0.021], [0.00695, 0.0058, 0.00812]]},
}


def cases() -> dict:
    from .model_generated import layout

    insert = layout(_device(bays=[("Slot 1", "1"), ("Slot 2", "2"), ("Slot 3", "3")]))
    lc = layout({"kind": "module", "bays": [],
                 "ports": _onto(_ports("front-port", 6, "lc", fmt="{{module}}/{}"),
                                lambda i: ("{module}/R", i + 1))
                 + _ports("rear-port", 1, "mpo", "rear", "{{module}}/R")},
                insert["bays"]["Slot 2"]["slot"])
    return {
        "panel24": layout(_device(_onto(_ports("front-port", 24, "8p8c"),
                                        lambda i: (f"R{i + 1}", 1))
                                  + _ports("rear-port", 24, "8p8c", "rear", "R{}"))),
        "switch8": layout(_device(_ports("interface", 8, "1000base-t", fmt="Gi1/0/{}")
                                  + _ports("interface", 2, "10gbase-x-sfpp", fmt="Te1/1/{}")
                                  + _ports("power-port", 1, "iec-60320-c14", "rear", "PS1"),
                                  u=0, width_mm=250, height_mm=40, depth_mm=200)),
        "insert3": insert,
        "lc6": lc,
        # With port parts: a 24-port switch with four SFP+ cages, and a
        # fibre panel whose adapters have dust caps.
        "switch24p": layout(_device(_ports("interface", 24, "1000base-t", fmt="Gi1/0/{}")
                                    + _ports("interface", 4, "10gbase-x-sfpp", fmt="Te1/1/{}")
                                    + _ports("power-port", 1, "iec-60320-c14", "rear", "PS1")),
                            None, PARTS),
        "lc12p": layout(_device(_onto(_ports("front-port", 12, "lc-duplex"),
                                      lambda i: ("R1", i + 1))
                                + _ports("rear-port", 1, "mpo-12", "rear", "R1")), None, PARTS),
        # A mixed panel: 12 copper and 12 fibre, each rear port behind its
        # front port.
        "mixed24": layout(_device(
            _onto(_ports("front-port", 12, "8p8c", fmt="C{}"), lambda i: (f"RC{i + 1}", 1))
            + _onto(_ports("front-port", 12, "lc-duplex", fmt="F{}"),
                    lambda i: (f"RF{i + 1}", 1))
            + _ports("rear-port", 12, "8p8c", "rear", "RC{}")
            + _ports("rear-port", 12, "lc-duplex", "rear", "RF{}"))),
    }


def dumps(data: dict) -> str:
    return json.dumps(data, sort_keys=True, indent=1) + "\n"


def write() -> None:
    CASES_PATH.write_text(dumps(cases()))
