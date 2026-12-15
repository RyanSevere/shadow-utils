////////////////////////////////////////////////////////////////////////////////
// File: secrets.ts
// Path: {PROJECT_ROOT}/typescript/src/secrets.ts
// Created by: Ryan Severe
// Created: 2026-09-19
// Last Updated: 2026-09-19
// Description: Secrets resolver with a TTL cache, an explicit backend selector,
//              per-path namespacing with collision detection, and single-flight
//              fetching. Mirrors the Python module in this repository and
//              the secrets contract in README.md.
////////////////////////////////////////////////////////////////////////////////
// ===========================================================================
//
//
//            "~,
//                *m,
//                   *9m;
//                       *%pg
//                          "YRWu
//                              *9$&w
//                                  *R$&w
//   ;j]@@W;                   *w,      79&&w;
//   :|*%MT"                     7&&w,      ?78BWw
// . ,|*       -p     ~            *R$$$gw,     '*MU@m,
//            =W/?*%NMWgw             *T&$F ,@w;     "*4[%m,
//              7R$$$$$$$$g          yg$$Gg$@@Hh!j ,w     "*w|j=,
//       ..     ]K@ww[T$Fff            >*MB&&@@Hh ]hk{!!~^     "*v'
//          '|;, *M@@&&$P                 $$&@HHH\  ` ;w,,   ,~""
//            "|jj]]%@F"                  ]$@@H, ;*M%P)a$$C  c
//           . :|j[M"                     ]@@HHr TfR4&$NE*,/~<'
//             `!||j]@@@A`                ]@@Hh~ *TT"" "* ^ r  '~
//                *ojKM"                  l@Hh~  "*|"'   /        `
//                                        @HHkC ,;!"
//                                       ]HHhr/|!"'
//                                       #Hhr!||"
//                             ,@r       hkr!||'
//                                      [k{|!"
//                                     (r!!"        r
//                                     !!"        r
//                                      ";      /
//                                             '
//                                            '
// ===========================================================================


export type Secrets = Record<string, string>;
export type Fetcher = (path: string) => Promise<Secrets>;
export type BackendName = "env";

export interface ConfigureOptions {
  host: string;
  projectId: string;
  environment: string;
  ttlSeconds: number;
  backend: BackendName | Fetcher;
}

const PRODUCTION_ENVIRONMENTS = new Set(["production", "prod"]);

// Deliberately not a logging framework. This library is consumed by services
// that each have their own, and a utility that installs one imposes it on all
// of them. Set SHADOW_UTILS_DEBUG to see the diagnostics.
function log(message: string): void {
  if (process.env.SHADOW_UTILS_DEBUG) console.debug(`[shadow-utils/secrets] ${message}`);
}

export class SecretsError extends Error {}

export class ConfigurationError extends SecretsError {}

export class SecretNotFound extends SecretsError {}

export class CollisionError extends SecretsError {}

interface State {
  // In-memory only. The disk-persisted cache for `local: true` secrets is the
  // seventh delta and is not implemented - see #2.
  configured: boolean;
  ttlSeconds: number;
  fetch: Fetcher | null;
  cache: Map<string, Secrets>;
  expiresAt: Map<string, number>;
  inFlight: Map<string, Promise<Secrets>>;
}

function emptyState(): State {
  return {
    configured: false,
    ttlSeconds: 0,
    fetch: null,
    cache: new Map(),
    expiresAt: new Map(),
    inFlight: new Map(),
  };
}

let state: State = emptyState();

/** Drop all configuration and cached values. Intended for tests. */
export function reset(): void {
  state = emptyState();
}

/**
 * Read a path's secrets from the environment.
 *
 * Keys are namespaced as `<PATH>__<KEY>`, so two paths cannot collide in a flat
 * namespace by accident.
 */
async function envFetch(path: string): Promise<Secrets> {
  const prefix = `${path.replace(/^\/+|\/+$/g, "").replace(/[/-]/g, "_").toUpperCase()}__`;
  const values: Secrets = {};
  for (const [name, value] of Object.entries(process.env)) {
    if (name.startsWith(prefix) && value !== undefined) {
      values[name.slice(prefix.length)] = value;
    }
  }
  // An empty result and a wrong prefix are indistinguishable to the caller,
  // who just sees undefined. Names only - never the values.
  log(`env backend: prefix=${prefix} matched=${Object.keys(values).length} keys=${Object.keys(values).sort().join(",")}`);
  return values;
}

// Backends are supplied by the caller, not enumerated here. A utility that
// names a product has to be edited to support the next one, and this one is
// consumed by four repositories in two languages.
//
// 'env' is the exception and is not a product - it is the process environment,
// present in every runtime. An adapter owns its own authentication, which is
// where the isolate-auth-behind-one-function requirement now lives.
const NAMED_BACKENDS: Record<BackendName, Fetcher> = {
  env: envFetch,
};

/**
 * Configure the resolver. Must be called before any read.
 *
 * `backend` has no default on purpose. The original silently preferred
 * environment variables whenever they happened to be present, which is the same
 * class of defect as an auth path that falls back instead of aborting.
 */
export function configure(options: ConfigureOptions): void {
  const { environment, ttlSeconds, backend } = options;
  let fetch: Fetcher;

  if (typeof backend === "function") {
    fetch = backend;
  } else {
    if (!(backend in NAMED_BACKENDS)) {
      throw new ConfigurationError(
        `Unknown backend ${String(backend)}. Expected 'env' or a function.`,
      );
    }
    if (backend === "env" && PRODUCTION_ENVIRONMENTS.has(environment.trim().toLowerCase())) {
      throw new ConfigurationError(
        "Refusing the 'env' backend in a production environment. Production " +
          "secrets come from the secrets backend, not from whatever happens to " +
          "be in the process environment.",
      );
    }
    fetch = NAMED_BACKENDS[backend];
  }

  state = emptyState();
  state.configured = true;
  state.ttlSeconds = ttlSeconds;
  state.fetch = fetch;
}

function isFresh(path: string): boolean {
  return state.cache.has(path) && Date.now() < (state.expiresAt.get(path) ?? 0);
}

/**
 * Refuse to serve a key that another path already serves.
 *
 * The original merged every path into one object, so a duplicate key silently
 * overwrote whichever path was fetched first. Namespacing removes the overwrite;
 * this makes the ambiguity loud rather than merely survivable.
 */
function checkCollisions(path: string, values: Secrets): void {
  for (const [otherPath, otherValues] of state.cache) {
    if (otherPath === path) continue;
    for (const key of Object.keys(values)) {
      if (key in otherValues) {
        throw new CollisionError(
          `Key '${key}' is served by both '${otherPath}' and '${path}'. ` +
            "Rename one, or read it from a single path.",
        );
      }
    }
  }
}

/** Return every secret under `path`, fetching if cold or expired. */
export async function getAll(path: string): Promise<Secrets> {
  if (!state.configured) {
    throw new ConfigurationError("configure() must be called before reading a secret.");
  }

  if (isFresh(path)) {
    log(`cache hit: path=${path}`);
    return { ...state.cache.get(path)! };
  }

  // One in-flight promise per path is the single-flight guard: concurrent cold
  // readers await the same fetch rather than each starting their own.
  let pending = state.inFlight.get(path);
  if (!pending) {
    const fetch = state.fetch!;
    log(`fetching: path=${path} reason=${state.cache.has(path) ? "expired" : "cold"}`);
    pending = (async () => {
      const values = await fetch(path);
      checkCollisions(path, values);
      state.cache.set(path, values);
      state.expiresAt.set(path, Date.now() + state.ttlSeconds * 1000);
      return values;
    })();
    state.inFlight.set(path, pending);
    pending.catch(() => undefined).finally(() => state.inFlight.delete(path));
  } else {
    log(`joined in-flight fetch: path=${path}`);
  }

  return { ...(await pending) };
}

/** Return one secret, or undefined when it is absent. */
export async function get(path: string, key: string): Promise<string | undefined> {
  return (await getAll(path))[key];
}

/**
 * Return one secret, rejecting when it is absent or empty.
 *
 * Empty counts as absent. A blank credential fails later, further from the
 * cause, and in a way that reads like a permissions problem.
 *
 * Named with a trailing underscore because `require` is reserved in CommonJS
 * interop.
 */
export async function require_(path: string, key: string): Promise<string> {
  const value = await get(path, key);
  if (!value) {
    throw new SecretNotFound(
      `Required secret '${key}' at path '${path}' is missing or empty. ` +
        "Refusing to continue without it.",
    );
  }
  return value;
}
