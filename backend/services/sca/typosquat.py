from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from typing import Literal

from services.sca.versioning import normalize_name

_CACHE_TTL_SECONDS = int(os.getenv("SCA_CACHE_TTL_SECONDS", "86400"))


@dataclass(frozen=True)
class TyposquatMatch:
    target_name: str
    similarity: float
    reason_code: Literal["possible_typosquat"] = "possible_typosquat"


def _damerau_levenshtein(a: str, b: str) -> int:
    da: dict[str, int] = {}
    maxdist = len(a) + len(b)
    d = [[0] * (len(b) + 2) for _ in range(len(a) + 2)]
    d[0][0] = maxdist
    for i in range(len(a) + 1):
        d[i + 1][0] = maxdist
        d[i + 1][1] = i
    for j in range(len(b) + 1):
        d[0][j + 1] = maxdist
        d[1][j + 1] = j
    for i in range(1, len(a) + 1):
        db = 0
        for j in range(1, len(b) + 1):
            i1 = da.get(b[j - 1], 0)
            j1 = db
            cost = 1
            if a[i - 1] == b[j - 1]:
                cost = 0
                db = j
            d[i + 1][j + 1] = min(
                d[i][j] + cost,
                d[i + 1][j] + 1,
                d[i][j + 1] + 1,
                d[i1][j1] + (i - i1 - 1) + 1 + (j - j1 - 1),
            )
        da[a[i - 1]] = i
    return d[len(a) + 1][len(b) + 1]


def _similarity(a: str, b: str) -> float:
    denominator = max(len(a), len(b))
    if denominator == 0:
        return 1.0
    return 1 - (_damerau_levenshtein(a, b) / denominator)


class TyposquatDetector:
    def __init__(
        self,
        *,
        popular_packages: dict[Literal["npm", "pypi"], list[str]],
        redis_client: "redis.Redis | None" = None,
        similarity_threshold: float = 0.85,
    ) -> None:
        self.popular_packages = popular_packages
        self.redis_client = redis_client
        self.similarity_threshold = similarity_threshold

    def detect(self, *, ecosystem: Literal["npm", "pypi"], name: str) -> TyposquatMatch | None:
        normalized = normalize_name(ecosystem=ecosystem, name=name)
        cache_key = f"sca:typo:{ecosystem}:{normalized}"
        if self.redis_client is not None:
            cached = self.redis_client.get(cache_key)
            if cached is not None:
                payload = json.loads(cached)
                return TyposquatMatch(**payload) if payload else None

        best: TyposquatMatch | None = None
        for target in self.popular_packages.get(ecosystem, []):
            candidate = normalize_name(ecosystem=ecosystem, name=target)
            score = _similarity(normalized, candidate)
            if score == 1.0 or score < self.similarity_threshold:
                continue
            if best is None or score > best.similarity or (score == best.similarity and candidate < best.target_name):
                best = TyposquatMatch(target_name=candidate, similarity=score)

        if self.redis_client is not None:
            self.redis_client.set(cache_key, json.dumps(asdict(best) if best else None), ex=_CACHE_TTL_SECONDS)
        return best
