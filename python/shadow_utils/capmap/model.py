#!/usr/bin/env python3
################################################################################
# File: model.py
# Path: {PROJECT_ROOT}/python/shadow_utils/capmap/model.py
# Created by: Ryan Severe
# Created: 2026-12-14
# Last Updated: 2026-12-14
# Description: The capability-map file model. load_map reads one TOML map and
#              validates every table: allowed keys, types, references, the
#              component graph and each probe kind. Any fault raises MapError
#              naming the table and the key.
################################################################################
# ===========================================================================
#
#
#            "~,
#                *m,
#                   *9m;
#                       *%pg
#                          "YRWu
#                              *9$&w
#                                  *R$&w
#   ;j]@@W;                   *w,      79&&w;
#   :|*%MT"                     7&&w,      ?78BWw
# . ,|*       -p     ~            *R$$$gw,     '*MU@m,
#            =W/?*%NMWgw             *T&$F ,@w;     "*4[%m,
#              7R$$$$$$$$g          yg$$Gg$@@Hh!j ,w     "*w|j=,
#       ..     ]K@ww[T$Fff            >*MB&&@@Hh ]hk{!!~^     "*v'
#          '|;, *M@@&&$P                 $$&@HHH\  ` ;w,,   ,~""
#            "|jj]]%@F"                  ]$@@H, ;*M%P)a$$C  c
#           . :|j[M"                     ]@@HHr TfR4&$NE*,/~<'
#             `!||j]@@@A`                ]@@Hh~ *TT"" "* ^ r  '~
#                *ojKM"                  l@Hh~  "*|"'   /        `
#                                        @HHkC ,;!"
#                                       ]HHhr/|!"'
#                                       #Hhr!||"
#                             ,@r       hkr!||'
#                                      [k{|!"
#                                     (r!!"        r
#                                     !!"        r
#                                      ";      /
#                                             '
#                                            '
# ===========================================================================


import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_NAME = r"[A-Za-z0-9_.-]+"
REPO_RE = re.compile(rf"^{_NAME}/{_NAME}$")
REF_RE = re.compile(rf"^({_NAME})/({_NAME})#([1-9][0-9]*)$")


class MapError(Exception):
    """A map file is malformed; the message names the table and the key."""


@dataclass(frozen=True)
class Product:
    key: str
    name: str
    question: str
    stages: list[str]


@dataclass(frozen=True)
class Component:
    id: str
    name: str
    needs: list[str]


@dataclass(frozen=True)
class Capability:
    stage: str
    component: str
    name: str
    optional: bool
    ticket_only: str | None
    probes: list[dict]


@dataclass(frozen=True)
class Link:
    to: str
    label: str


@dataclass(frozen=True)
class MapFile:
    product: Product
    components: list[Component]
    capabilities: list[Capability]
    links: list[Link]


def _check_keys(table: Any, where: str, required: tuple[str, ...], optional: tuple[str, ...] = ()) -> None:
    if not isinstance(table, dict):
        raise MapError(f"{where}: must be a table")
    for key in table:
        if key not in required and key not in optional:
            raise MapError(f'{where}: key "{key}" is not allowed')
    for key in required:
        if key not in table:
            raise MapError(f'{where}: key "{key}" is required')


def _string(table: dict, where: str, key: str) -> str:
    value = table[key]
    if not isinstance(value, str) or not value.strip():
        raise MapError(f'{where}: key "{key}" must be a non-empty string')
    return value


def _string_list(table: dict, where: str, key: str, *, non_empty: bool = False) -> list[str]:
    value = table[key]
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise MapError(f'{where}: key "{key}" must be a list of non-empty strings')
    if non_empty and not value:
        raise MapError(f'{where}: key "{key}" must not be empty')
    return list(value)


def _string_table(table: dict, where: str, key: str) -> dict[str, str]:
    value = table[key]
    if not isinstance(value, dict) or not all(isinstance(v, str) for v in value.values()):
        raise MapError(f'{where}: key "{key}" must be a table of string to string')
    return dict(value)


def _repo(table: dict, where: str) -> None:
    if not REPO_RE.match(_string(table, where, "repo")):
        raise MapError(f'{where}: key "repo" must be owner/name')


# Allowed keys per probe kind: (required, optional, extra check).
def _check_ticket(p: dict, where: str) -> None:
    if not REF_RE.match(_string(p, where, "ref")):
        raise MapError(f'{where}: key "ref" must be owner/repo#n')


def _check_file(p: dict, where: str) -> None:
    _repo(p, where)
    _string(p, where, "path")


def _check_grep(p: dict, where: str) -> None:
    _repo(p, where)
    _string(p, where, "path")
    if not isinstance(p["pattern"], str):
        raise MapError(f'{where}: key "pattern" must be a string')
    try:
        re.compile(p["pattern"])
    except re.error as exc:
        raise MapError(f'{where}: key "pattern" is not a valid regular expression ({exc})') from exc


def _check_stacks(p: dict, where: str) -> None:
    _repo(p, where)
    _string_table(p, where, "where")
    if "of" in p:
        _string_table(p, where, "of")


def _check_prom(p: dict, where: str) -> None:
    _string(p, where, "job")


def _check_http(p: dict, where: str) -> None:
    if not _string(p, where, "url").startswith("https://"):
        raise MapError(f'{where}: key "url" must start with https://')


_PROBES = {
    "ticket": (("ref",), (), _check_ticket),
    "file": (("repo", "path"), (), _check_file),
    "grep": (("repo", "path", "pattern"), (), _check_grep),
    "stacks": (("repo", "where"), ("of",), _check_stacks),
    "prom": (("job",), (), _check_prom),
    "http": (("url",), (), _check_http),
}


def _probe(probe: Any, where: str) -> dict:
    if not isinstance(probe, dict):
        raise MapError(f"{where}: key \"probes\" must hold tables")
    kind = probe.get("kind")
    if kind is None:
        raise MapError(f'{where}: key "kind" is required')
    if not isinstance(kind, str) or kind not in _PROBES:
        raise MapError(f'{where}: key "kind" must be one of {", ".join(_PROBES)} (got {kind!r})')
    required, optional, check = _PROBES[kind]
    _check_keys(probe, where, ("kind", *required), optional)
    check(probe, where)
    return dict(probe)


def _product(raw: Any) -> Product:
    where = "product"
    _check_keys(raw, where, ("key", "name", "question", "stages"))
    stages = _string_list(raw, where, "stages", non_empty=True)
    if len(set(stages)) != len(stages):
        dupes = sorted({s for s in stages if stages.count(s) > 1})
        raise MapError(f'{where}: key "stages" repeats {dupes}')
    return Product(
        _string(raw, where, "key"), _string(raw, where, "name"), _string(raw, where, "question"), stages
    )


def _components(raw: Any) -> list[Component]:
    if not isinstance(raw, list) or not raw:
        raise MapError('map: at least one [[component]] table is required')
    out: list[Component] = []
    for i, table in enumerate(raw, 1):
        label = f"component #{i}"
        if isinstance(table, dict) and isinstance(table.get("id"), str):
            label = f'component "{table["id"]}"'
        _check_keys(table, label, ("id", "name", "needs"))
        comp = Component(
            _string(table, label, "id"), _string(table, label, "name"), _string_list(table, label, "needs")
        )
        if any(c.id == comp.id for c in out):
            raise MapError(f'{label}: key "id" is a duplicate')
        out.append(comp)
    ids = {c.id for c in out}
    for comp in out:
        for need in comp.needs:
            if need not in ids:
                raise MapError(f'component "{comp.id}": key "needs" names undeclared component "{need}"')
    _check_acyclic(out)
    return out


def _check_acyclic(components: list[Component]) -> None:
    needs = {c.id: c.needs for c in components}
    state: dict[str, int] = {}

    def visit(cid: str, path: list[str]) -> None:
        if state.get(cid) == 2:
            return
        if state.get(cid) == 1:
            ring = " -> ".join([*path[path.index(cid):], cid])
            raise MapError(f'component "{cid}": key "needs" forms a cycle ({ring})')
        state[cid] = 1
        for need in needs[cid]:
            visit(need, [*path, cid])
        state[cid] = 2

    for cid in needs:
        visit(cid, [])


def _capabilities(raw: Any, stages: list[str], components: list[Component]) -> list[Capability]:
    if not isinstance(raw, list) or not raw:
        raise MapError("map: at least one [[capability]] table is required")
    ids = {c.id for c in components}
    out: list[Capability] = []
    for i, table in enumerate(raw, 1):
        label = f"capability #{i}"
        if isinstance(table, dict) and isinstance(table.get("name"), str) and table["name"]:
            label = f'capability "{table["name"]}"'
        _check_keys(
            table, label, ("stage", "component", "name", "probes"), ("optional", "ticket_only")
        )
        name = _string(table, label, "name")
        stage = _string(table, label, "stage")
        if stage not in stages:
            raise MapError(f'{label}: key "stage" names "{stage}", which is not in product stages')
        component = _string(table, label, "component")
        if component not in ids:
            raise MapError(f'{label}: key "component" names undeclared component "{component}"')
        optional = table.get("optional", False)
        if not isinstance(optional, bool):
            raise MapError(f'{label}: key "optional" must be true or false')
        ticket_only = table.get("ticket_only")
        if "ticket_only" in table:
            ticket_only = _string(table, label, "ticket_only")
        probes = table["probes"]
        if not isinstance(probes, list):
            raise MapError(f'{label}: key "probes" must be a list of tables')
        if not probes:
            raise MapError(f'{label}: key "probes" must not be empty')
        checked = [_probe(p, f'{label} probe {n}') for n, p in enumerate(probes, 1)]
        out.append(Capability(stage, component, name, optional, ticket_only, checked))
    for comp in components:
        if not any(c.component == comp.id for c in out):
            raise MapError(f'component "{comp.id}": has no capability')
    return out


def _links(raw: Any) -> list[Link]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise MapError("map: link must be an array of [[link]] tables")
    out = []
    for i, table in enumerate(raw, 1):
        label = f"link #{i}"
        _check_keys(table, label, ("to", "label"))
        out.append(Link(_string(table, label, "to"), _string(table, label, "label")))
    return out


def load_map(path: Path) -> MapFile:
    """Read and validate one map file; raise MapError on any fault."""
    path = Path(path)
    try:
        with path.open("rb") as handle:
            raw = tomllib.load(handle)
    except OSError as exc:
        raise MapError(f"{path}: cannot be read ({exc.strerror or exc})") from exc
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise MapError(f"{path}: not valid TOML ({exc})") from exc
    for key in raw:
        if key not in ("product", "component", "capability", "link"):
            raise MapError(f'map {path}: table "{key}" is not allowed')
    if "product" not in raw:
        raise MapError(f"map {path}: table \"product\" is required")
    product = _product(raw["product"])
    components = _components(raw.get("component"))
    capabilities = _capabilities(raw.get("capability"), product.stages, components)
    return MapFile(product, components, capabilities, _links(raw.get("link")))
