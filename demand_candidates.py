from scripts.brand_video import guides
from scripts.brand_video.demand import Demand
from scripts.brand_video.journals import fetch_public
d, used = Demand(brand="contifield"), []
for _ in range(10):
    try:
        plan = guides.select_guide("contifield", "2026-12-26", used_urls=used, demand=d)
    except ValueError as error:
        print("DEMAND", error); break
    used.append(plan["source"]["url"])
    pages = set(plan["source"]["pages"].values())
    for page in pages:
        fetch_public(page)
    print("DEMAND live", plan["source"]["url"], len(pages), "linked pages load")
print("DEMAND planned", len(used))
