# shadow-utils

Shared utility libraries, installable as packages and pinned by tag. There are two packages in this repository, one per language, versioned together:

```
python/         the Python package (distribution name shadow-utils, import name shadow_utils)
typescript/     the TypeScript package (npm name shadow-utils)
```

- `shadow_utils.secrets` (Python) and `secrets` exported from `shadow-utils` (TypeScript): a secrets resolver with a TTL cache. The contract is below.
- `shadow_utils.capmap` (Python only): a capability-map engine. `python -m shadow_utils.capmap MAP.toml [MAP.toml ...]` loads each TOML map, evaluates its probes and prints a JSON array of documents on stdout. It exits 0 on a run, 2 on a map that fails to load and 1 on missing configuration. An unknown probe result is never counted as a pass.

## Install

A version is a tag `vX.Y.Z`. Nothing floats on the default branch, so a consumer always pins a tag. Nothing is published to PyPI or npm, and installing needs no account and no token.

Python, 3.11 or later, no runtime dependencies:

```
pip install "git+https://github.com/RyanSevere/shadow-utils.git@v0.1.0#subdirectory=python"
```

TypeScript. npm cannot install from a subfolder of a git repository, so the package is attached to each GitHub release as a tarball and installed by URL:

```
npm install https://github.com/RyanSevere/shadow-utils/releases/download/v0.1.0/shadow-utils-0.1.0.tgz
```

`shadow_utils.__version__` reports the installed version, or `0+unknown` when the package is not installed (for example when running from a source checkout).

## Secrets contract

Both languages implement the same behaviour. Python is synchronous and thread-safe; TypeScript is asynchronous, and `require` is exported as `require_` because `require` is reserved in CommonJS interop.

**Configure first.** `configure(host, project_id, environment, ttl_seconds, backend)` in Python, and `configure({ host, projectId, environment, ttlSeconds, backend })` in TypeScript. Any read before `configure` raises `ConfigurationError`. Calling `configure` again clears every cached value. `reset()` drops all configuration and cache, and is meant for tests.

**The backend has no default.** `backend` is either the name `"env"` or a function that takes a path and returns a mapping of key to value (a promise of one, in TypeScript). Any other name raises `ConfigurationError`. The library names no secrets product: an adapter for one is a function the caller supplies, and owns its own authentication.

**The `env` backend** reads the process environment. For a path, the prefix is the path with leading and trailing slashes removed, `/` and `-` replaced by `_`, upper-cased, followed by `__`. The variable `PROD_DB__PASSWORD` is the key `PASSWORD` at the path `prod/db`. It is refused when `environment` is `production` or `prod` (case-insensitive, whitespace ignored): production secrets do not come from whatever happens to be in the process environment.

**Reads.**

| Python | TypeScript | Returns |
|---|---|---|
| `get_all(path)` | `getAll(path)` | A copy of every secret under the path |
| `get(path, key)` | `get(path, key)` | One value, or `None` / `undefined` when absent |
| `require(path, key)` | `require_(path, key)` | One value, or raises `SecretNotFound` when it is absent **or empty** |

An empty value counts as absent for `require`: a blank credential otherwise fails later, further from the cause.

**TTL cache.** Each path is cached for `ttl_seconds` after its fetch. Within that time a read returns the cached copy. After it, or on the first read, the path is fetched again. Callers get copies, so mutating a result never changes the cache.

**Single flight.** Concurrent first reads of one path run exactly one fetch; the others wait for it. A slow path does not block reads of other paths.

**Collisions fail loudly.** If a key is served by two different paths, the second fetch raises `CollisionError` naming both paths, rather than letting one silently overwrite the other.

**Errors.** `SecretsError` is the base of `ConfigurationError`, `SecretNotFound` and `CollisionError`.

**Diagnostics.** Python logs through the `logging` module under `shadow_utils.secrets`; TypeScript prints to the console only when `SHADOW_UTILS_DEBUG` is set. Diagnostics name paths and key names, never values.

**Not implemented.** A disk-persisted cache for secrets marked local is not implemented; see #2.

## TV contract (Python)

`shadow_utils.tv` drives an Android TV over adb, with no product named in its code and standard library only. One `Tv` object is one TV: `Tv(Adb("host:5555"), profile)`, with the parts `tv.power`, `tv.keys`, `tv.apps`, `tv.settings`, `tv.kiosk`, `tv.screen` and `tv.message`. The `adb` binary is run with an explicit timeout on every call and `-s <serial>` on every device command; the runner is injectable, so tests use a fake adb and never a TV.

**Unknown is a value.** Every read returns a `Reading`. A failed or unparseable read has the value `UNKNOWN` and a `reason` holding the raw output, never `asleep`, an empty string or a default. Other markers are `UNSET` (a setting that is not set), `NONE` (no app resumed, normal while asleep), `AWAKE` and `ASLEEP`. Writes raise `TvError`, naming the command, the exit code and the output.

**Connect is judged on text.** `adb connect` exits 0 even when it fails, so `connect()` succeeds only on `connected to` or `already connected to`.

**The profile.** A `DeviceProfile` is the only place a product appears, and a missing or empty field is refused at construction, naming it. The exceptions are `allowed_apps` and `allowed_settings`, where an empty list is accepted and allows nothing.

- `launcher_package`: the home-screen package.
- `kiosk_component`: the kiosk browser's `package/.Activity`, the target of every page load.
- `kiosk_settings_path`: the absolute device path of the kiosk's settings file.
- `allowed_keys`: key names `press` may send, such as `KEYCODE_DPAD_UP`.
- `allowed_apps`: packages `open` may start. An empty list allows nothing.
- `allowed_settings`: `namespace/key` entries `put` and `delete` may change, in `system`, `secure` or `global`. An empty list allows nothing.

An action outside an allowlist is refused before adb is called. There is no install, uninstall, enable or disable.

**Messages.** `tv.message.show(text, minutes)` wakes the TV, loads the packaged page in the kiosk and confirms it by pixel. Text is 1 to 280 characters and minutes 1 to 120. The page's colour is the signal: navy while showing, black once dismissed, near-black blue once timed out. `watch(minutes)` polls to `dismissed`, `timed_out`, `tv_off`, `left` or `failed`, and `restore(before, outcome)` puts the TV back as `capture()` found it. A second `show` replaces the first; recording it as replaced is the caller's job. One call at a time per TV is the caller's job too.

## Tests

From the repository root:

```
python -B -m unittest discover -s python/tests
(cd typescript && npm ci && npm test)
```

## Releasing

A release is a commit that bumps the version in both `python/pyproject.toml` and `typescript/package.json`, plus a tag `vX.Y.Z` on that commit. A test fails when the two versions differ. The TypeScript tarball is made with `(cd typescript && npm pack)` and attached to the GitHub release for the tag.

## Contributing: turn on the push hook

This repository is public, and every push is checked for strings that must not be published. Turn the hook on in each clone:

```
git config core.hooksPath githooks/self
(cd typescript && npm ci)
```

The hook reads its denylist from `$HOME/.config/shadow-utils/leak-denylist`; a missing or empty list refuses the push. On a push of a branch it also requires a clean working tree with the pushed branch checked out, then runs the Python tests, builds the Python wheel, runs the TypeScript tests, and builds and dry-run packs the TypeScript package. A clone without `core.hooksPath` set pushes ungated; CI runs the leak check as a backstop.

## Licence

MIT. See `LICENSE`.
