"""Source connectors (FR-007, FR-008, FR-024).

Every connector reads only from an official API, a licensed provider, a feed the
publisher offers for automated reading, or items pushed to us by a licensed
provider. Shared rules, enforced in `FetchContext`:

* Each source has an hourly request budget (`rate_limit_per_hour`). When it is
  spent, collection stops for that run; we never spread requests over extra
  keys, IPs or accounts.
* HTTP 401/403/429 from a source stops collection with a clear reason. There is
  no retry-around, CAPTCHA solving, login bypass or proxy rotation.
* Feeds on the public web are checked against robots.txt before every run.
* Credentials are stored encrypted on the source and never returned to the UI.
* Connectors return text, timestamps, links and (if the source's permitted
  fields allow it) a platform handle. They never look up, enrich or guess
  anyone's email address or phone number.
"""
from __future__ import annotations

import re
import urllib.robotparser
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable
from urllib.parse import quote, urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..data import demo_corpus
from ..models import Source, SourceItem, utcnow
from ..security import decrypt

USER_AGENT = "LeadIntelBot/1.0 (+governed collection; respects robots.txt and API terms)"
# Tests swap this for an httpx.MockTransport; production uses the default transport.
TRANSPORT: httpx.BaseTransport | None = None


@dataclass
class SignalItem:
    ref: str
    text: str
    published_at: datetime | None
    url: str | None = None
    author_ref: str | None = None
    signal_type: str = "post"
    business_contact: dict | None = None
    volunteered_contact: dict | None = None
    consent: dict | None = None
    extra: dict = field(default_factory=dict)


class SourceBlocked(Exception):
    """The source refused or limited access, or governance stops collection. Never retried."""


# ---------------------------------------------------------------- context

@dataclass
class FetchContext:
    src: Source
    since: datetime
    phrases: list[str] = field(default_factory=list)
    db: Session | None = None
    dry_run: bool = False
    requests_made: int = 0
    notes: list[str] = field(default_factory=list)
    _client: httpx.Client | None = None

    @property
    def cfg(self) -> dict:
        return self.src.config or {}

    @property
    def secret(self) -> str:
        return decrypt(self.src.secret_enc) or ""

    def client(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(transport=TRANSPORT, timeout=20, follow_redirects=True,
                                        headers={"User-Agent": self.cfg.get("user_agent") or USER_AGENT})
        return self._client

    def close(self) -> None:
        if self._client is not None:
            self._client.close()

    def _spend_request(self) -> None:
        now = utcnow()
        src = self.src
        if not src.rate_window_start or now - src.rate_window_start >= timedelta(hours=1):
            src.rate_window_start, src.rate_requests = now, 0
        if src.rate_requests >= (src.rate_limit_per_hour or 60):
            raise SourceBlocked(f"Hourly request limit ({src.rate_limit_per_hour}) reached - "
                                "collection resumes in the next window")
        src.rate_requests += 1
        self.requests_made += 1

    def request(self, method: str, url: str, *, ok_statuses: tuple[int, ...] = (), **kw) -> httpx.Response:
        self._spend_request()
        r = self.client().request(method, url, **kw)
        if r.status_code in ok_statuses:
            return r
        if r.status_code in (401, 403):
            raise SourceBlocked(f"Access refused by source (HTTP {r.status_code}){_api_reason(r)} - "
                                "check the credential or permission; not bypassed")
        if r.status_code == 429:
            raise SourceBlocked("Source rate limit reached (HTTP 429) - collection paused until the next run")
        r.raise_for_status()
        return r

    def get(self, url: str, **kw) -> httpx.Response:
        return self.request("GET", url, **kw)

    def robots_allows(self, url: str) -> bool:
        parts = urlparse(url)
        rp = urllib.robotparser.RobotFileParser()
        try:
            self._spend_request()
            r = self.client().get(f"{parts.scheme}://{parts.netloc}/robots.txt")
        except httpx.HTTPError:
            return False  # cannot confirm permission -> do not collect
        if r.status_code in (401, 403):
            return False
        if r.status_code >= 400:
            return True  # no robots.txt published
        rp.parse(r.text.splitlines())
        ua = (self.cfg.get("user_agent") or USER_AGENT).split("/")[0]
        return rp.can_fetch(ua, url)


def _api_reason(r: httpx.Response) -> str:
    try:
        body = r.json()
    except ValueError:
        return ""
    err = body.get("error") if isinstance(body, dict) else None
    if isinstance(err, dict):
        reasons = [e.get("reason") for e in err.get("errors", []) if isinstance(e, dict) and e.get("reason")]
        return f": {', '.join(reasons) or err.get('message', '')}"[:160]
    if isinstance(err, str):
        return f": {err}"[:160]
    return ""


# ---------------------------------------------------------------- helpers

def parse_time(value: Any) -> datetime | None:
    """ISO 8601, RFC 822 or epoch seconds -> naive UTC datetime."""
    if value in (None, ""):
        return None
    try:
        if isinstance(value, (int, float)) or (isinstance(value, str) and re.fullmatch(r"\d{9,11}(\.\d+)?", value)):
            return datetime.fromtimestamp(float(value), tz=timezone.utc).replace(tzinfo=None)
        s = str(value).strip()
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            dt = parsedate_to_datetime(s)
        if dt.tzinfo:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt
    except (ValueError, TypeError, OverflowError):
        return None


def get_path(obj: Any, path: str) -> Any:
    """Resolve a dotted path such as 'data.items' or 'snippet.topLevelComment.snippet.textOriginal'."""
    if not path:
        return obj
    cur = obj
    for part in path.split("."):
        if cur is None:
            return None
        if isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                return None
        elif isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return None
    return cur


def _strip_html(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s or "")
    s = s.replace("&nbsp;", " ").replace("&amp;", "&").replace("&quot;", '"').replace("&#39;", "'")
    return re.sub(r"\s+", " ", s).strip()


def _query(ctx: FetchContext, joiner: str = " OR ", quote_phrases: bool = True, limit: int = 8) -> str:
    q = (ctx.cfg.get("query") or "").strip()
    if q:
        return q
    phrases = [p for p in ctx.phrases if p.strip()][:limit]
    return joiner.join(f'"{p}"' if quote_phrases and " " in p else p for p in phrases)


# ---------------------------------------------------------------- demo corpus

def fetch_demo(ctx: FetchContext) -> list[SignalItem]:
    corpus, base = demo_corpus.CORPORA[ctx.cfg["corpus"]]
    anchor = datetime.fromisoformat(ctx.cfg["anchor"])
    items = []
    for ref, hours, stype, author, text in corpus:
        pub = anchor - timedelta(hours=hours)
        if pub < ctx.since:
            continue
        items.append(SignalItem(ref=ref, text=text, published_at=pub, url=base + ref, author_ref=author,
                                signal_type=stype))
    return items


def fetch_demo_tenders(ctx: FetchContext) -> list[SignalItem]:
    anchor = datetime.fromisoformat(ctx.cfg["anchor"])
    items = []
    for ref, hours, deadline_days, text in demo_corpus.TENDERS:
        pub = anchor - timedelta(hours=hours)
        deadline = (anchor + timedelta(days=deadline_days)).strftime("%d-%m-%Y 15:00") if deadline_days is not None else ""
        items.append(SignalItem(ref=ref, text=text.format(deadline=deadline), published_at=pub,
                                url=demo_corpus.TENDER_BASE + ref, signal_type="tender",
                                extra={"title": text.split(". ")[0]}))
    return items


# ---------------------------------------------------------------- RSS / Atom

_ATOM = "{http://www.w3.org/2005/Atom}"


def _feed_urls(ctx: FetchContext) -> list[str]:
    urls = list(ctx.cfg.get("urls") or [])
    if ctx.cfg.get("url"):
        urls.insert(0, ctx.cfg["url"])
    out = []
    for u in urls:
        if "{query}" in u:
            q = _query(ctx, joiner=" OR ")
            if not q:
                continue
            u = u.replace("{query}", quote(q))
        out.append(u)
    return out


def parse_feed(content: bytes) -> list[dict]:
    root = ET.fromstring(content)
    entries = []
    for it in root.iter("item"):  # RSS 2.0
        link = (it.findtext("link") or "").strip() or None
        title = _strip_html(it.findtext("title") or "")
        entries.append({"id": (it.findtext("guid") or link or title).strip(), "title": title,
                         "summary": _strip_html(it.findtext("description") or ""), "link": link,
                         "published": it.findtext("pubDate") or it.findtext("{http://purl.org/dc/elements/1.1/}date"),
                         "author": it.findtext("author") or it.findtext("{http://purl.org/dc/elements/1.1/}creator")})
    for it in root.iter(f"{_ATOM}entry"):  # Atom (e.g. Google Alerts feeds)
        link_el = it.find(f"{_ATOM}link")
        link = link_el.get("href") if link_el is not None else None
        title = _strip_html(it.findtext(f"{_ATOM}title") or "")
        entries.append({"id": (it.findtext(f"{_ATOM}id") or link or title).strip(), "title": title,
                        "summary": _strip_html(it.findtext(f"{_ATOM}content") or it.findtext(f"{_ATOM}summary") or ""),
                        "link": link,
                        "published": it.findtext(f"{_ATOM}published") or it.findtext(f"{_ATOM}updated"),
                        "author": it.findtext(f"{_ATOM}author/{_ATOM}name")})
    return entries


def fetch_rss(ctx: FetchContext) -> list[SignalItem]:
    urls = _feed_urls(ctx)
    if not urls:
        raise SourceBlocked("No feed URL configured")
    items: list[SignalItem] = []
    for url in urls:
        if not ctx.robots_allows(url):
            raise SourceBlocked(f"robots.txt disallows {urlparse(url).netloc} - not bypassed")
        r = ctx.get(url)
        try:
            entries = parse_feed(r.content)
        except ET.ParseError as exc:
            raise ValueError(f"Feed at {urlparse(url).netloc} is not valid RSS/Atom: {exc}") from exc
        for e in entries:
            pub = parse_time(e["published"])
            if pub and pub < ctx.since:
                continue
            text = ". ".join(x for x in (e["title"], e["summary"]) if x)
            if not text:
                continue
            items.append(SignalItem(ref=e["id"][:290], text=text[:4000], published_at=pub, url=e["link"],
                                    author_ref=(e["author"] or None), extra={"title": e["title"]}))
    return items


# ---------------------------------------------------------------- Reddit (official Data API)

def fetch_reddit(ctx: FetchContext) -> list[SignalItem]:
    cid, secret = ctx.cfg.get("client_id", ""), ctx.secret
    subs = [s.strip().removeprefix("r/") for s in ctx.cfg.get("subreddits") or [] if s.strip()]
    if not cid or not secret:
        raise SourceBlocked("Reddit client ID and secret are not configured")
    if not subs:
        raise SourceBlocked("No subreddits configured")
    if not ctx.cfg.get("user_agent"):
        raise SourceBlocked("Reddit requires a descriptive User-Agent, e.g. 'web:leadintel:1.0 (by /u/yourname)'")
    tok = ctx.request("POST", "https://www.reddit.com/api/v1/access_token",
                      data={"grant_type": "client_credentials"}, auth=(cid, secret)).json()
    token = tok.get("access_token")
    if not token:
        raise SourceBlocked(f"Reddit did not issue a token: {tok.get('error', 'unknown error')}")
    headers = {"Authorization": f"Bearer {token}"}
    q = _query(ctx)
    days = (utcnow() - ctx.since).days
    window = "day" if days <= 1 else "week" if days <= 7 else "month" if days <= 31 else "year"
    items: list[SignalItem] = []
    for sub in subs:
        if q:
            r = ctx.get(f"https://oauth.reddit.com/r/{quote(sub)}/search", headers=headers,
                        params={"q": q, "restrict_sr": 1, "sort": "new", "t": window, "limit": 100, "raw_json": 1})
        else:
            r = ctx.get(f"https://oauth.reddit.com/r/{quote(sub)}/new", headers=headers,
                        params={"limit": 100, "raw_json": 1})
        for child in (r.json().get("data") or {}).get("children", []):
            d = child.get("data") or {}
            if d.get("over_18") or d.get("stickied") or d.get("removed_by_category"):
                continue
            pub = parse_time(d.get("created_utc"))
            if pub and pub < ctx.since:
                continue
            text = ". ".join(x for x in (d.get("title", "").strip(), (d.get("selftext") or "").strip()) if x)
            author = d.get("author")
            items.append(SignalItem(
                ref=d.get("name") or f"t3_{d.get('id')}", text=text[:4000], published_at=pub,
                url=f"https://www.reddit.com{d['permalink']}" if d.get("permalink") else None,
                author_ref=None if author in (None, "[deleted]") else f"u/{author}"))
        if r.headers.get("x-ratelimit-remaining") not in (None, "") and float(r.headers["x-ratelimit-remaining"]) < 1:
            ctx.notes.append("Reddit rate-limit window used up - remaining subreddits skipped this run")
            break
    return items


# ---------------------------------------------------------------- YouTube Data API v3 (comments)

YT = "https://www.googleapis.com/youtube/v3"


def fetch_youtube(ctx: FetchContext) -> list[SignalItem]:
    key = ctx.secret
    if not key:
        raise SourceBlocked("YouTube Data API key is not configured")
    q = _query(ctx, joiner="|", quote_phrases=True)
    if not q:
        raise SourceBlocked("No search phrases - add keywords or a query to the source")
    lookback = int(ctx.cfg.get("video_lookback_days") or 60)
    params = {"part": "snippet", "q": q, "type": "video", "order": "date", "key": key,
              "maxResults": min(int(ctx.cfg.get("max_videos") or 10), 50),
              "publishedAfter": (utcnow() - timedelta(days=lookback)).strftime("%Y-%m-%dT%H:%M:%SZ")}
    if ctx.cfg.get("region_code", "IN"):
        params["regionCode"] = ctx.cfg.get("region_code", "IN")
    if ctx.cfg.get("relevance_language", "en"):
        params["relevanceLanguage"] = ctx.cfg.get("relevance_language", "en")
    videos = ctx.get(f"{YT}/search", params=params).json().get("items", [])
    items: list[SignalItem] = []
    for v in videos:
        vid = get_path(v, "id.videoId")
        if not vid:
            continue
        r = ctx.get(f"{YT}/commentThreads", ok_statuses=(403, 404),
                    params={"part": "snippet", "videoId": vid, "order": "time", "maxResults": 100,
                            "textFormat": "plainText", "key": key})
        if r.status_code in (403, 404):
            reason = _api_reason(r)
            if r.status_code == 403 and "commentsDisabled" not in reason:
                raise SourceBlocked(f"YouTube refused access{reason} - collection paused")
            continue  # comments disabled, or video removed
        for th in r.json().get("items", []):
            c = get_path(th, "snippet.topLevelComment") or {}
            s = c.get("snippet") or {}
            pub = parse_time(s.get("publishedAt"))
            if pub and pub < ctx.since:
                continue
            text = (s.get("textOriginal") or s.get("textDisplay") or "").strip()
            if not text:
                continue
            channel = get_path(s, "authorChannelId.value")
            items.append(SignalItem(ref=f"yt:{c.get('id')}", text=text[:4000], published_at=pub,
                                    url=f"https://www.youtube.com/watch?v={vid}&lc={c.get('id')}",
                                    author_ref=f"yt:{channel}" if channel else None, signal_type="comment"))
    return items


# ---------------------------------------------------------------- Meta Graph API (Facebook Page / Instagram)

def _graph_get(ctx: FetchContext, url: str, params: dict | None = None) -> dict:
    """Graph API GET with the token in an Authorization header (kept out of URLs and logs)."""
    r = ctx.get(url, params=params, ok_statuses=(400,),
                headers={"Authorization": f"Bearer {ctx.secret}"})
    body = r.json() if r.content else {}
    err = body.get("error") if isinstance(body, dict) else None
    if err:
        code = err.get("code")
        msg = f"Meta Graph API error {code}: {err.get('message', '')}"[:300]
        if code in (190, 102, 10, 200, 3) or (isinstance(code, int) and 200 <= code < 300):
            raise SourceBlocked(msg + " - check the access token and app permissions; not bypassed")
        if code in (4, 17, 32, 613, 80001, 80002, 80006):
            raise SourceBlocked(msg + " - Meta rate limit reached; collection resumes next run")
        raise ValueError(msg)
    usage = r.headers.get("x-app-usage") or r.headers.get("x-business-use-case-usage")
    if usage:
        try:
            nums = re.findall(r'"(?:call_count|total_cputime|total_time)"\s*:\s*(\d+)', usage)
            if nums and max(int(n) for n in nums) >= 90:
                ctx.notes.append("Meta app usage above 90% - stopping early this run")
                body["_stop"] = True
        except ValueError:
            pass
    return body


def _graph_pages(ctx: FetchContext, url: str, params: dict, max_pages: int) -> list[dict]:
    rows: list[dict] = []
    body = _graph_get(ctx, url, params)
    for _ in range(max_pages):
        rows.extend(body.get("data") or [])
        nxt = get_path(body, "paging.next")
        if not nxt or body.get("_stop"):
            break
        body = _graph_get(ctx, nxt)  # 'next' already carries the query
    return rows


def fetch_meta(ctx: FetchContext) -> list[SignalItem]:
    cfg = ctx.cfg
    if not ctx.secret:
        raise SourceBlocked("Meta access token is not configured")
    base = f"https://graph.facebook.com/{cfg.get('api_version') or 'v23.0'}"
    modes = cfg.get("modes") or ["page_comments", "ig_comments"]
    per_run = min(int(cfg.get("posts_per_run") or 25), 100)
    pages = max(1, min(int(cfg.get("max_pages") or 2), 10))
    since_unix = int(ctx.since.replace(tzinfo=timezone.utc).timestamp())
    page_id, ig_id = str(cfg.get("page_id") or "").strip(), str(cfg.get("ig_user_id") or "").strip()
    items: list[SignalItem] = []

    if "page_comments" in modes:
        if not page_id:
            raise SourceBlocked("Facebook Page ID is not configured")
        posts = _graph_pages(ctx, f"{base}/{page_id}/posts",
                             {"fields": "id,message,created_time,permalink_url", "limit": per_run}, 1)
        for post in posts:
            comments = _graph_pages(ctx, f"{base}/{post['id']}/comments",
                                    {"fields": "id,message,created_time,permalink_url,from{id}",
                                     "filter": "stream", "order": "reverse_chronological",
                                     "since": since_unix, "limit": 100}, pages)
            for c in comments:
                if get_path(c, "from.id") == page_id:
                    continue  # the business's own replies
                text = (c.get("message") or "").strip()
                pub = parse_time(c.get("created_time"))
                if not text or (pub and pub < ctx.since):
                    continue
                items.append(SignalItem(
                    ref=f"fb:{c['id']}", text=text[:4000], published_at=pub,
                    url=c.get("permalink_url") or post.get("permalink_url"),
                    author_ref=f"fb:{get_path(c, 'from.id')}" if get_path(c, "from.id") else None,
                    signal_type="comment",
                    extra={"own_channel": True, "channel": "Facebook Page",
                           "post_context": (post.get("message") or "")[:300]}))

    if "ig_comments" in modes or "ig_hashtags" in modes:
        if not ig_id:
            raise SourceBlocked("Instagram Business account ID is not configured")

    if "ig_comments" in modes:
        media = _graph_pages(ctx, f"{base}/{ig_id}/media",
                             {"fields": "id,caption,timestamp,permalink,comments_count", "limit": per_run}, 1)
        for m in media:
            if not m.get("comments_count"):
                continue
            comments = _graph_pages(ctx, f"{base}/{m['id']}/comments",
                                    {"fields": "id,text,timestamp,from", "limit": 50}, pages)
            for c in comments:
                if get_path(c, "from.id") == ig_id:
                    continue
                text = (c.get("text") or "").strip()
                pub = parse_time(c.get("timestamp"))
                if not text or (pub and pub < ctx.since):
                    continue
                items.append(SignalItem(
                    ref=f"ig:{c['id']}", text=text[:4000], published_at=pub, url=m.get("permalink"),
                    author_ref=f"ig:{get_path(c, 'from.id')}" if get_path(c, "from.id") else None,
                    signal_type="comment",
                    extra={"own_channel": True, "channel": "Instagram",
                           "post_context": (m.get("caption") or "")[:300]}))

    if "ig_hashtags" in modes:
        tags = [t.strip().lstrip("#") for t in cfg.get("hashtags") or [] if t.strip()]
        if not tags:
            raise SourceBlocked("No hashtags configured")
        for tag in tags[:30]:  # Meta allows 30 unique hashtags per account per 7 days
            found = _graph_get(ctx, f"{base}/ig_hashtag_search", {"user_id": ig_id, "q": tag}).get("data") or []
            if not found:
                continue
            media = _graph_pages(ctx, f"{base}/{found[0]['id']}/recent_media",
                                 {"user_id": ig_id, "fields": "id,caption,timestamp,permalink", "limit": 50}, pages)
            for m in media:
                text = (m.get("caption") or "").strip()
                pub = parse_time(m.get("timestamp"))
                if not text or (pub and pub < ctx.since):
                    continue
                items.append(SignalItem(ref=f"ig:{m['id']}", text=text[:4000], published_at=pub,
                                        url=m.get("permalink"), signal_type="post",
                                        extra={"channel": f"Instagram #{tag}"}))
    return items


# ---------------------------------------------------------------- generic JSON API (licensed providers)

def _auth(ctx: FetchContext) -> tuple[dict, dict, Any]:
    kind = ctx.cfg.get("auth_type", "bearer")
    secret = ctx.secret
    headers, params, auth = {}, {}, None
    if kind == "none":
        return headers, params, auth
    if not secret:
        raise SourceBlocked("API credential is not configured")
    if kind == "bearer":
        headers["Authorization"] = f"Bearer {secret}"
    elif kind == "header":
        headers[ctx.cfg.get("auth_header") or "X-API-Key"] = secret
    elif kind == "query":
        params[ctx.cfg.get("auth_param") or "api_key"] = secret
    elif kind == "basic":
        user, _, pw = secret.partition(":")
        auth = (user, pw)
    else:
        raise SourceBlocked(f"Unknown auth type '{kind}'")
    return headers, params, auth


STANDARD_FIELDS = ("ref", "text", "published_at", "url", "author_ref")


def fetch_json_api(ctx: FetchContext) -> list[SignalItem]:
    cfg = ctx.cfg
    url = cfg.get("url", "")
    if not url.startswith("https://"):
        raise SourceBlocked("Provider URL must use https://")
    headers, params, auth = _auth(ctx)
    params.update(cfg.get("params") or {})
    if cfg.get("query_param"):
        q = _query(ctx)
        if q:
            params[cfg["query_param"]] = q
    if cfg.get("since_param"):
        params[cfg["since_param"]] = (int(ctx.since.replace(tzinfo=timezone.utc).timestamp())
                                      if cfg.get("since_format") == "epoch" else ctx.since.strftime("%Y-%m-%dT%H:%M:%SZ"))
    fmap = {"ref": "id", "text": "text", "published_at": "published_at", "url": "url", "author_ref": "",
            **(cfg.get("fields") or {})}
    method = (cfg.get("method") or "GET").upper()
    items: list[SignalItem] = []
    cursor = None
    for _page in range(max(1, int(cfg.get("max_pages") or 1))):
        p = dict(params)
        if cursor and cfg.get("cursor_param"):
            p[cfg["cursor_param"]] = cursor
        if method == "POST":
            r = ctx.request("POST", url, headers=headers, json=p, auth=auth)
        else:
            r = ctx.get(url, headers=headers, params=p, auth=auth)
        body = r.json()
        rows = get_path(body, cfg.get("items_path", "")) or []
        if not isinstance(rows, list):
            raise ValueError(f"items_path '{cfg.get('items_path', '')}' did not resolve to a list")
        for row in rows:
            text_paths = fmap["text"] if isinstance(fmap["text"], list) else [fmap["text"]]
            text = ". ".join(str(get_path(row, t)).strip() for t in text_paths if get_path(row, t))
            ref = get_path(row, fmap["ref"])
            if not text or ref in (None, ""):
                continue
            pub = parse_time(get_path(row, fmap["published_at"]))
            if pub and pub < ctx.since:
                continue
            author = get_path(row, fmap["author_ref"]) if fmap.get("author_ref") else None
            link = get_path(row, fmap["url"]) if fmap.get("url") else None
            # Any other mapped field (e.g. title, authority, deadline, estimated_value, emd, location) travels as extra
            extra = {k: get_path(row, path) for k, path in fmap.items()
                     if k not in STANDARD_FIELDS and isinstance(path, str) and get_path(row, path) not in (None, "")}
            items.append(SignalItem(ref=str(ref)[:290], text=_strip_html(text)[:4000], published_at=pub,
                                    url=str(link) if link else None, author_ref=str(author) if author else None,
                                    signal_type=cfg.get("signal_type", "post"), extra=extra))
        cursor = get_path(body, cfg["next_path"]) if cfg.get("next_path") else None
        if not cursor:
            break
    return items


# ---------------------------------------------------------------- push webhook buffer

def fetch_webhook_buffer(ctx: FetchContext) -> list[SignalItem]:
    if ctx.db is None:
        return []
    rows = ctx.db.scalars(select(SourceItem).where(
        SourceItem.source_id == ctx.src.id, SourceItem.received_at >= ctx.since)).all()
    return [SignalItem(ref=r.ref, text=r.text, published_at=r.published_at, url=r.url, author_ref=r.author_ref,
                       signal_type=r.signal_type, extra=r.extra or {}) for r in rows
            if not (r.published_at and r.published_at < ctx.since)]


# ---------------------------------------------------------------- registry

@dataclass
class ConnectorSpec:
    key: str
    label: str
    fetch: Callable[[FetchContext], list[SignalItem]] | None
    source_type: str
    needs_secret: bool
    secret_label: str = ""
    description: str = ""
    config_fields: list[dict] = field(default_factory=list)
    default_permitted_fields: list[str] = field(default_factory=lambda: ["text", "timestamp", "url"])
    terms_hint: str = ""
    default_retention_days: int = 90


def _f(key, label, kind="text", help="", required=False, placeholder=""):
    return {"key": key, "label": label, "kind": kind, "help": help, "required": required, "placeholder": placeholder}


REGISTRY: dict[str, ConnectorSpec] = {s.key: s for s in [
    ConnectorSpec(
        "rss", "RSS / Atom feed", fetch_rss, "public_web", False,
        description="Feeds that publishers offer for automated reading, including Google Alerts feeds. "
                    "robots.txt is checked before every run.",
        config_fields=[_f("urls", "Feed URLs", "list", "One per line. Use {query} to insert the search phrases.", True,
                          "https://www.google.com/alerts/feeds/…")],
        terms_hint="Confirm the publisher permits automated reading and reuse for lead research."),
    ConnectorSpec(
        "reddit_api", "Reddit (official Data API)", fetch_reddit, "official_api", True, "Client secret",
        description="Searches chosen subreddits for posts matching the search phrases, using an app-only OAuth token.",
        config_fields=[_f("client_id", "Client ID", required=True),
                       _f("user_agent", "User-Agent", required=True, placeholder="web:leadintel:1.0 (by /u/yourname)"),
                       _f("subreddits", "Subreddits", "list", "One per line, e.g. pune, IndianHomeDecor", True),
                       _f("query", "Query override", help="Leave blank to use the saved search phrases.")],
        default_permitted_fields=["text", "timestamp", "url", "author_ref"],
        terms_hint="Commercial use of the Reddit Data API needs Reddit's approval. Record the approval reference "
                   "before approving this source.",
        default_retention_days=30),
    ConnectorSpec(
        "youtube_api", "YouTube comments (Data API v3)", fetch_youtube, "official_api", True, "API key",
        description="Finds recent videos for the search phrases and reads their public top-level comments.",
        config_fields=[_f("region_code", "Region code", placeholder="IN"),
                       _f("relevance_language", "Language", placeholder="en"),
                       _f("max_videos", "Videos per run", "number", "Each run costs ~100 quota units plus 1 per video."),
                       _f("video_lookback_days", "Video age (days)", "number"),
                       _f("query", "Query override", help="Leave blank to use the saved search phrases.")],
        default_permitted_fields=["text", "timestamp", "url", "author_ref"],
        terms_hint="YouTube API Services Terms: stored API data must be refreshed or deleted within 30 days.",
        default_retention_days=30),
    ConnectorSpec(
        "meta_graph", "Facebook Page & Instagram (Meta Graph API)", fetch_meta, "official_api", True,
        "Page access token",
        description="Comments on your own Facebook Page and Instagram Business posts, and (after Meta app review) "
                    "recent public Instagram posts for chosen hashtags. Belongs to one workspace.",
        config_fields=[_f("page_id", "Facebook Page ID", placeholder="1234567890"),
                       _f("ig_user_id", "Instagram Business account ID", placeholder="1784…"),
                       _f("modes", "What to collect", "list",
                          "One per line: page_comments, ig_comments, ig_hashtags", True,
                          "page_comments\nig_comments"),
                       _f("hashtags", "Hashtags", "list", "For ig_hashtags. Max 30 different hashtags per 7 days.",
                          placeholder="puneinteriors\nwakadhomes"),
                       _f("posts_per_run", "Recent posts to check", "number", "Default 25"),
                       _f("api_version", "Graph API version", placeholder="v23.0")],
        default_permitted_fields=["text", "timestamp", "url"],
        terms_hint="Meta Platform Terms. Page and Instagram comments need pages_read_engagement / "
                   "instagram_manage_comments; hashtag search needs Instagram Public Content Access (app review).",
        default_retention_days=30),
    ConnectorSpec(
        "json_api", "Licensed provider (JSON API)", fetch_json_api, "licensed_provider", True, "API key / token",
        description="Any social listening or data provider you hold a licence for, mapped with JSON paths.",
        config_fields=[_f("url", "Endpoint URL", required=True, placeholder="https://api.provider.com/v1/mentions"),
                       _f("method", "Method", "select:GET,POST"),
                       _f("auth_type", "Auth", "select:bearer,header,query,basic,none"),
                       _f("auth_header", "Auth header name", placeholder="X-API-Key"),
                       _f("auth_param", "Auth query parameter", placeholder="api_key"),
                       _f("items_path", "Items path", help="Dotted path to the list of results, e.g. data.results"),
                       _f("fields", "Field mapping", "json", "JSON: ref, text (path or list), published_at, url, author_ref. "
                          "For tenders also: title, authority, reference_no, deadline, estimated_value, emd, location",
                          placeholder='{"ref":"id","text":["title","body"],"published_at":"created_at","url":"link"}'),
                       _f("query_param", "Query parameter", placeholder="q"),
                       _f("since_param", "Since parameter", placeholder="from"),
                       _f("since_format", "Since format", "select:iso,epoch"),
                       _f("params", "Extra parameters", "json", placeholder='{"lang":"en","country":"IN"}'),
                       _f("next_path", "Next-page cursor path", placeholder="meta.next_cursor"),
                       _f("cursor_param", "Cursor parameter", placeholder="cursor"),
                       _f("max_pages", "Max pages per run", "number")],
        terms_hint="Record the licence or contract reference and the fields it covers."),
    ConnectorSpec(
        "webhook", "Provider push (signed webhook)", fetch_webhook_buffer, "licensed_provider", True, "Signing secret",
        description="A licensed provider pushes items to a signed webhook; saved searches read them from the buffer.",
        terms_hint="Record the licence reference. Items are kept only for the source's retention period."),
    ConnectorSpec("demo_corpus", "Demo dataset (fictional)", fetch_demo, "public_web", False,
                  description="Built-in fictional posts for demonstrations."),
    ConnectorSpec("demo_tenders", "Demo tender notices (fictional)", fetch_demo_tenders, "public_web", False,
                  description="Built-in fictional tender notices for demonstrations."),
    ConnectorSpec("enquiry_form", "First-party enquiry form", None, "first_party_form", False,
                  description="Voluntary submissions with notice and consent (push-only)."),
    ConnectorSpec("upload", "Licensed file upload", None, "licensed_upload", False,
                  description="CSV/JSON files the customer is licensed to process (push-only)."),
]}

CONNECTORS = {k: s.fetch for k, s in REGISTRY.items() if s.fetch is not None}
CREATABLE = ("rss", "reddit_api", "youtube_api", "meta_graph", "json_api", "webhook", "enquiry_form", "upload")


def spec_dict(s: ConnectorSpec) -> dict:
    return {"key": s.key, "label": s.label, "source_type": s.source_type, "needs_secret": s.needs_secret,
            "secret_label": s.secret_label, "description": s.description, "config_fields": s.config_fields,
            "default_permitted_fields": s.default_permitted_fields, "terms_hint": s.terms_hint,
            "default_retention_days": s.default_retention_days, "searchable": s.fetch is not None,
            "creatable": s.key in CREATABLE}


def sign_webhook(secret: str, body: bytes) -> str:
    import hashlib
    import hmac
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


__all__ = ["SignalItem", "SourceBlocked", "FetchContext", "REGISTRY", "CONNECTORS", "spec_dict", "sign_webhook",
           "parse_feed", "parse_time", "get_path"]
