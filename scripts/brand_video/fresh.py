"""What a demo brand (Contifield, Frontier36, Nuna Gaming) shows today: never something already on its channel.

Each requested kind is chosen on its own, because a morning uses a Short and a video while an evening uses one more
Short. Order: one unposted tool demo for all kinds, then an unposted demo per kind, then the site's newest unposted
guide. A source that fails to load or verify is reported and the next one is tried. When nothing is left the run
fails with the reason: it never renders an item that publishing would only skip."""

import sys

from .demos_catalog import unposted_demos

MAX_DEMO_TRIES = 2


class NothingNew(RuntimeError):
    """Every source for this brand is on the channel already or could not be used."""


def groups(brand, day, kinds, used_titles):
    """[(kinds, demo offerings to try)]: together when one demo covers every kind, otherwise kind by kind."""
    together = unposted_demos(brand, day, used_titles, kinds)
    if together:
        return [(tuple(kinds), together)]
    alone = [((kind,), unposted_demos(brand, day, used_titles, (kind,))) for kind in kinds]
    without = tuple(kind for (kind,), demos in alone if not demos)   # these share one guide, so guides last longer
    return [group for group in alone if group[1]] + ([(without, [])] if without else [])


def fresh_items(brand, day, kinds, used, folder, *, demo_source, guide_plan, guide_capture, guides_only=False):
    """{kind: (cut, capture)} for every requested kind. The three callables do the site work."""
    items, taken = {}, {"urls": list(used["urls"]), "titles": list(used["titles"])}
    failures, plan = [], None
    choices = [(tuple(kinds), [])] if guides_only else groups(brand, day, kinds, used["titles"])
    for wanted, offerings in choices:
        found = None
        for number, offering in enumerate(offerings[:MAX_DEMO_TRIES]):
            try:
                plan, captures = demo_source(offering, folder / f"demo-{len(items)}-{number}")
                found = {kind: (plan[kind], captures[kind]) for kind in wanted}
                break
            except Exception as error:   # the site changed or was slow: say so and use the next source
                failures.append(f"demo {offering}: {type(error).__name__}: {error}")
                print(f"::warning::{brand} {failures[-1][:600]}", file=sys.stderr)
        if found is None:
            try:
                guide = guide_plan(taken, wanted)
                found = {kind: (guide[kind], guide_capture(guide, folder / f"guide-{len(items)}-{kind}", kind))
                         for kind in wanted}
                taken["urls"].append(guide["source"]["url"])
                print(f"V3_GUIDE {brand} {','.join(wanted)}: {guide['source']['url']} showing "
                      + " ".join(guide["source"].get("images") or guide["source"].get("pages", {}).values()))
            except Exception as error:
                failures.append(f"guide: {type(error).__name__}: {error}")
                print(f"::error::{brand} {','.join(wanted)}: nothing new to publish. {failures[-1][:1500]}", file=sys.stderr)
                continue
        items.update(found)
    if not items:
        raise NothingNew(f"{brand}: nothing new to publish. " + " | ".join(failures))
    return items
