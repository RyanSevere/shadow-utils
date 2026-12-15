#!/usr/bin/env python3
################################################################################
# File: sources.py
# Path: {PROJECT_ROOT}/python/shadow_utils/capmap/sources.py
# Created by: Ryan Severe
# Created: 2026-12-14
# Last Updated: 2026-12-14
# Description: The outside world of the capability-map engine: the four source
#              protocols, their data types and errors, the GitHub, Prometheus
#              and urllib implementations, and sources_from_env. Every call has
#              a timeout, and no error text carries the token.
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


import base64
import binascii
import http.client
import json
import os
import re
import ssl
import threading
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, Protocol

from .model import REF_RE

DEFAULT_TIMEOUT_S = 10
GRAPHQL_BATCH = 15
_USER_AGENT = "shadow-utils-capmap"


class SourceError(Exception):
    """Could not find out. The message names the address and the status or
    error, never the token."""


class CertError(SourceError):
    """The server's certificate is not trusted."""


class ConfigurationError(Exception):
    """A required CAPMAP_ environment variable is missing, empty or malformed."""


@dataclass(frozen=True)
class Ticket:
    state: str
    state_reason: str | None
    on_board: bool
    status: str | None
    goal: str | None
    milestone: str | None


@dataclass(frozen=True)
class Target:
    job: str
    instance: str
    health: str


@dataclass(frozen=True)
class RepoSnapshot:
    """The blob paths of one repository at one tree, and a way to read them.

    `reader` maps a path to its bytes and may raise SourceError."""

    paths: frozenset[str]
    reader: Callable[[str], bytes] | None = field(default=None, repr=False, compare=False)

    def read(self, path: str) -> bytes:
        if path not in self.paths:
            raise SourceError(f"{path}: not a blob in this snapshot")
        if self.reader is None:
            raise SourceError(f"{path}: this snapshot cannot read blobs")
        return self.reader(path)


class TicketSource(Protocol):
    def fetch(self, refs: list[str]) -> dict[str, "Ticket | SourceError"]: ...


class RepoSource(Protocol):
    def snapshot(self, repo: str) -> RepoSnapshot: ...


class PromSource(Protocol):
    def targets(self) -> list[Target]: ...


class HttpSource(Protocol):
    def get(self, url: str) -> int: ...


@dataclass(frozen=True)
class Sources:
    tickets: TicketSource
    repo: RepoSource
    prom: PromSource
    http: HttpSource


def _scrub(text: str, token: str | None) -> str:
    return text.replace(token, "***") if token else text


def _release(response) -> None:
    """Close a response, tolerating one that never had a body (HTTPError with no fp)."""
    try:
        response.close()
    except (OSError, AttributeError):
        pass


def _request(
    url: str,
    *,
    timeout_s: float,
    token: str | None = None,
    body: bytes | None = None,
    accept: str = "application/json",
) -> bytes:
    """One HTTP call. Returns the body of a 2xx answer, raises SourceError otherwise."""
    request = urllib.request.Request(url, data=body, method="POST" if body is not None else "GET")
    request.add_header("Accept", accept)
    request.add_header("User-Agent", _USER_AGENT)
    if body is not None:
        request.add_header("Content-Type", "application/json")
    if token:
        request.add_unredirected_header("Authorization", f"Bearer {token}")
    try:
        response = urllib.request.urlopen(request, timeout=timeout_s)
    except urllib.error.HTTPError as exc:
        _release(exc)
        raise SourceError(f"{url}: HTTP {exc.code}") from None
    except urllib.error.URLError as exc:
        raise SourceError(f"{url}: {_scrub(str(exc.reason), token)}") from None
    except (OSError, http.client.HTTPException) as exc:
        raise SourceError(f"{url}: {_scrub(str(exc) or type(exc).__name__, token)}") from None
    try:
        status = response.status
        if not 200 <= status < 300:
            raise SourceError(f"{url}: HTTP {status}")
        return response.read()
    except (OSError, http.client.HTTPException) as exc:
        raise SourceError(f"{url}: {_scrub(str(exc) or type(exc).__name__, token)}") from None
    finally:
        response.close()


def _json(url: str, **kw) -> object:
    raw = _request(url, **kw)
    try:
        return json.loads(raw)
    except ValueError:
        raise SourceError(f"{url}: answer is not JSON") from None


_TICKET_BLOCK = """\
r{i}: repository(owner: "{owner}", name: "{name}") {{
  issue(number: {number}) {{
    state
    stateReason
    milestone {{ title }}
    projectItems(first: 20) {{
      nodes {{
        project {{ number owner {{ ... on User {{ login }} ... on Organization {{ login }} }} }}
        status: fieldValueByName(name: "Status") {{ ... on ProjectV2ItemFieldSingleSelectValue {{ name }} }}
        goal: fieldValueByName(name: "Goal") {{ ... on ProjectV2ItemFieldTextValue {{ text }} }}
      }}
    }}
  }}
}}
"""


class GitHubTickets:
    """Reads issues and their board fields through GitHub GraphQL."""

    def __init__(
        self,
        token: str,
        board_owner: str,
        board_number: int,
        base_url: str = "https://api.github.com",
        timeout_s: float = DEFAULT_TIMEOUT_S,
    ):
        self._token = token
        self._board_owner = board_owner.casefold()
        self._board_number = board_number
        self._url = base_url.rstrip("/") + "/graphql"
        self._timeout_s = timeout_s

    def fetch(self, refs: list[str]) -> dict[str, "Ticket | SourceError"]:
        out: dict[str, Ticket | SourceError] = {}
        valid = []
        for ref in refs:
            if REF_RE.match(ref):
                valid.append(ref)
            else:
                out[ref] = SourceError(f"{ref}: not of the form owner/repo#n")
        for start in range(0, len(valid), GRAPHQL_BATCH):
            out.update(self._batch(valid[start : start + GRAPHQL_BATCH]))
        return out

    def _batch(self, refs: list[str]) -> dict[str, "Ticket | SourceError"]:
        blocks = []
        for i, ref in enumerate(refs):
            match = REF_RE.match(ref)
            owner, name, number = match.groups()
            blocks.append(_TICKET_BLOCK.format(i=i, owner=owner, name=name, number=number))
        query = "query {\n" + "".join(blocks) + "}"
        try:
            answer = _json(
                self._url,
                timeout_s=self._timeout_s,
                token=self._token,
                body=json.dumps({"query": query}).encode(),
            )
            if not isinstance(answer, dict):
                raise SourceError(f"{self._url}: answer is not a JSON object")
            errors = answer.get("errors") or []
            if not isinstance(errors, list):
                raise SourceError(f"{self._url}: errors entry is not a list")
            by_alias: dict[str, list[str]] = {}
            for entry in errors:
                path = entry.get("path") if isinstance(entry, dict) else None
                message = str(entry.get("message", "error")) if isinstance(entry, dict) else str(entry)
                if not path or not isinstance(path, list):
                    raise SourceError(f"{self._url}: GraphQL error: {_scrub(message, self._token)}")
                by_alias.setdefault(str(path[0]), []).append(_scrub(message, self._token))
            data = answer.get("data")
            if not isinstance(data, dict):
                raise SourceError(f"{self._url}: GraphQL answer has no data")
        except SourceError as exc:
            return {ref: exc for ref in refs}
        out: dict[str, Ticket | SourceError] = {}
        for i, ref in enumerate(refs):
            alias = f"r{i}"
            if alias in by_alias:
                out[ref] = SourceError(f"{ref}: GraphQL error: {'; '.join(by_alias[alias])}")
                continue
            try:
                out[ref] = self._ticket(data[alias]["issue"])
            except (KeyError, TypeError, AttributeError):
                out[ref] = SourceError(f"{ref}: not in the GraphQL answer")
        return out

    def _ticket(self, issue: dict) -> Ticket:
        state = issue["state"]
        reason = issue.get("stateReason")
        if not isinstance(state, str) or not (reason is None or isinstance(reason, str)):
            raise TypeError("state")
        milestone = (issue.get("milestone") or {}).get("title")
        on_board, status, goal = False, None, None
        for item in issue["projectItems"]["nodes"]:
            project = item["project"]
            owner = (project.get("owner") or {}).get("login")
            if project.get("number") == self._board_number and isinstance(owner, str) and (
                owner.casefold() == self._board_owner
            ):
                on_board = True
                status = (item.get("status") or {}).get("name")
                goal = (item.get("goal") or {}).get("text")
                break
        return Ticket(state, reason, on_board, status, goal, milestone)


class GitHubRepo:
    """Reads a repository's default-branch tree and its blobs from the GitHub REST API."""

    def __init__(self, token: str, base_url: str = "https://api.github.com", timeout_s: float = DEFAULT_TIMEOUT_S):
        self._token = token
        self._base = base_url.rstrip("/")
        self._timeout_s = timeout_s

    def _get(self, path: str) -> dict:
        answer = _json(self._base + path, timeout_s=self._timeout_s, token=self._token)
        if not isinstance(answer, dict):
            raise SourceError(f"{self._base}{path}: answer is not a JSON object")
        return answer

    def snapshot(self, repo: str) -> RepoSnapshot:
        info = self._get(f"/repos/{repo}")
        branch = info.get("default_branch")
        if not isinstance(branch, str) or not branch:
            raise SourceError(f"{self._base}/repos/{repo}: no default_branch in the answer")
        tree_path = f"/repos/{repo}/git/trees/{urllib.parse.quote(branch, safe='/')}?recursive=1"
        tree = self._get(tree_path)
        if tree.get("truncated"):
            raise SourceError(f"{self._base}{tree_path}: tree truncated")
        entries = tree.get("tree")
        if not isinstance(entries, list):
            raise SourceError(f"{self._base}{tree_path}: no tree in the answer")
        shas: dict[str, str] = {}
        for entry in entries:
            if isinstance(entry, dict) and entry.get("type") == "blob":
                path, sha = entry.get("path"), entry.get("sha")
                if isinstance(path, str) and isinstance(sha, str):
                    shas[path] = sha
        cache: dict[str, bytes] = {}
        lock = threading.Lock()

        def reader(path: str) -> bytes:
            sha = shas[path]
            with lock:
                if sha in cache:
                    return cache[sha]
            blob = self._get(f"/repos/{repo}/git/blobs/{sha}")
            try:
                if blob.get("encoding") != "base64":
                    raise ValueError("encoding")
                data = base64.b64decode(blob["content"])
            except (KeyError, TypeError, ValueError, binascii.Error):
                raise SourceError(f"{self._base}/repos/{repo}/git/blobs/{sha}: not a base64 blob") from None
            with lock:
                cache[sha] = data
            return data

        return RepoSnapshot(frozenset(shas), reader)


class PrometheusSource:
    """Reads the active scrape targets of a Prometheus server."""

    def __init__(self, base_url: str, timeout_s: float = DEFAULT_TIMEOUT_S):
        self._url = base_url.rstrip("/") + "/api/v1/targets?state=active"
        self._timeout_s = timeout_s

    def targets(self) -> list[Target]:
        answer = _json(self._url, timeout_s=self._timeout_s)
        if not isinstance(answer, dict) or answer.get("status") != "success":
            raise SourceError(f"{self._url}: Prometheus did not answer success")
        try:
            out = []
            for item in answer["data"]["activeTargets"]:
                labels = item["labels"]
                out.append(Target(str(labels["job"]), str(labels.get("instance", "")), str(item["health"])))
            return out
        except (KeyError, TypeError, AttributeError):
            raise SourceError(f"{self._url}: unexpected targets answer") from None


class UrllibHttp:
    """A certificate-verifying GET that reports the final status code."""

    def __init__(self, timeout_s: float = DEFAULT_TIMEOUT_S):
        self._timeout_s = timeout_s

    def get(self, url: str) -> int:
        context = ssl.create_default_context()
        request = urllib.request.Request(url, method="GET")
        request.add_header("User-Agent", _USER_AGENT)
        try:
            response = urllib.request.urlopen(request, timeout=self._timeout_s, context=context)
        except urllib.error.HTTPError as exc:
            code = exc.code
            _release(exc)
            return code
        except ssl.SSLCertVerificationError as exc:
            raise CertError(f"{url}: certificate not trusted ({exc})") from None
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, ssl.SSLCertVerificationError):
                raise CertError(f"{url}: certificate not trusted ({exc.reason})") from None
            raise SourceError(f"{url}: {exc.reason}") from None
        except (OSError, http.client.HTTPException) as exc:
            raise SourceError(f"{url}: {exc or type(exc).__name__}") from None
        try:
            return response.status
        finally:
            response.close()


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ConfigurationError(f"{name} is required and is missing or empty")
    return value


def sources_from_env() -> Sources:
    """Build the shipped sources from the CAPMAP_ environment variables."""
    token = _required("CAPMAP_GITHUB_TOKEN")
    owner = _required("CAPMAP_BOARD_OWNER")
    number_text = _required("CAPMAP_BOARD_NUMBER")
    if not re.fullmatch(r"[0-9]+", number_text) or int(number_text) < 1:
        raise ConfigurationError("CAPMAP_BOARD_NUMBER must be a positive integer")
    prom_url = _required("CAPMAP_PROM_URL")
    if not re.fullmatch(r"https?://[^/\s]+\S*", prom_url):
        raise ConfigurationError("CAPMAP_PROM_URL must be an http:// or https:// URL")
    return Sources(
        tickets=GitHubTickets(token, owner, int(number_text)),
        repo=GitHubRepo(token),
        prom=PrometheusSource(prom_url),
        http=UrllibHttp(),
    )
