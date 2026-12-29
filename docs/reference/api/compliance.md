---
icon: lucide/shield-check
---

# Compliance API

The endpoints behind [Compliance](../../features/compliance.md). Every field with its type is in the
[OpenAPI reference](../api.md) on your own Danbyte. This page has the rules and limits that one can't say.

Reading needs *view* on compliance rules.

| Call | What it does |
|---|---|
| `/api/compliance-rules/` | Rules. `scope` and `condition` are [trees](#expression-trees), `null` for none. `refs` names what they point at |
| `POST /api/compliance-rules/draft/` | [A rule with names](#draft), checked and tested. Saves nothing |
| `POST /api/compliance-rules/preview/` | Tests a rule without saving it. At most 25 objects of each type as a sample |
| `POST /api/compliance-rules/try-config/` | Tries a rule on [configurations](#configurations) on one device. Saves nothing |
| `GET /api/compliance-rules/<id>/config-lines/?object_type=…&object_id=…` | The lines such a rule found on one device |
| `GET /api/compliance/fields/?object_types=…` | The fields and operators for these types. `config_needs` says what you lack for a rule on configurations |
| `POST /api/compliance/installed/` | What is on your hosts now, at most 50, with `hosts` for each. With `search` it gives names, without it versions |
| `GET /api/compliance/summary/` | The overview: totals, one row for each rule, and `top_offenders` |
| `GET /api/compliance/evaluate/` | The violations, 5,000 at most. Filters below |
| `GET /api/compliance-rules/<id>/violations/` | The objects that fail one rule |
| `GET /api/compliance-rules/<id>/results/` | Results of a [check on connections](../../features/compliance/checks.md#connections) or a rule on [software](../../features/compliance/software.md). `state` is `failed`, `unknown` or `passed` |
| `GET /api/compliance/run/`, `POST /api/compliance/run/` | How the background run stands, and asking for one |
| `GET /api/compliance/objects/<type>/<id>/` | The rules one object fails now. The type is `device`, `virtualmachine`, `prefix`, `ipaddress`, `vlan`, `vrf` or `site`. It also needs *view* on it |
| `GET /api/compliance/devices/<id>/` | The same for a device |
| `GET /api/compliance/packs/`, `GET /api/compliance/packs/<key>/` | Rule packs, and what each rule would find. Saves nothing |
| `POST /api/compliance/packs/<key>/` | `add` with keys of rules, `update: true` to take what is new |
| `GET /api/compliance/places/` | [What is what](../../features/compliance.md#what-is-what): the roles and statuses that packs mean. `state` is `chosen`, `none`, `used` (from rules added before), `guess` or `missing` |
| `PUT /api/compliance/places/` | `{"places": {"access-switches": {"ids": […]}, "uplink-switches": {"none": true}}}`. `changes` has the rules that change with it. `dry_run: true` saves nothing |
| `POST /api/compliance/triage/` | `action`, `items`, `until` and `note` |

- `evaluate/` can be narrowed with `severity`, `object_type`, `rule`, `object`, `site`, `tag`, `state` and `q`. The
  totals stay whole.
- On a rule, `error` says why it is broken, and `not_checked` why there was nothing to judge.
- `fail_tag_ids` and `pass_tag_ids` are the tags that a device or virtual machine has while it fails or passes the rule. They need *change* on tags and on
  those hosts.
- `fail_tagged` and `pass_tagged` are how many hosts have those tags, of those you may view. They are `null` without such a tag.
- `action` is `acknowledge`, `snooze` (needs `until`) or `clear`, for 1,000 items at most. All are done or none.

## Configurations {#configurations}

A rule with `check_type` `config` has `config_has`, `config_has_not`, `config_block`, `config_block_if` and
`config_regex`. See [Rules on configurations](../../features/compliance/configuration.md). A line with a password or key
is refused, and the answer names its number and not the line.

`try-config` takes `{"rule": {…}, "object_type": "device", "object_id": "…"}`. `config-lines` answers in the same way,
without `present` and `in_scope`.

| Field | |
|---|---|
| `state` | `failed`, `unknown` or `passed`. `detail` has it in words |
| `source`, `config_at` | `oxidized`, `report` (a runner) or `stored`, and from when the configuration is |
| `missing`, `extra`, `present` | Lines that are missing, not allowed and found: `{"in": ["interface Gi1/0/7"], "line": "…", "n": 412}`. At most 20 each. `missing_count`, `extra_count` and `present_count` have the number. A missing line that is there with another value has that one as `now`, and `n` is its number |
| `absent` | Lines of the rule with others under them that are nowhere |
| `blocks` | `{"of": 48, "failed": 2}`, or `null` |
| `in_scope` | Whether the rule is for this device |

`GET /api/compliance/objects/device/<id>/config-marks/` has where all rules fail in one device, by line number. It needs
*view* on compliance rules and *view config* on the device. `virtualmachine` works too.

| Field | |
|---|---|
| `text_id` | The text the numbers are for. The answers with a configuration have a `text_id` as well: use the numbers only when both are the same |
| `source`, `why` | Whose newest text is checked, and why there is nothing to say of it |
| `unknown` | How many rules nobody can tell of |
| `rules` | The rules that fail: `id`, `name`, `severity` and the fields below |
| `extra` | Lines that aren't allowed: `[149, 153]` |
| `under` | Lines with something missing under them: `[[43, [0]]]`, the line and which of `texts` |
| `other` | Lines that are there with another value: `[[45, [1]]]`, the line and which of `texts` it must be. The missing line is in `under` or `top` as well |
| `top` | Which of `texts` are missing and have no line they belong under |
| `texts` | The missing lines: `{"in": [], "line": "spanning-tree portfast"}` |
| `more` | There are more than 1,000 |

Passwords and keys are `•••`. For such a rule, `preview` has `with_config`, how many have a configuration, and `first`,
the first of them. `results` has `waiting`.

## Trees {#expression-trees}

```json
{"kind": "group", "op": "and", "terms": [
  {"kind": "cmp", "field": "role", "cmp": "in", "values": ["<role id>"]},
  {"kind": "cmp", "field": "name", "cmp": "matches", "value": "^srv-"},
  {"kind": "empty", "field": "cf.owner", "negated": true}
]}
```

`cmp` is `=`, `!=`, `~`, `!~`, `>`, `<`, `>=`, `<=`, `matches` or `not_matches` with a `value`, or `in` or `not_in` with
`values`.

| Limit | |
|---|---:|
| Groups in groups | 3 |
| Conditions in a tree | 50 |
| Values in a condition | 200 |
| Characters in a value | 255 |
| Size of a tree | 16 KB |

A wrong tree is refused with 400, and the `path` of each fault. Every id must belong to the tenant and be one that you
may view.

### Software, services and ports {#has}

```json
{
  "kind": "has",
  "field": "package",
  "negated": true,
  "match": {
    "names": ["PostgreSQL*"],
    "version": {"cmp": "lte", "value": "14"}
  }
}
```

- `field` is `package`, `software`, `service`, `port`, `antivirus`, `dotnet`, `windows_role`, `last_update` or `interface`.
- `negated: true` means "is not installed", or "is not open".
- `cmp` is `is`, `is_not`, `lt`, `lte`, `gt`, `gte`, `between` (with `to`) or `unknown`.

| `field` | Parts of `match` |
|---|---|
| `package` | `names`, `version`, `publisher`, `seen_within` in days |
| `software` | `names`, `version`, `applications` and `groups` as ids |
| `service` | `names`, `ports`, `protocol`, `monitored` |
| `port` | `ports`, `products`, `version`, `protocol`, `accepted` |
| `antivirus` | `names`, `on`, `signatures`: older than this many days. An empty `match` is any antivirus |
| `dotnet` | `kind` (`framework`, `runtime`, `aspnet`, `desktop` or `sdk`), `version` |
| `windows_role` | `names` in English, and `else_ports` for hosts whose roles were not read. All of these must be open |
| `last_update` | `days`, 1 to 365. Fits a host whose newest update is older |

At most 20 names and 50 ports.

### Interfaces {#interfaces}

`interface` asks for an interface of a device or a virtual machine. All parts of `match` are about the same one:

| Part | Value |
|---|---|
| `names` | Names, with `*` for any text |
| `link` | `up` or `down`, as SNMP last read it |
| `cable`, `enabled`, `lag` | `true` or `false` |
| `vlans` | VLAN numbers |
| `vlan_refs` | VLANs as ids |
| `vlan_as` | `untagged` or `tagged`, together with a VLAN. Without it: either |
| `mode` | `access`, `tagged` or `tagged-all` |
| `types`, `speeds` | Interface types, and speeds such as `10G` |
| `vrfs` | VRFs as ids |
| `peer_roles` | Device roles as ids: what the cable leads to, through patch panels too |
| `addresses` | Addresses or prefixes, such as `10.0.10.0/24` |
| `address_status` | Statuses as ids |
| `address_state` | `up` or `down` in monitoring |

An interface of a virtual machine has no `cable`, `types`, `lag` or `peer_roles`.

How many there have to be:

| `match` has | It is true for a host with |
|---|---|
| Nothing more | One such interface, or more |
| `at_least: 2` | Two or more |
| `must: {…}` | Every such interface as `must` says. It takes the same parts |

Every interface named Gi1/0/* must have its link up:

```json
{
  "kind": "has",
  "field": "interface",
  "negated": false,
  "match": {"names": ["Gi1/0/*"], "must": {"link": "up"}}
}
```

You need *view* on interfaces, and on IP addresses for the parts about an address. `peer_roles` also counts devices you
can't see: it tells that one with that role is connected, never which. In the answer of `preview/`, `notes`
says how old the links are, and how many hosts have no interface with that name.

## A rule with names {#draft}

`draft/` takes a rule that has names where a rule has ids, such as `VLAN 10 Users at Aarhus`. Send
`{"rule": {…}, "id": null}`, with the `id` of a rule that you change. You need the right to save the rule.

| In the answer | |
|---|---|
| `ok` | Whether it could be saved like this |
| `body` | The rule with ids, to send to `/api/compliance-rules/` |
| `refs` | The names and colours of those ids |
| `problems` | `path` and `detail` of what is wrong. When a name fits several records or none, `options` has what there is |
| `preview` | The same as `preview/`, when it is ok |
| `new_tags` | Tags the rule should set and that don't exist: `name`, `field` and `step`. They are left out of `body` |
| `may_add_tags` | Whether you may make them |
| `used_tags` | An existing tag that was taken for nearly the same name: `asked` and `tag` |
| `open` | What the rule still needs. The rest of `body` is right |

Only records that you can view are found. `/api/tag-rules/draft/` does the same for a tag rule.

## Filters in the address of the page {#filters-live-in-the-url}

The page keeps its filters in its address, so you can bookmark or send it:

```text
/compliance?tab=violations&severity=critical,warning&type=device&state=open
```

Others are `q`, `rule`, `device`, `site` (`none` for no site), `tag` and `group=rule`. On the overview: `rq`,
`failing=1` and `by=severity` or `by=type`.
