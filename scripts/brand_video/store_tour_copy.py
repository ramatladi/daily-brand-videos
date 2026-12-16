"""Narration for the weekly TenthCommerce store tour: six angles and several lines per department.

Every number and brand name is filled in from the live store on the day. The fixed wording only describes the kinds
of product each department's own filter lists (checked 16 Dec 2026), so a line never promises something that isn't
on the shelf. {count} is the live product count in words; {brands} is the one or two brands with most listings.
"""

import re

ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
        "seventeen eighteen nineteen").split()
TENS = "zero ten twenty thirty forty fifty sixty seventy eighty ninety".split()


def spoken(n):
    """1213 -> 'one thousand two hundred and thirteen', so the narrator never reads a count as a year."""
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10] + (f"-{ONES[n % 10]}" if n % 10 else "")
    if n < 1000:
        return f"{ONES[n // 100]} hundred" + (f" and {spoken(n % 100)}" if n % 100 else "")
    if n < 1_000_000:
        rest = n % 1000
        return f"{spoken(n // 1000)} thousand" + (f"{' and' if rest < 100 else ''} {spoken(rest)}" if rest else "")
    raise ValueError("Unexpectedly large product count")


# slug: (spoken name, three video lines, three Short lines)
DEPARTMENTS = {
    "laptops-tablets": ("laptops, tablets and phones", (
        "Laptops, tablets and phones. {count} of them, from everyday notebooks to smartphones. {brands} fill most of this shelf, so start with screen size, then narrow it down.",
        "This is where most people start: laptops, tablets and phones. There are {count} listings today, led by {brands}. Every card shows the key specs before you even open it.",
        "Laptops, tablets and phones share one department, with {count} choices. Pick a product type at the top, set a budget, and the list shrinks to what suits you."), (
        "Laptops, tablets and phones: {count} of them.",
        "{count} laptops, tablets and phones, led by {brands}.",
        "Something to carry: {count} laptops, tablets and phones.")),
    "desktops": ("desktops and all-in-ones", (
        "Desktops and all-in-ones. {count} machines for a desk that stays put, from tiny office PCs to full workstations, with {brands} out in front.",
        "If your computer never leaves the desk, look here. {count} desktops, all-in-ones and thin clients. An all-in-one builds the PC into the screen, so there's one less box.",
        "Next, desktops. {count} listings, including workstations for heavier jobs. You'll see {brands} most often."), (
        "{count} desktops and all-in-ones.",
        "Desktops and all-in-ones, {count} strong.",
        "For the desk: {count} desktops and all-in-ones.")),
    "monitors-projectors": ("monitors and projectors", (
        "Monitors and projectors, {count} in all. A second screen is one of the simplest upgrades you can make, and there are wall mounts here too.",
        "Now the big pictures. {count} monitors, projectors and mounts, with {brands} leading the way. Check the inputs against the ports on your machine.",
        "Monitors for the desk, projectors for the meeting room. {count} listings, and the product type filter splits them in one tap."), (
        "{count} monitors and projectors.",
        "Bigger pictures: {count} monitors and projectors.",
        "Screens next. {count} monitors and projectors.")),
    "printers-ink": ("printers, ink and toner", (
        "Printers, ink and toner. {count} listings, and most of them are the supplies that keep a printer running. Search by your cartridge number and you'll land on the right one.",
        "Out of toner? This department holds {count} printers, cartridges, drums and maintenance kits. {brands} take up the most space.",
        "Here's the supply room: {count} printers, ink cartridges and toners. The part number on your old cartridge is the fastest way through it."), (
        "Printers, ink and toner: {count} listings.",
        "Out of ink? {count} printers and supplies.",
        "{count} printers, cartridges and toners.")),
    "storage": ("storage and memory", (
        "Storage and memory. {count} ways to get more room or more speed: solid state drives, portable drives, memory modules and SD cards.",
        "Running out of space? {count} drives, memory modules and cards live here, led by {brands}. Match the form factor to your machine before you order.",
        "Storage and memory, {count} listings. A portable drive is an easy place to start a backup, and extra memory helps when you keep a lot open."), (
        "{count} drives and memory upgrades.",
        "More space, more speed: {count} storage and memory listings.",
        "Storage and memory, {count} of them.")),
    "power-ups": ("power and UPS", (
        "Power and UPS. {count} products that keep you running when the lights go out: UPS units, batteries and power banks. {brands} lead this one.",
        "This department is all about staying on. {count} UPS units, replacement batteries, power banks and distribution units. A UPS gives you time to save your work and shut down properly.",
        "Backup power next. {count} listings from {brands} and others, from a power bank for your bag to a UPS for a server rack."), (
        "Backup power: {count} products.",
        "{count} ways to stay on when the power goes off.",
        "Power and UPS, with {count} listings.")),
    "keyboards-mice": ("keyboards and mice", (
        "Keyboards and mice. {count} of the things you actually touch all day, including matching sets and mouse pads.",
        "Small upgrade, big difference. {count} keyboards, mice and combos, with {brands} leading. A matching set is the quickest way to clear up a desk.",
        "Keyboards and mice: {count} listings. If you type for a living, this is a good department to linger in."), (
        "{count} keyboards and mice.",
        "For your hands: {count} keyboards and mice.",
        "Keyboards and mice, {count} in all.")),
    "audio-wearables": ("audio and wearables", (
        "Audio and wearables. {count} headsets, earphones, speakers and smartwatches, for calls, for focus, and for the walk home.",
        "Better sound lives here. {count} listings, from headsets to conference phones. {brands} show up the most.",
        "Now listen in: {count} headsets, headphones, speakers and speakerphones. For long days of calls, a proper headset earns its place."), (
        "{count} headsets, speakers and wearables.",
        "Better sound: {count} audio and wearable listings.",
        "Audio and wearables, {count} choices.")),
    "bags-cases": ("bags and cases", (
        "Bags and cases. {count} ways to protect what you just bought: laptop bags, sleeves, and cases for phones and tablets.",
        "Before anything leaves the house, stop here. {count} bags, sleeves and cases, led by {brands}. Check the size on the listing against your screen.",
        "Bags and cases, {count} listings. Find your screen size first, then pick the style."), (
        "{count} bags and cases to carry it.",
        "Protect it: {count} bags, sleeves and cases.",
        "Bags and cases, {count} of them.")),
    "networking": ("networking and security", (
        "Networking and security. A focused shelf of {count} items, including network cards, transceivers and security cameras.",
        "For the people who keep everyone else online: {count} networking and security products, with {brands} at the front.",
        "Networking and security is compact, at {count} listings, but it's where you'll find the specialist cards and controllers."), (
        "{count} networking and security items.",
        "Networking and security: {count} listings.",
        "For the server room: {count} networking parts.")),
    "servers-components": ("servers and components", (
        "Servers and components. {count} listings, from complete servers to racks, rails and processors.",
        "Behind every business there's a room like this one. {count} servers, racks and parts, mostly from {brands}.",
        "The heavy machinery: {count} servers, rack accessories and components. If you know the part number, search for it directly."), (
        "{count} servers and components.",
        "Servers, racks and parts: {count}.",
        "The heavy machinery: {count} server listings.")),
    "software-support": ("software, licences and support", (
        "Software, licences and support. {count} listings that don't need much shelf space: operating systems, office software, security, and extended warranties.",
        "Not everything comes in a box. Here are {count} software licences, warranties and support options.",
        "Software and support, {count} listings. It's worth a look before you check out, because you'll find warranty options here too."), (
        "{count} software and support options.",
        "Software, licences and warranties: {count}.",
        "Not in a box: {count} licences and support plans.")),
    "accessories": ("accessories and cables", (
        "Accessories and cables. {count} of the small things that make everything else work: adapters, chargers, docking stations and webcams.",
        "The drawer everyone needs. {count} cables, chargers, adapters and docks. One good dock can tidy up a whole desk.",
        "Accessories and cables is a big one, with {count} listings. If something won't plug in, the answer is probably here."), (
        "{count} accessories and cables.",
        "The useful drawer: {count} cables, chargers and docks.",
        "And the bits that connect it all: {count} accessories.")),
}

# Orders. "listed" is the store's own order; "big" and "small" sort by live product count.
DESK = ("desktops", "monitors-projectors", "keyboards-mice", "audio-wearables", "accessories", "storage", "power-ups",
        "printers-ink", "laptops-tablets", "bags-cases", "networking", "servers-components", "software-support")
WORK = ("servers-components", "networking", "software-support", "power-ups", "desktops", "laptops-tablets",
        "monitors-projectors", "printers-ink", "storage", "keyboards-mice", "audio-wearables", "accessories", "bags-cases")
STUDY = ("laptops-tablets", "bags-cases", "storage", "audio-wearables", "keyboards-mice", "accessories",
         "monitors-projectors", "printers-ink", "software-support", "power-ups", "desktops", "networking", "servers-components")

# key, order, services (in speaking order), accent (BGR), video title, video hook, video outro, Short title, Short hook,
# Short outro. The video and the Short of one week always use different angles.
ANGLES = (
    {"key": "front-to-back", "order": "listed", "services": ("product", "shipping", "ordering", "business", "affiliates"),
     "accent": (44, 178, 255),
     "title": "Online Tech Store Tour: All {departments} Departments, Front to Back",
     "hook": "Come in, the store's open. This is TenthCommerce, {total} products across {departments} departments, and we're walking through every one of them.",
     "outro": "That's the whole store, front to back. Pick the department you need and have a proper look around.",
     "short_title": "Whole Tech Store Tour: {total_digits} Products, {departments} Departments",
     "short_hook": "The whole of TenthCommerce, every department, one quick walk. Ready?",
     "short_outro": "That's {total} products in one lap."},
    {"key": "build-a-desk", "order": DESK, "services": ("product", "compare", "shipping", "ordering", "students"),
     "accent": (150, 200, 60),
     "title": "Build Your Whole Desk Setup: A Tour of Every Tech Department",
     "hook": "Picture an empty desk. By the end of this tour of TenthCommerce, you'll know where to find everything that goes on it, under it and around it.",
     "outro": "From an empty desk to a finished setup, without leaving the one store.",
     "short_title": "Empty Desk to Full Setup: Every Department in One Tour",
     "short_hook": "Empty desk. One store. Let's fill it, with every department at TenthCommerce.",
     "short_outro": "Desk done. And that was every department."},
    {"key": "by-the-numbers", "order": "big", "services": ("product", "shipping", "compare", "ordering", "affiliates"),
     "accent": (235, 140, 90),
     "title": "{total_digits} Tech Products, Counted: Biggest Department to Smallest",
     "hook": "Which department at TenthCommerce is the biggest? We're counting down all {departments}, from the fullest shelf to the smallest. Make your guess now.",
     "outro": "Add it all up and you get {total} products. Did you guess the biggest one?",
     "short_title": "Guess the Biggest Department: Tech Store Countdown",
     "short_hook": "Guess the biggest department at TenthCommerce. Here's every one, smallest first.",
     "short_outro": "Did you get it right?", "short_order": "small"},
    {"key": "business-buyer", "order": WORK, "services": ("business", "compare", "ordering", "shipping", "product"),
     "accent": (200, 170, 40),
     "title": "Buying Tech for a Business? Tour Every Department First",
     "hook": "If you buy the technology where you work, this one's for you. It's a full tour of TenthCommerce, starting in the server room.",
     "outro": "Server room to laptop bag, that's every department, and the paperwork is covered too.",
     "short_title": "Office Tech From Server Room to Laptop Bag: Full Tour",
     "short_hook": "Buying tech for the office? Here's all of TenthCommerce, starting in the server room.",
     "short_outro": "Server room to laptop bag, all in one store."},
    {"key": "study-kit", "order": STUDY, "services": ("students", "product", "compare", "shipping", "ordering"),
     "accent": (190, 120, 235),
     "title": "Student Tech Guide: Tour the Whole Store Before You Buy",
     "hook": "New term, new kit? Walk through all of TenthCommerce with us, starting with what goes in a student's bag and ending in the server room.",
     "outro": "Start with the laptop, protect it, back it up, and add the rest when you need it.",
     "short_title": "What Goes in a Student Tech Kit? Full Store Tour",
     "short_hook": "Packing for a new term? Tour every department at TenthCommerce, starting with what goes in your bag.",
     "short_outro": "Laptop first. The rest can follow."},
    {"key": "hidden-corners", "order": "small", "services": ("product", "affiliates", "compare", "shipping", "ordering"),
     "accent": (120, 110, 245),
     "title": "The Tech Store Corners Most People Skip: Full Department Tour",
     "hook": "Most people walk into a tech store and head straight for the laptops. At TenthCommerce, let's do it backwards and start with the quiet corners.",
     "outro": "Now you've seen the corners most visitors walk straight past, and the crowded shelves too.",
     "short_title": "Tech Store Tour in Reverse: The Quiet Corners First",
     "short_hook": "Most people skip these corners of TenthCommerce. We're starting there.",
     "short_outro": "Quiet corners, crowded shelves, all of it seen."},
)

# Store services. Each is (path, heading to glide to, required live wording, lines). A service is dropped when the page
# no longer says what the line says.
SERVICES = {
    "shipping": ("/shipping/", None, (r"R\s?250", r"\b14 days\b", r"\b21 days\b", r"tracking number"), (
        "Delivery is simple. It's a flat two hundred and fifty rand per order, in South Africa or abroad. Expect around fourteen days locally and twenty-one internationally, with a tracking number by email.",
        "Wherever you are, delivery is a flat two hundred and fifty rand per order. On average that's fourteen days within South Africa and twenty-one days elsewhere. Import duties, if your country charges them, are paid on arrival.")),
    "ordering": ("/how-it-works/", None, (r"(?:[Nn]o|don['’]t need an|without an) account", r"within 3 days", r"invoice"), (
        "When you're ready, check out without opening an account. The invoice arrives by email, and you have three days to pay it.",
        "Checkout doesn't ask for an account. You place the order, the invoice lands in your inbox, and you pay it within three days.")),
    "business": ("/business/", None, (r"quotation", r"tax number", r"PO reference"), (
        "Buying for an organisation? Turn your cart into a printable quotation, add your purchase order reference, and have the invoice made out to your company.",
        "For companies and schools, there's a quotation you can print or save, and invoices that carry your company name and tax number.")),
    "compare": ("/compare/", None, (r"[Cc]ompare up to 4",), (
        "Can't decide? You can compare up to four products side by side, and search by the manufacturer's part number.",
        "Every product card has a compare box. Tick up to four and you'll see them side by side.")),
    "students": ("/students/", None, (r"[Ss]tudents?", r"[Ss]tudy kit|[Kk]its?\b", r"currency"), (
        "Students get their own corner, with study kits put together for university life, and prices shown in local currency.",
        "There's a page just for students too, with study kits to start from and prices shown in your own currency.")),
    "affiliates": ("/affiliates/", None, (r"25\s?%", r"waiting list"), (
        "And if you enjoy recommending good tech, there's an affiliate programme with up to twenty-five percent commission. You can join the waiting list now.",
        "One more door: the affiliate programme. Recommend products you like, earn up to twenty-five percent, and join the waiting list from this page.")),
}
PRODUCT_LINES = (
    "Open any product and you get the full picture: photos, price, stock, and the specifications in plain view. Further down, the store shows how it compares and what goes well with it.",
    "Let's step inside one listing. Price and stock are at the top, specifications below, and then suggestions for what it pairs with.",
    "Here's what a product page looks like up close. Check the specifications, see how it compares with similar models, and save it for later if you're not ready.",
)


def fill(text, **values):
    out = text.format(**values)
    # A count can open a sentence: "three hundred laptops" -> "Three hundred laptops".
    return re.sub(r"(^|[.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), out)
