////////////////////////////////////////////////////////////////////////////////
// File: secrets.test.ts
// Path: {PROJECT_ROOT}/typescript/tests/secrets.test.ts
// Created by: Ryan Severe
// Created: 2026-09-19
// Last Updated: 2026-09-19
// Description: Tests for the secrets resolver. Covers the six exit criteria in
//              the secrets contract in README.md - cache hit and miss, TTL
//              expiry, require() rejecting, the backend selector refusing env in
//              production, collision detection, and concurrent first fetch.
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


import assert from "node:assert/strict";
import { beforeEach, describe, it } from "node:test";

import {
  CollisionError,
  ConfigurationError,
  SecretNotFound,
  configure,
  get,
  getAll,
  require_,
  reset,
} from "../src/secrets.ts";

/** Records every fetch so a test can prove how many actually happened. */
function countingBackend(data: Record<string, Record<string, string>>, delayMs = 0) {
  const calls: string[] = [];
  const fetcher = async (path: string) => {
    calls.push(path);
    if (delayMs) await new Promise((resolve) => setTimeout(resolve, delayMs));
    return { ...(data[path] ?? {}) };
  };
  return { calls, fetcher, data };
}

const base = { host: "h", projectId: "p", environment: "dev", ttlSeconds: 60 };

beforeEach(() => {
  reset();
  delete process.env.ARR__SONARR;
});

describe("cache", () => {
  it("fetches on miss and not on hit", async () => {
    const backend = countingBackend({ arr: { SONARR: "a" } });
    configure({ ...base, backend: backend.fetcher });

    assert.equal(await get("arr", "SONARR"), "a");
    assert.equal(backend.calls.length, 1, "first read should fetch");

    assert.equal(await get("arr", "SONARR"), "a");
    assert.equal(backend.calls.length, 1, "second read should be cached");
  });

  it("returns undefined for an absent key without refetching", async () => {
    const backend = countingBackend({ arr: { SONARR: "a" } });
    configure({ ...base, backend: backend.fetcher });

    assert.equal(await get("arr", "NOPE"), undefined);
    assert.equal(backend.calls.length, 1);
  });
});

describe("ttl", () => {
  it("refetches once expired, and not before", async () => {
    const backend = countingBackend({ arr: { SONARR: "old" } });
    configure({ ...base, ttlSeconds: 0.05, backend: backend.fetcher });

    assert.equal(await get("arr", "SONARR"), "old");
    backend.data.arr.SONARR = "rotated";

    assert.equal(await get("arr", "SONARR"), "old", "rotation must be invisible inside the TTL");
    assert.equal(backend.calls.length, 1);

    await new Promise((resolve) => setTimeout(resolve, 80));
    assert.equal(await get("arr", "SONARR"), "rotated");
    assert.equal(backend.calls.length, 2);
  });
});

describe("require_", () => {
  it("rejects when the key is absent", async () => {
    const backend = countingBackend({ arr: { SONARR: "a" } });
    configure({ ...base, backend: backend.fetcher });

    await assert.rejects(() => require_("arr", "MISSING"), SecretNotFound);
  });

  it("rejects when the value is empty", async () => {
    // An empty secret is as dangerous as a missing one.
    const backend = countingBackend({ arr: { SONARR: "" } });
    configure({ ...base, backend: backend.fetcher });

    await assert.rejects(() => require_("arr", "SONARR"), SecretNotFound);
  });

  it("returns the value when present", async () => {
    const backend = countingBackend({ arr: { SONARR: "a" } });
    configure({ ...base, backend: backend.fetcher });

    assert.equal(await require_("arr", "SONARR"), "a");
  });
});

describe("backend selector", () => {
  it("refuses env in production", () => {
    assert.throws(
      () => configure({ ...base, environment: "production", backend: "env" }),
      ConfigurationError,
    );
  });

  it("allows env outside production", async () => {
    process.env.ARR__SONARR = "from-env";
    configure({ ...base, backend: "env" });
    assert.equal(await get("arr", "SONARR"), "from-env");
  });

  it("refuses an unknown backend name", () => {
    assert.throws(
      () => configure({ ...base, backend: "wishful" as never }),
      ConfigurationError,
    );
  });

  it("refuses reads before configure", async () => {
    await assert.rejects(() => get("arr", "SONARR"), ConfigurationError);
  });
});

describe("collision", () => {
  it("rejects a key served by two paths", async () => {
    const backend = countingBackend({
      arr: { API_KEY: "one" },
      media: { API_KEY: "two" },
    });
    configure({ ...base, backend: backend.fetcher });

    assert.equal(await get("arr", "API_KEY"), "one");
    await assert.rejects(() => get("media", "API_KEY"), (error: Error) => {
      assert.ok(error instanceof CollisionError);
      assert.match(error.message, /arr/);
      assert.match(error.message, /media/);
      assert.match(error.message, /API_KEY/);
      return true;
    });
  });

  it("allows distinct keys across paths", async () => {
    const backend = countingBackend({ arr: { SONARR: "a" }, media: { PLEX: "b" } });
    configure({ ...base, backend: backend.fetcher });

    assert.equal(await get("arr", "SONARR"), "a");
    assert.equal(await get("media", "PLEX"), "b");
  });
});

describe("concurrency", () => {
  it("does not double-fetch on a cold cache", async () => {
    const backend = countingBackend({ arr: { SONARR: "a" } }, 50);
    configure({ ...base, backend: backend.fetcher });

    const results = await Promise.all(
      Array.from({ length: 8 }, () => get("arr", "SONARR")),
    );

    assert.deepEqual(results, Array(8).fill("a"));
    assert.equal(backend.calls.length, 1, `expected one fetch, got ${backend.calls.length}`);
  });
});

describe("getAll", () => {
  it("returns a copy the caller cannot use to poison the cache", async () => {
    const backend = countingBackend({ arr: { SONARR: "a" } });
    configure({ ...base, backend: backend.fetcher });

    const first = await getAll("arr");
    first.SONARR = "mutated";
    assert.equal(await get("arr", "SONARR"), "a");
  });
});
