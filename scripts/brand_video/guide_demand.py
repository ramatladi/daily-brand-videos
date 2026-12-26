"""Which how-to titles do people really search for on YouTube? One title a line; prints YES or no with the real searches.

    python -m scripts.brand_video.guide_demand "How to Calculate GPA" "How to Balance Chemical Equations"
Search suggestions are only reachable from GitHub, so run it with the "Guide check" workflow (input: titles, split by |).
"""

import sys

from .demand import Demand, queries

ABOUT = "in excel google sheets online on calculator by hand formula example step from to for a the and between"


def main(titles):
    demand = Demand(brand="contifield")
    for title in titles:
        search = demand(title, f"{title} {ABOUT}")
        found = demand.ask(queries(title)[0]) if queries(title) else []
        print(f"DEMAND {'YES' if search else 'no '} | {title} | {search or '-'} | " + "; ".join(found[:6]))


if __name__ == "__main__":
    main([title.strip() for argument in sys.argv[1:] for title in argument.split("|") if title.strip()])
