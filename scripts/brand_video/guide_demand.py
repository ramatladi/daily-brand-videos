"""Which how-to titles do people really search for on YouTube? One title a line; prints YES or no with the real searches.

    python -m scripts.brand_video.guide_demand "How to Calculate GPA" "How to Balance Chemical Equations"
    python -m scripts.brand_video.guide_demand --stock nunagaming   (every guide on the site, judged exactly as the picker does)
Search suggestions are only reachable from GitHub, so run it with the "Guide check" workflow (input: titles, split by |).
"""

import sys
from datetime import date

from .demand import Demand, queries
from .journals import GUIDES, SITES, covered_plan, discover, fetch_public, parse_page, read_journal, real_searches

ABOUT = "in excel google sheets online on calculator by hand formula example step from to for a the and between"


def stock(brand, *, demand=None, reader=fetch_public):
    """Print which of a site's guides or journal articles answer a real search, newest first; returns how many do. A journal
    article must also pass what the picker checks next (its own photo, a section that covers the search), or the reason is shown."""
    site, found = (GUIDES.get(brand) or SITES[brand]), 0
    demand = demand or Demand(brand=site.title)
    links = discover(site, reader)
    for url in links:
        try:
            page = parse_page(reader(url))
        except (OSError, ValueError) as error:
            print(f"STOCK ??? | {url} | {error}")
            continue
        offered = real_searches(demand, page.title, " ".join(page.sections))
        search = next(offered, None)
        if search and brand in SITES:
            try:
                search = covered_plan(brand, read_journal(site, url, page, date.today()), page, search, offered)[1]
            except (OSError, ValueError) as error:
                print(f"STOCK no  | {url} | {page.title} | {search}: {error}")
                continue
        found += bool(search)
        print(f"STOCK {'YES' if search else 'no '} | {url} | {page.title} | {search or '-'}")
    print(f"STOCK_TOTAL {brand}: {found} of {len(links)} guides answer a real search")
    return found


def main(titles):
    demand = Demand(brand="contifield")
    for title in titles:
        search = demand(title, f"{title} {ABOUT}")
        found = demand.ask(queries(title)[0]) if queries(title) else []
        print(f"DEMAND {'YES' if search else 'no '} | {title} | {search or '-'} | " + "; ".join(found[:6]))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--stock"]:
        sys.exit(0 if stock(sys.argv[2]) else "No guide on this site answers a real search")
    main([title.strip() for argument in sys.argv[1:] for title in argument.split("|") if title.strip()])
