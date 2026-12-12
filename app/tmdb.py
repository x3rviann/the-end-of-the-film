"""Клиент TMDB (https://developer.themoviedb.org). Работает с v3 api_key или v4 Read Access Token."""
import logging
import re
import threading
import time
from typing import Optional

import httpx

from .config import settings

log = logging.getLogger("endfilm.tmdb")

IMG_BASE = "https://image.tmdb.org/t/p/w500"
_POSTER_RE = re.compile(r"^/[\w.\-]+$")


class TMDBError(Exception):
    pass


class TMDBClient:
    BASE = "https://api.themoviedb.org/3"

    def __init__(self, key: str) -> None:
        self.key = key
        self._http_client: Optional[httpx.Client] = None
        self._genres: dict = {}
        self._cache: dict = {}
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return bool(self.key)

    def _http(self) -> httpx.Client:
        if self._http_client is None:
            self._http_client = httpx.Client(timeout=8.0)
        return self._http_client

    def _request(self, path: str, params: Optional[dict] = None) -> dict:
        if not self.enabled:
            raise TMDBError("TMDB_API_KEY не задан")
        query = {"language": "ru-RU", **(params or {})}
        headers = {}
        if self.key.startswith("eyJ"):  # v4 token
            headers["Authorization"] = f"Bearer {self.key}"
        else:
            query["api_key"] = self.key
        try:
            r = self._http().get(self.BASE + path, params=query, headers=headers)
            r.raise_for_status()
            return r.json()
        except httpx.HTTPStatusError as e:
            # не логируем URL: в нём может быть api_key
            log.warning("TMDB %s -> HTTP %s", path, e.response.status_code)
            raise TMDBError("Ошибка ответа TMDB") from None
        except (httpx.HTTPError, ValueError):
            log.warning("TMDB %s: сетевая ошибка", path)
            raise TMDBError("TMDB недоступен") from None

    def _genre_map(self) -> dict:
        if not self._genres:
            m: dict = {}
            try:
                for kind in ("movie", "tv"):
                    for g in self._request(f"/genre/{kind}/list").get("genres", []):
                        m[g["id"]] = g["name"]
            except TMDBError:
                return {}
            self._genres = m
        return self._genres

    def normalize(self, item: dict, default_type: Optional[str] = None) -> Optional[dict]:
        media_type = item.get("media_type") or default_type
        if media_type not in ("movie", "tv") or not item.get("id"):
            return None
        title = (item.get("title") or item.get("name") or "").strip()
        if not title:
            return None
        original = (item.get("original_title") or item.get("original_name") or title).strip()
        date = item.get("release_date") or item.get("first_air_date") or ""
        year = int(date[:4]) if date[:4].isdigit() else None
        genre = None
        if item.get("genres"):
            genre = item["genres"][0].get("name")
        elif item.get("genre_ids"):
            genre = self._genre_map().get(item["genre_ids"][0])
        poster = item.get("poster_path")
        if poster and not _POSTER_RE.match(poster):
            poster = None
        out = {
            "tmdb_id": int(item["id"]),
            "media_type": media_type,
            "title": title[:300],
            "original_title": original[:300],
            "year": year,
            "genre": genre,
            "overview": (item.get("overview") or "")[:2000],
            "poster_path": poster,
            "popularity": float(item.get("popularity") or 0),
        }
        if media_type == "tv" and item.get("number_of_seasons"):
            out["seasons"] = int(item["number_of_seasons"])
        return out

    def search(self, q: str) -> list:
        key = q.lower()
        now = time.monotonic()
        with self._lock:
            hit = self._cache.get(key)
            if hit and now - hit[0] < 600:
                return hit[1]
        data = self._request("/search/multi", {"query": q, "include_adult": "false", "page": 1})
        items = [n for n in (self.normalize(r) for r in data.get("results", [])) if n]
        with self._lock:
            if len(self._cache) > 500:
                self._cache.clear()
            self._cache[key] = (now, items)
        return items

    def popular(self, pages: int = 2) -> list:
        items = []
        for kind in ("movie", "tv"):
            for page in range(1, pages + 1):
                data = self._request(f"/{kind}/popular", {"page": page})
                for r in data.get("results", []):
                    n = self.normalize(r, kind)
                    if n:
                        items.append(n)
        return items

    def details(self, media_type: str, tmdb_id: int) -> Optional[dict]:
        data = self._request(f"/{media_type}/{tmdb_id}")
        return self.normalize(data, media_type)


def poster_url(path: Optional[str]) -> Optional[str]:
    if path and _POSTER_RE.match(path):
        return IMG_BASE + path
    return None


tmdb = TMDBClient(settings.tmdb_key)
