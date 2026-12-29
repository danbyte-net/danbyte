"""The names of Azure's public regions, as Azure's own portal shows them.

Azure's answers only have the short code, such as ``denmarkeast``. The code
stays the key everywhere: in what is stored, in placement rules and in the API.
The name is for people. A region that isn't here yet is shown by its code.

From learn.microsoft.com/azure/reliability/regions-list, 2026-12-08. A code is
the name in lower case without its spaces.
"""
from __future__ import annotations

_NAMES = (
    "Australia Central", "Australia Central 2", "Australia East", "Australia Southeast",
    "Austria East", "Belgium Central", "Brazil South", "Brazil Southeast", "Canada Central",
    "Canada East", "Central India", "Central US", "Chile Central", "Denmark East", "East Asia",
    "East US", "East US 2", "France Central", "France South", "Germany North",
    "Germany West Central", "India South Central", "Indonesia Central", "Israel Central",
    "Italy North", "Japan East", "Japan West", "Korea Central", "Korea South", "Malaysia West",
    "Mexico Central", "New Zealand North", "North Central US", "North Europe", "Norway East",
    "Norway West", "Poland Central", "Qatar Central", "Saudi Arabia East", "South Africa North",
    "South Africa West", "South Central US", "South India", "Southeast Asia", "Southeast Asia 3",
    "Spain Central", "Sweden Central", "Switzerland North", "Switzerland West", "Taiwan North",
    "UAE Central", "UAE North", "UK South", "UK West", "West Central US", "West Europe",
    "West India", "West US", "West US 2", "West US 3",
)
NAMES = {name.lower().replace(" ", ""): name for name in _NAMES}


def region_name(code: str) -> str:
    return NAMES.get(code, code)
