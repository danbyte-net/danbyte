#!/usr/bin/env python3
"""Puts first-boot.sh into azuredeploy.json, line by line. Run it after a change
to the script: python3 deploy/azure/embed.py. The rest is written by hand."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
path = HERE / "azuredeploy.json"
template = json.loads(path.read_text())
lines = (HERE / "first-boot.sh").read_text().split("\n")
# A string that starts with [ is an expression to Azure; [[ is a plain [.
template["variables"]["firstBoot"] = ["[" + t if t.startswith("[") else t for t in lines]
path.write_text(json.dumps(template, indent=2) + "\n")
