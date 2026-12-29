"""YouTube Data API v3: channels and videos. 100 quota units per search call."""

from __future__ import annotations

import re
from html import unescape
from xml.etree import ElementTree

from core.cache import TTL_PROFILE
from core.http import SourceError, get_client
from core.models import Hit, SourceName, SourceQuery
from core.sources.base import BaseSource, make_hit, register

API = "https://www.googleapis.com/youtube/v3/search"
CHANNELS_API = "https://www.googleapis.com/youtube/v3/channels"
PLAYLIST_ITEMS_API = "https://www.googleapis.com/youtube/v3/playlistItems"
FEED = "https://www.youtube.com/feeds/videos.xml"
_FEED_LINK = re.compile(r"feeds/videos\.xml\?channel_id=(UC[\w-]{22})")
_CHANNEL = re.compile(r"/channel/(UC[\w-]{22})")
_ATOM = {"a": "http://www.w3.org/2005/Atom"}


def channel_videos(channel_url: str, limit: int = 10) -> list[Hit]:
    """Newest uploads from the channel's public feed, which needs no key and lists 15. May raise."""
    name, client = SourceName.YOUTUBE, get_client()
    found = _CHANNEL.search(channel_url)
    if found is None:
        page = client.get(name, channel_url, ttl=0).body.decode("utf-8", errors="replace")
        found = _FEED_LINK.search(page)
    if found is None:
        raise SourceError(name, "the channel page names no feed")
    try:
        # Descriptions can hold emails and phone numbers, so the feed is never kept on disk.
        answer = client.get(name, FEED, params={"channel_id": found[1]}, ttl=0)
        feed = ElementTree.fromstring(answer.body)
    except ElementTree.ParseError:
        raise SourceError(name, "the channel feed could not be read") from None
    hits = []
    for entry in feed.findall("a:entry", _ATOM)[:limit]:
        link = entry.find("a:link", _ATOM)
        if link is not None and (url := link.get("href")):
            title = entry.findtext("a:title", "", _ATOM)
            published = entry.findtext("a:published", "", _ATOM)
            payload: dict[str, object] = {"published": published}
            hits.append(make_hit(name, "video", url, title, "", payload, channel_url))
    return hits


@register
class YouTube(BaseSource):
    name = SourceName.YOUTUBE
    requires_key = True
    key_env = ("YOUTUBE_API_KEY",)
    returns = "YouTube channels (kind=profile) and videos (kind=video) matching a person"

    def _search(self, q: SourceQuery) -> list[Hit]:
        params: dict[str, object] = {
            "part": "snippet",
            "q": q.text,
            "type": "channel,video",
            "maxResults": min(q.limit, 50),
            "key": self.key() or "",
        }
        if q.since:
            params["publishedAfter"] = q.since.isoformat().replace("+00:00", "Z")
        # The key travels as a query parameter; core.http drops it from the cache key.
        data = self.http.get(self.name, API, params=params).json()
        hits: list[Hit] = []
        for item in data.get("items", []):
            ident = item.get("id") or {}
            sn = item.get("snippet") or {}
            if ident.get("kind") == "youtube#channel" and ident.get("channelId"):
                url = f"https://www.youtube.com/channel/{ident['channelId']}"
                kind = "profile"
            elif ident.get("kind") == "youtube#video" and ident.get("videoId"):
                url = f"https://www.youtube.com/watch?v={ident['videoId']}"
                kind = "video"
            else:
                continue
            hits.append(
                make_hit(
                    self.name,
                    kind,
                    url,
                    unescape(sn.get("title") or ""),  # only the search call escapes its text
                    unescape(sn.get("description") or ""),
                    {
                        "channel_id": sn.get("channelId"),
                        "channel_title": unescape(sn.get("channelTitle") or ""),
                        "published": sn.get("publishedAt") if kind == "video" else None,
                        "name": unescape(sn.get("channelTitle") or "")
                        if kind == "profile"
                        else None,
                    },
                    q.text,
                )
            )
        return hits

    def channel_uploads(self, channel_id: str, limit: int = 10) -> list[Hit]:
        """Recent uploads via the channel's uploads playlist (2 quota units, not 100). May raise."""
        key = self.key() or ""
        channels = self.http.get(
            self.name,
            CHANNELS_API,
            params={"part": "contentDetails", "id": channel_id, "key": key},
            ttl=TTL_PROFILE,
        ).json()
        items = channels.get("items") or []
        uploads = (
            ((items[0].get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads")
            if items
            else None
        )
        if not uploads:
            return []
        data = self.http.get(
            self.name,
            PLAYLIST_ITEMS_API,
            params={
                "part": "snippet,contentDetails",
                "playlistId": uploads,
                "maxResults": min(limit, 50),
                "key": key,
            },
        ).json()
        hits: list[Hit] = []
        for item in data.get("items", []):
            details = item.get("contentDetails") or {}
            sn = item.get("snippet") or {}
            video_id = details.get("videoId")
            if not video_id:
                continue
            hits.append(
                make_hit(
                    self.name,
                    "video",
                    f"https://www.youtube.com/watch?v={video_id}",
                    sn.get("title") or "",
                    sn.get("description") or "",
                    {
                        "published": details.get("videoPublishedAt"),
                        "channel_id": channel_id,
                        "show": sn.get("channelTitle"),
                    },
                    f"uploads of {channel_id}",
                )
            )
        return hits
