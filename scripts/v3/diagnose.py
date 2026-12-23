"""Temporary: say why each article of a small edition is not usable. Reads only; never publishes."""
import collections
import json
from datetime import timezone

from scripts.edition_video import source as S


def report(edition, now):
    now = now.astimezone(timezone.utc)
    now_ms = int(now.timestamp() * 1000)
    page = S.EditionPage()
    page.feed(S.fetch(S.edition_url(edition)).decode())
    rows = json.loads(S.fetch(f"{S.SITE}/api/articles.json?country={edition}"))
    print("DIAG", edition, "front links", len(page.articles), "feed rows", len(rows),
          "feed countries", dict(collections.Counter(r.get("country") for r in rows)))
    print("DIAG newest feed dates", sorted((str(r.get("reported")) for r in rows), reverse=True)[:15])
    links = dict(page.articles)
    for r in rows:
        if r.get("country") == edition and S.site_url(r.get("url")):
            links.setdefault(r["id"], S.site_url(r["url"]))
    tally = collections.Counter()
    for article_id, url in list(links.items())[:80]:
        try:
            html = S.fetch(url).decode()
        except Exception as error:
            tally[f"fetch {type(error).__name__}"] += 1
            continue
        a = S.ArticlePage(); a.feed(html); a.close()
        age = (now_ms - (a.published_ms or a.valid_until - S.NEWS_WINDOW_MS)) / 86400000
        story = S.read_story(html, article_id, edition, now_ms, S.STALE_FALLBACK_MS)
        why = []
        if a.info.get("c") != edition: why.append(f"country {a.info.get('c')}")
        if age > 7: why.append("older than 7 days")
        if not S.article_photo(a): why.append("no matching photo")
        if not a.credit: why.append("no credit")
        if not a.paragraphs: why.append("no paragraphs")
        if story and not S.substantial(story): why.append("too short")
        if not why and story is None: why.append("other")
        tally[", ".join(why) or "usable"] += 1
        if a.info.get("c") == edition:
            print("DIAG", article_id, a.lang, f"{age:.1f}d", ", ".join(why) or "usable", "|", str(a.info.get("t"))[:60])
    print("DIAG TALLY", edition, dict(tally))
