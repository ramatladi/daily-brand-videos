from pathlib import Path
from scripts.brand_video import guides
from scripts.brand_video.demand import Demand
def reader(u, media=False):
    f = Path("site" + u.replace("https://contifield.com", "") + ".html")
    return f.read_bytes() if f.exists() else b'<a href="/x">x</a>'
d, used = Demand(brand="contifield"), []
while True:
    try:
        plan = guides.select_guide("contifield", "2026-12-26", used_urls=used, demand=d, reader=reader)
    except ValueError as error:
        print("DEMAND", error); break
    used.append(plan["source"]["url"]); print("DEMAND", plan["video"]["title"], "||", plan["short"]["title"])
print("DEMAND planned", len(used))
