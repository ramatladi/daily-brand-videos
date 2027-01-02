"""Record two Nuna Gaming puzzles solved for real (Towers of Hanoi and Wolf Goat Cabbage).

Both puzzles always start from the same position, so a fixed, provably correct solution plays them
on the live site without any test hook. The game's own win screen ("CHALLENGE COMPLETE") is the proof.
"""

import re

# Wolf Goat Cabbage: (passenger key, label). 1 wolf, 2 goat, 3 cabbage, 0 alone; Space crosses.
FERRY_PLAN = (("2", "goat"), ("0", "alone"), ("1", "wolf"), ("2", "goat"),
              ("3", "cabbage"), ("0", "alone"), ("2", "goat"))


def hanoi_moves(disks, source=1, target=3, spare=2):
    """The shortest Towers of Hanoi solution as (from, to) peg numbers."""
    if disks == 0:
        return []
    return (hanoi_moves(disks - 1, source, spare, target) + [(source, target)]
            + hanoi_moves(disks - 1, spare, target, source))


def parse_pegs(description):
    """Read 'Peg 1 bottom to top 4, 3, 2, 1; Peg 2 bottom to top empty; ...' into lists."""
    pegs = []
    for number in (1, 2, 3):
        found = re.search(rf"Peg {number} bottom to top ([^;.]+)", description)
        if not found:
            return None
        values = found.group(1).strip()
        pegs.append([] if values == "empty" else [int(v) for v in re.findall(r"\d+", values)])
    return pegs


def shelf_link(page, title):
    """The game's own link on the shelf. The shelf opens with 20 of its 112 games (seen 2 Jan 2027), so look the game up by name."""
    page.get_by_role("searchbox", name="Find a game", exact=True).fill(title)
    link = page.get_by_role("link", name=f"Play {title}", exact=True)
    link.wait_for(state="visible", timeout=10_000)
    return link


def _open_puzzle(page, proof, title):
    from playwright.sync_api import expect

    shelf_link(page, title).click()
    dialog = page.get_by_role("dialog", name=title, exact=True)
    expect(dialog.get_by_text("FREE PLAY", exact=True)).to_be_visible()
    board = dialog.locator("#game-canvas")
    expect(board).to_be_visible()
    with proof.frame("tool", board):
        pass
    with proof.frame("input", board):
        dialog.get_by_role("button", name="Start game", exact=True).click()
        page.wait_for_timeout(900)
    return dialog, board


def _status(dialog):
    details = dialog.locator("details.text-game-status")
    if not details.evaluate("el => el.open"):
        details.evaluate("el => { el.open = true; }")
    dialog.page.wait_for_timeout(150)
    text = dialog.locator("#accessible-state").inner_text()
    details.evaluate("el => { el.open = false; }")
    return text


def _confirm_win(dialog, title):
    from playwright.sync_api import expect

    from .demos import DemoError

    overlay = dialog.locator("#game-overlay")
    try:
        expect(overlay).to_be_visible(timeout=5000)
        expect(dialog.locator("#overlay-eyebrow")).to_have_text("CHALLENGE COMPLETE")
    except AssertionError as error:
        raise DemoError(f"{title} did not show its win screen: {dialog.locator('#game-message').inner_text()}") from error
    score = int(re.sub(r"[^0-9]", "", dialog.locator("#game-score").inner_text()) or "0")
    if score <= 0:
        raise DemoError(f"{title} finished without a score")
    return score, dialog.locator("#overlay-detail").inner_text()


def towers_of_hanoi(page, proof, _day):
    from .demos import DemoError

    title = "Towers of Hanoi"
    dialog, board = _open_puzzle(page, proof, title)
    pegs = parse_pegs(_status(dialog))
    if not pegs or pegs[1] or pegs[2] or pegs[0] != sorted(pegs[0], reverse=True) or not pegs[0]:
        raise DemoError(f"{title} did not start with the whole tower on peg 1: {pegs}")
    disks = len(pegs[0])
    moves = hanoi_moves(disks)
    with proof.frame("result", board, dwell=2500):
        for source, target in moves:
            page.keyboard.press(str(source))
            page.wait_for_timeout(260)
            page.keyboard.press(str(target))
            page.wait_for_timeout(620)
        score, detail = _confirm_win(dialog, title)
    with proof.frame("verification", board, dwell=2500):   # the win screen, for the video's last line
        pass
    final = parse_pegs(_status(dialog))
    if not final or final[2] != list(range(disks, 0, -1)):
        raise DemoError(f"{title} tower did not end on peg 3: {final}")
    return {"mode": "free play", "disks": disks, "moves": len(moves), "minimum_moves": 2 ** disks - 1,
            "score": score, "win_screen": detail}


def wolf_goat_cabbage(page, proof, _day):
    from .demos import DemoError

    title = "Wolf Goat Cabbage"
    dialog, board = _open_puzzle(page, proof, title)
    start = _status(dialog)
    if start.count("on near bank") != 4:
        raise DemoError(f"{title} did not start with everyone on the near bank: {start}")
    with proof.frame("result", board, dwell=2500):
        for key, _label in FERRY_PLAN:
            page.keyboard.press(key)
            page.wait_for_timeout(450)
            page.keyboard.press("Space")
            page.wait_for_timeout(1100)
        score, detail = _confirm_win(dialog, title)
    with proof.frame("verification", board, dwell=2500):   # the win screen, for the video's last line
        pass
    final = _status(dialog)
    if final.count("on far bank") != 4:
        raise DemoError(f"{title} did not end with everyone on the far bank: {final}")
    return {"mode": "free play", "crossings": len(FERRY_PLAN), "score": score, "win_screen": detail}


CAPTURES = {"towers-of-hanoi": towers_of_hanoi, "wolf-goat-cabbage": wolf_goat_cabbage}


def catalog(cut):
    # The titles open with what people type: as "How to solve Towers of Hanoi in the fewest moves" and "The goat is the key"
    # neither puzzle answered a real search (demand.py), so both stayed unposted while the channel was empty (25 Dec 2026 to 1 Jan 2027).
    return {
        "towers-of-hanoi": (
            "Towers of Hanoi", "https://nunagaming.com/games/towers-of-hanoi/", (
                cut("Tower of Hanoi Game: 4 Disks Solved in 15 Moves | Nuna Gaming",
                    "Watch a real Towers of Hanoi game on Nuna Gaming solved in the fewest possible moves, and learn the simple pattern behind it.",
                    ["Towers of Hanoi solution", "how to solve Towers of Hanoi", "Nuna Gaming", "free puzzle game"],
                    ("tool", "This is Towers of Hanoi on Nuna Gaming. The whole tower starts on peg one, and the goal is to move it to peg three."),
                    ("input", "Press the number of a peg to pick up its top disk, then the number of the peg where it should go. A larger disk can never sit on a smaller one."),
                    ("result", "The trick is to think small. To move the whole tower, first move everything above the biggest disk out of the way, move the biggest disk, then rebuild the smaller tower on top of it."),
                    ("result", "Repeat that idea at every size and the tower crosses in the fewest possible moves: fifteen moves for four disks."),
                    ("verification", "The game shows Challenge complete and a score, so every move here followed the rules.")),
                cut("Tower of Hanoi Puzzle: The Trick to the Fewest Moves | Nuna Gaming",
                    "A real Towers of Hanoi solution on Nuna Gaming, played move by move.",
                    ["Towers of Hanoi", "Nuna Gaming puzzle"],
                    ("input", "In Towers of Hanoi on Nuna Gaming, press a peg's number to lift its top disk, then the peg where it goes."),
                    ("result", "Move the smaller disks aside, move the biggest disk, then rebuild on top of it. The game confirms the win.")),
            )),
        "wolf-goat-cabbage": (
            "Wolf Goat Cabbage", "https://nunagaming.com/games/wolf-goat-cabbage/", (
                cut("Wolf Goat Cabbage Puzzle: Solved in Seven Crossings | Nuna Gaming",
                    "Watch the classic wolf, goat and cabbage river crossing solved for real on Nuna Gaming, and see why the goat is the key.",
                    ["wolf goat cabbage puzzle", "river crossing puzzle solution", "Nuna Gaming", "logic puzzle game"],
                    ("tool", "This is Wolf Goat Cabbage on Nuna Gaming. The farmer must ferry a wolf, a goat and a cabbage across the river, one passenger at a time."),
                    ("input", "Choose a passenger with one for the wolf, two for the goat, three for the cabbage or zero to cross alone, then press Space to cross."),
                    ("result", "The danger is what stays behind. The wolf eats the goat and the goat eats the cabbage whenever the farmer is on the other bank."),
                    ("result", "So the goat goes first, and later it rides back once so the wolf and the cabbage are never left with it. Seven crossings bring everyone over."),
                    ("verification", "The game shows Challenge complete, with all three safe on the far bank.")),
                cut("Wolf Goat Cabbage Game: Why the Goat Goes First | Nuna Gaming",
                    "A real solution to the wolf, goat and cabbage river crossing puzzle on Nuna Gaming.",
                    ["wolf goat cabbage", "Nuna Gaming logic puzzle"],
                    ("input", "Pick a passenger by number in Wolf Goat Cabbage on Nuna Gaming, then press Space to cross."),
                    ("result", "Take the goat first and bring it back once. Seven crossings get everyone over safely, and the game confirms it.")),
            )),
    }


PROMOTION = {
    "towers-of-hanoi": (
        "Play Towers of Hanoi on Nuna Gaming",
        "Try to match the fewest moves yourself. Play Towers of Hanoi at Nuna Gaming dot com.",
        ("This free-play recording moves a four-disk tower from peg 1 to peg 3 in 15 moves, the fewest possible. Press a peg's number to lift its top disk, then the number of the peg where it goes.",
         "The pattern: move the smaller disks out of the way, move the largest disk, then rebuild the smaller tower on top of it. The Chill level has three disks if you want an easier start."),
        ("Press 1, 2 or 3 to pick a peg, then the peg to drop on. A larger disk never rests on a smaller one.",), (),
    ),
    "wolf-goat-cabbage": (
        "Play Wolf Goat Cabbage on Nuna Gaming",
        "Can you find the crossing order yourself? Play Wolf Goat Cabbage at Nuna Gaming dot com.",
        ("This free-play recording ferries the wolf, goat and cabbage across in seven crossings. Choose 1 wolf, 2 goat, 3 cabbage or 0 alone, then press Space to cross.",
         "Never leave the wolf with the goat, or the goat with the cabbage, without the farmer. The goat crosses first and comes back once."),
        ("Pick a passenger with 0 to 3, then press Space to cross the river.",), (),
    ),
}
