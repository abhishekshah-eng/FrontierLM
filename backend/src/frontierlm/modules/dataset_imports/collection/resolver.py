"""Asset reference resolution: a prioritized matching engine that never guesses.

Levels, strongest first; the first level that yields any candidate decides the outcome:

    MANUAL_MATCH      a mapping the user pinned for this exact reference
    EXACT_MATCH       the reference as written, relative to the record's file, its dataset folder,
                      the collection root or the archive root
    NORMALIZED_MATCH  the same after normalization (separators, %-decoding, NFC, ./ and ..)
    PREFIX_MATCH      after a user alias or an auto-detected prefix rule ("/home/x/pool/" → "ds/")
    SUFFIX_MATCH      the longest unique trailing run of ≥ 2 path components (folder + name at least)
    FILENAME_MATCH    opt-in only: the single file with that name in scope (off by default — a
                      same-named file in another folder is not trusted to be the same file)
    AMBIGUOUS         the strongest level that matched found more than one file (candidates kept)
    NOT_FOUND         nothing matched (with hints: case mismatch, exists in another dataset)
    EXTERNAL_URL      an http(s) URL that matches no file is left as a URL
    INLINE            a data: URI (already self-contained)

Weaker levels never break a tie at a stronger one. Fuzzy levels (suffix and weaker) only consider
files with the same name, so extensions always match. Lookups are B-tree queries on the SQLite
index; results are memoized per (reference, record folder).

Cost per distinct reference: O(log N) for exact/normalized/prefix, O(log L · log N) for suffix
(binary search over the suffix length L, since candidate counts only shrink as it grows).
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from frontierlm.modules.dataset_imports.collection.index import SHARED, FileIndex, Hit
from frontierlm.modules.dataset_imports.collection.paths import (
    NormRef,
    ext_of,
    join_rel,
    normalize_ref,
    suffix_key,
)

MAX_CANDIDATES = 10


class MatchStatus(StrEnum):
    MANUAL_MATCH = "manual_match"
    EXACT_MATCH = "exact_match"
    NORMALIZED_MATCH = "normalized_match"
    PREFIX_MATCH = "prefix_match"
    SUFFIX_MATCH = "suffix_match"
    FILENAME_MATCH = "filename_match"
    AMBIGUOUS = "ambiguous"
    NOT_FOUND = "not_found"
    EXTERNAL_URL = "external_url"
    INLINE = "inline"


RESOLVED = {
    MatchStatus.MANUAL_MATCH,
    MatchStatus.EXACT_MATCH,
    MatchStatus.NORMALIZED_MATCH,
    MatchStatus.PREFIX_MATCH,
    MatchStatus.SUFFIX_MATCH,
    MatchStatus.FILENAME_MATCH,
}
STRENGTH = {s: i for i, s in enumerate(MatchStatus)}


@dataclass(slots=True)
class Resolution:
    status: MatchStatus
    entry_id: int | None = None
    path: str | None = None  # matched archive path
    method: str = ""  # human-readable detail, e.g. "alias /home/x/ → ds/" or "suffix (3 parts)"
    candidates: list[str] = field(default_factory=list)
    hint: str | None = None

    @property
    def resolved(self) -> bool:
        return self.status in RESOLVED

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "path": self.path,
            "method": self.method,
            "candidates": self.candidates,
            "hint": self.hint,
        }


@dataclass(slots=True, frozen=True)
class PrefixRule:
    """Rewrite a reference prefix to an archive path prefix. Both end with '/' (or are '')."""

    source: str
    target: str
    origin: str = "auto"  # auto | alias

    def apply(self, path: str) -> str | None:
        if self.source and not path.startswith(self.source):
            return None
        return self.target + path[len(self.source) :]


def _dir_prefix(p: str) -> str:
    """'/home/x/' , 'home/x' → 'home/x/'; '' or '/' → '' (references are matched without a leading /)."""
    p = p.strip().replace("\\", "/").strip("/")
    return p + "/" if p else ""


def make_rules(aliases: list[dict[str, str]], auto: list[dict[str, str]]) -> list[PrefixRule]:
    """User aliases first, then auto rules; longest source first within each group."""
    alias_rules = [PrefixRule(_dir_prefix(a["source"]), _dir_prefix(a["target"]), "alias") for a in aliases]
    auto_rules = [PrefixRule(_dir_prefix(a["source"]), _dir_prefix(a["target"]), "auto") for a in auto]
    return sorted(alias_rules, key=lambda r: -len(r.source)) + sorted(
        auto_rules, key=lambda r: -len(r.source)
    )


class ReferenceResolver:
    def __init__(
        self,
        index: FileIndex,
        *,
        scope: int | None,
        root: str = "",
        collection_root: str = "",
        rules: list[PrefixRule] | None = None,
        manual: dict[str, str] | None = None,
        case_sensitive: bool = True,
        allow_filename: bool = False,
        scope_names: dict[int, str] | None = None,
        cache_size: int = 200_000,
    ) -> None:
        self.index = index
        self.scopes: tuple[int, ...] | None = None if scope is None else (scope, SHARED)
        self.root = root
        self.collection_root = collection_root
        self.rules = rules or []
        self.manual = manual or {}
        self.fold = not case_sensitive
        self.allow_filename = allow_filename
        self.scope_names = scope_names or {}
        self._cache: OrderedDict[tuple[str, str], Resolution] = OrderedDict()
        self._cache_size = cache_size
        self.lookups = 0

    # ---- public ---------------------------------------------------------------------------------
    def resolve(self, raw: str, record_dir: str = "") -> Resolution:
        key = (raw, record_dir)
        hit = self._cache.get(key)
        if hit is not None:
            self._cache.move_to_end(key)
            return hit
        res = self._resolve(raw, record_dir)
        self._cache[key] = res
        if len(self._cache) > self._cache_size:
            self._cache.popitem(last=False)
        return res

    # ---- levels ---------------------------------------------------------------------------------
    def _one(self, hits: list[Hit], status: MatchStatus, method: str) -> Resolution | None:
        if not hits:
            return None
        if len(hits) == 1:
            return Resolution(status, hits[0].id, hits[0].path, method)
        return Resolution(
            MatchStatus.AMBIGUOUS,
            method=f"{len(hits) if len(hits) <= MAX_CANDIDATES else f'{MAX_CANDIDATES}+'} files at the "
            f"{status.value.replace('_match', '')} level",
            candidates=sorted(h.path for h in hits)[:MAX_CANDIDATES],
        )

    def _exact_any(self, paths: list[str]) -> list[Hit]:
        seen: dict[int, Hit] = {}
        for p in paths:
            self.lookups += 1
            for h in self.index.exact(p, self.scopes, self.fold):
                seen[h.id] = h
            if seen:
                break  # earlier bases win: the record's folder before the dataset root
        return list(seen.values())

    def _bases(self, path: str, absolute: bool, record_dir: str) -> list[str]:
        if absolute:
            return [path]
        out = []
        for base in (record_dir, self.root, self.collection_root, ""):
            j = join_rel(base, path)
            if j is not None and j not in out:
                out.append(j)
        return out

    def _resolve(self, raw: Any, record_dir: str) -> Resolution:
        if not isinstance(raw, str):
            return Resolution(MatchStatus.NOT_FOUND, hint="not a text reference")
        if raw in self.manual:
            target = self.manual[raw]
            hits = self.index.exact(target, None)
            if hits:
                return Resolution(MatchStatus.MANUAL_MATCH, hits[0].id, hits[0].path, "pinned by user")
            return Resolution(MatchStatus.NOT_FOUND, hint=f"pinned file '{target}' is not in the archive")

        literal = raw.strip()
        is_url = literal.lower().startswith(("http://", "https://"))
        if literal and not is_url and not literal.lower().startswith(("data:", "file://")):
            stripped = literal.lstrip("/") if literal.startswith("/") else literal
            bases = (
                [stripped]
                if literal.startswith("/")
                else [
                    p
                    for p in (
                        f"{record_dir}/{literal}" if record_dir else literal,
                        f"{self.root}/{literal}" if self.root else literal,
                        f"{self.collection_root}/{literal}" if self.collection_root else literal,
                        literal,
                    )
                ]
            )
            r = self._one(
                self._exact_any(list(dict.fromkeys(bases))),
                MatchStatus.EXACT_MATCH,
                "as written (case ignored)" if self.fold else "as written",
            )
            if r:
                return r

        ref: NormRef = normalize_ref(raw)
        if ref.inline:
            return Resolution(MatchStatus.INLINE, method="data URI")
        if ref.path is None:
            return Resolution(MatchStatus.NOT_FOUND, hint="empty reference")
        path = ref.path
        bases = self._bases(path, ref.absolute or ref.url, record_dir)
        if not bases:  # every '../' route climbs above the archive's top: never look further
            return Resolution(
                MatchStatus.NOT_FOUND, hint="points outside the ZIP ('../' climbs above its top folder)"
            )

        r = self._one(
            self._exact_any(bases),
            MatchStatus.NORMALIZED_MATCH,
            "after normalization",
        )
        if r:
            return r

        for rule in self.rules:
            rewritten = rule.apply(path)
            if rewritten is None:
                continue
            r = self._one(
                self._exact_any([rewritten]),
                MatchStatus.PREFIX_MATCH,
                f"{rule.origin} '/{rule.source}' → '{rule.target or '(root)'}'",
            )
            if r:
                return r

        comps = [c for c in path.split("/") if c not in ("", ".", "..")]
        if not comps or not ext_of(comps[-1]):
            return self._not_found(ref, comps)

        r = self._suffix(comps)
        if r:
            return r
        name = comps[-1]
        if self.allow_filename:
            self.lookups += 1
            r = self._one(
                self.index.by_name(name, self.scopes, self.fold), MatchStatus.FILENAME_MATCH, "file name only"
            )
            if r:
                return r
        return self._not_found(ref, comps)

    def _suffix(self, comps: list[str]) -> Resolution | None:
        if len(comps) < 2:
            return None

        def hits(k: int, limit: int = 2) -> list[Hit]:
            self.lookups += 1
            return self.index.by_suffix(suffix_key(comps[-k:]), self.scopes, self.fold, limit)

        if not hits(2):
            return None
        lo, hi = 2, len(comps)  # invariant: hits(lo) non-empty
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if hits(mid):
                lo = mid
            else:
                hi = mid - 1
        return self._one(hits(lo, MAX_CANDIDATES + 1), MatchStatus.SUFFIX_MATCH, f"last {lo} path parts")

    def _not_found(self, ref: NormRef, comps: list[str]) -> Resolution:
        if ref.url:
            return Resolution(MatchStatus.EXTERNAL_URL, method="kept as a URL")
        hint, candidates = None, []
        if comps:
            name = comps[-1]
            same = self.index.by_name(name, self.scopes, fold=False, limit=MAX_CANDIDATES + 1)
            if same:
                # Same name, different folder: shown as candidates for a manual mapping, never used.
                candidates = sorted(h.path for h in same)[:MAX_CANDIDATES]
                n = f"{len(same)}+" if len(same) > MAX_CANDIDATES else str(len(same))
                hint = f"{n} file(s) named '{name}' exist in other folders — pin one if it is the same file"
            elif not self.fold:
                ci = [
                    h
                    for h in self.index.by_name(name, self.scopes, fold=True, limit=3)
                    if h.path.split("/")[-1] != name
                ]
                if ci:
                    hint = f"case differs: {ci[0].path}"
                    candidates = [h.path for h in ci]
            if hint is None and self.scopes is not None:
                other = [h for h in self.index.by_name(name, None, limit=3) if h.scope not in self.scopes]
                if other:
                    owner = self.scope_names.get(other[0].scope, "another dataset")
                    hint = f"a file with this name exists in {owner}: {other[0].path}"
            if hint is None and not ext_of(name):
                hint = "no file extension — add a template or alias that produces a file path"
        return Resolution(MatchStatus.NOT_FOUND, candidates=candidates, hint=hint)


def detect_prefix_rules(pairs: list[tuple[str, str]], min_support: float = 0.95) -> list[dict[str, Any]]:
    """Prefix rules from (normalized reference, matched archive path) pairs of fuzzy matches.

    For each pair the shared trailing components are dropped; what is left on each side is a
    (reference prefix → archive prefix) vote. A rule is suggested when one target gets at least
    ``min_support`` of the votes for its source prefix (and at least 2 votes).
    """
    votes: dict[str, dict[str, int]] = {}
    for ref, path in pairs:
        a, b = ref.split("/"), path.split("/")
        k = 0
        while k < min(len(a), len(b)) and a[-1 - k] == b[-1 - k]:
            k += 1
        if k == 0:
            continue
        src = "/".join(a[: len(a) - k])
        dst = "/".join(b[: len(b) - k])
        src = src + "/" if src else ""
        dst = dst + "/" if dst else ""
        if not src:
            continue
        votes.setdefault(src, {}).setdefault(dst, 0)
        votes[src][dst] += 1
    rules: list[dict[str, Any]] = []
    for src, targets in votes.items():
        total = sum(targets.values())
        dst, n = max(targets.items(), key=lambda kv: kv[1])
        if n >= 2 and n / total >= min_support:
            rules.append(
                {"source": "/" + src if not src.startswith("/") else src, "target": dst, "support": n}
            )
    rules.sort(key=lambda r: (-r["support"], len(r["source"])))
    return rules[:20]
