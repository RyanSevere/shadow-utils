#!/usr/bin/env python3
################################################################################
# File: sources.py
# Path: {PROJECT_ROOT}/python/shadow_utils/capmap/sources.py
# Created by: Ryan Severe
# Created: 2026-12-14
# Last Updated: 2026-12-18
# Description: The outside world of the capability-map engine: the source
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
SEARCH_PAGE_SIZE = 100
SEARCH_LIMIT = 1000  # GitHub search returns no more than this many results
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
class UnplacedTicket:
    ref: str
    title: str
    url: str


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


class UnplacedSource(Protocol):
    def open_for(self, key: str) -> list[UnplacedTicket]:
        """The open tickets marked for the product `key`. The source holds the
        label prefix. Raises SourceError when it cannot find out."""
        ...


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
    unplaced: UnplacedSource | None = None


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


def _graphql_answer(url: str, query: str, variables: dict | None, token: str, timeout_s: float) -> dict:
    """One GraphQL POST. Returns the answer as a JSON object, raises SourceError otherwise."""
    payload: dict = {"query": query}
    if variables is not None:
        payload["variables"] = variables
    answer = _json(url, timeout_s=timeout_s, token=token, body=json.dumps(payload).encode())
    if not isinstance(answer, dict):
        raise SourceError(f"{url}: answer is not a JSON object")
    return answer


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
            answer = _graphql_answer(self._url, query, None, self._token, self._timeout_s)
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


_SEARCH_QUERY = """\
query($q: String!, $after: String) {
  search(query: $q, type: ISSUE, first: 100, after: $after) {
    issueCount
    pageInfo { hasNextPage endCursor }
    nodes { ... on Issue { number title url repository { nameWithOwner } } }
  }
}
"""

_MAX_SEARCH_PAGES = SEARCH_LIMIT // SEARCH_PAGE_SIZE + 1


class GitHubUnplaced:
    """Lists the open issues of one owner that carry a label, through GitHub GraphQL search."""

    def __init__(
        self,
        token: str,
        owner: str,
        prefix: str,
        base_url: str = "https://api.github.com",
        timeout_s: float = DEFAULT_TIMEOUT_S,
    ):
        self._token = token
        self._owner = owner
        self._prefix = prefix
        self._url = base_url.rstrip("/") + "/graphql"
        self._timeout_s = timeout_s

    def open_for(self, key: str) -> list[UnplacedTicket]:
        return self.open_labelled(self._prefix + key)

    def open_labelled(self, label: str) -> list[UnplacedTicket]:
        if '"' in label or "\\" in label or any(ord(ch) < 32 for ch in label):
            raise SourceError("label cannot be searched: it has a quote, backslash or control character")
        search = f'user:{self._owner} is:issue is:open label:"{label}"'
        found: dict[str, UnplacedTicket] = {}
        cursors: set[str] = set()
        after: str | None = None
        for page in range(_MAX_SEARCH_PAGES):
            result = self._page(search, after)
            if page == 0:
                count = result.get("issueCount")
                if not isinstance(count, int) or isinstance(count, bool) or count < 0:
                    raise SourceError(f"{self._url}: search answer has no issueCount")
                if count > SEARCH_LIMIT:
                    raise SourceError(f"{self._url}: {count} matches; GitHub search returns at most {SEARCH_LIMIT}")
            nodes = result.get("nodes")
            if not isinstance(nodes, list):
                raise SourceError(f"{self._url}: search answer has no nodes")
            for item in nodes:
                ticket = self._ticket(item)
                found.setdefault(ticket.ref.casefold(), ticket)
            info = result.get("pageInfo")
            if not isinstance(info, dict) or not isinstance(info.get("hasNextPage"), bool):
                raise SourceError(f"{self._url}: search answer has no pageInfo")
            if not info["hasNextPage"]:
                return list(found.values())
            cursor = info.get("endCursor")
            if not isinstance(cursor, str) or not cursor or cursor in cursors:
                raise SourceError(f"{self._url}: search paging did not advance")
            cursors.add(cursor)
            after = cursor
        raise SourceError(f"{self._url}: search paging did not end")

    def _page(self, search: str, after: str | None) -> dict:
        answer = _graphql_answer(self._url, _SEARCH_QUERY, {"q": search, "after": after}, self._token, self._timeout_s)
        errors = answer.get("errors")
        if errors:
            messages = errors if isinstance(errors, list) else [errors]
            text = "; ".join(
                str(e.get("message", "error")) if isinstance(e, dict) else str(e) for e in messages
            )
            raise SourceError(f"{self._url}: GraphQL error: {_scrub(text, self._token)}")
        data = answer.get("data")
        result = data.get("search") if isinstance(data, dict) else None
        if not isinstance(result, dict):
            raise SourceError(f"{self._url}: GraphQL answer has no search result")
        return result

    def _ticket(self, item: object) -> UnplacedTicket:
        try:
            number = item["number"]  # type: ignore[index]
            title = item["title"]  # type: ignore[index]
            url = item["url"]  # type: ignore[index]
            repo = item["repository"]["nameWithOwner"]  # type: ignore[index]
        except (KeyError, TypeError):
            raise SourceError(f"{self._url}: a search result is missing its number, title, url or repository") from None
        ref = f"{repo}#{number}"
        if (
            not isinstance(number, int)
            or isinstance(number, bool)
            or number < 1
            or not isinstance(title, str)
            or not isinstance(url, str)
            or not isinstance(repo, str)
            or not REF_RE.match(ref)
        ):
            raise SourceError(f"{self._url}: a search result has the wrong shape")
        return UnplacedTicket(ref, title, url)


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
    prefix = os.environ.get("CAPMAP_TICKET_LABEL_PREFIX", "").strip()
    return Sources(
        tickets=GitHubTickets(token, owner, int(number_text)),
        repo=GitHubRepo(token),
        prom=PrometheusSource(prom_url),
        http=UrllibHttp(),
        unplaced=GitHubUnplaced(token, owner, prefix) if prefix else None,
    )
