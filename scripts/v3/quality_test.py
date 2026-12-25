"""Bad titles from the channels, 11 to 25 December 2026. People and companies in the worst mistranslations are replaced by made-up ones."""
import unittest
from datetime import date

from scripts.v3.publish import held_faults, shortfall
from scripts.v3.quality import claim_faults, item_faults, overdue, past_date, promise_fault, same_story, shorter, story_faults, text_faults, title_faults, translation_faults

TRANSLATIONS = [   # language, original headline, what the channel published
    ("fr", "La BCE retient des oiseaux et des cours d'eau pour le recto des futurs billets en euros", "The ECB holds birds and water courses for the rectum of future euro bills"),
    ("de", "SpaceX fängt beide Starship-Stufen nach einem Testflug auf", "SpaceX starts both Starship stairs after a test flight"),
    ("he", "הפועל ירושלים גברה על מכבי רמת גן 75:82 ושמרה על מאזן מושלם בליגה", "At the end of the season, Jerusalem won 75:82 and ⁇ ins a perfect balance in the league."),
    ("de", "Urteil im Mautprozess gegen Max Muster erwartet", "Judgment in the murder trial against Max Muster"),
    ("no", "Selskapet saksøkes etter ulykken i Bergen", "Company accused of accident in Bergen"),
    ("de", "Tesla Assisted Driving darf in der Schweiz eingeführt werden", "Tesla Assisted Driving to be introduced in Sweden"),
    ("de", "Einbruchsversuch im Museum Langmatt in Baden: Zwei Polizisten verletzt", "Explosion at the Langmatt Museum in Baden: Two police officers injured"),
    ("de", "EU verhängt Rekordstrafe von 1,9 Milliarden Euro gegen TikTok", "EU imposes $1.9 billion fine on TikTok"),
    ("no", "Stortingspresident fikk brusgave fra Gene Simmons", "The President of the United States received a sweat gift from Gene Simmons"),
    ("no", "Nordlys kan bli synlig over hele landet fra klokken 20 i kveld", "Northern lights will be visible throughout the country from 20 p.m."),
    ("he", "דנה לוי ויואב כהן נמצאים בזוגיות", "Dana and Yoav Cohen are married."),
    ("de", "Schlagzeuger sterben in Metal-Bands nicht früher als andere Musiker", "Shooters die in metal bands not earlier than other musicians"),
    ("de", "Saluschnyj tritt als Botschafter in London zurück", "Saluschnyj returns as ambassador to London"),
]


class QualityTests(unittest.TestCase):
    def test_unfinished_titles_are_held(self):
        for title in ("Shoots in the January break, bookings in July: a – One Journal Tip | Glacier Models #shorts",
                      "Canal Stroke: holding a steady beat when the drum – One Quick Tip | Nuna Gaming #shorts",
                      "Canal Stroke: holding a steady beat when the drum", "Shoots in the January break, bookings in July: a",
                      "The ECB holds birds and water courses for the rectum of future euro... | Global Newsflix Luxembourg",
                      "Westpac says technical fault affecting online banking is resolved +... | Global Newsflix New Zealand",
                      "Dating in Singapore, where the flat question comes – One Journal Tip | MutualChapter #shorts",
                      "Dating in Sweden through fika, forest paths and the", "Dell Alienware 16 vs Dell Alienware 16 | TenthCommerce #shorts", "Daniel Kinahan to stay in prison as bail hearing set for", "Netanyahu: \"Don't talk to me"):
            self.assertTrue(title_faults(title), title)
        self.assertIn("cut from the middle of its headline", title_faults("Alles Walzer! Dating in Austria between coffee", "Alles Walzer! Dating in Austria between coffee houses and balls"))

    def test_finished_titles_pass(self):
        for title in ("Make a Link QR Code and Save It as a PNG | Frontier36 #shorts", "HP ProBook 4 G2I AI: 2 Things to Pair It With | TenthCommerce #shorts",
                      "What to Pair With the HP Pro Tower 290 G9 E Pci Desktop PC | TenthCommerce", "Pulse Orchard | Hit the note at the harvest line | Nuna Gaming #shorts",
                      "Ready to Say ‘I Love You’? Ask This First | MutualChapter", "Johannesburg cuts power and water to Nigerian consulate over R8.1m debt | Global Newsflix",
                      "Kragerø artist Jonny Andvik paints with old techniques | Global Newsflix Norway", "What is the Fed waiting for? | Global Newsflix"):
            self.assertEqual([], title_faults(title), title)

    def test_broken_text_is_held(self):
        for text in ("⁇ ins", "caf\ufffd", "lavpris\u00adjedene", "RenÃ©e", "it&amp;s", "Tour of 東京", "from 20 p.m.", "on February 30"):
            self.assertTrue(text_faults(text), text)
        for text in ("Reykjavík, Ødegaard, Māori, São Paulo and Łódź", "5 p.m. on 29 February", "a 10 μm beam", "It’s 31 December"):
            self.assertEqual([], text_faults(text), text)

    def test_published_mistranslations_are_caught(self):
        for language, source, english in TRANSLATIONS:
            self.assertTrue(translation_faults(source, english, language), english)

    def test_right_translations_pass(self):
        for language, source, english in (
                ("fr", TRANSLATIONS[0][1], "ECB shortlists birds and rivers for the front of future euro notes"),
                ("de", TRANSLATIONS[1][1], "SpaceX catches both Starship stages after a test flight"),
                ("de", TRANSLATIONS[3][1], "Verdict expected in toll trial of Max Muster"),
                ("de", TRANSLATIONS[7][1], "EU fines TikTok a record 1.9 billion euros"),
                ("no", TRANSLATIONS[4][1], "Company sued over the accident in Bergen"),
                ("nl", "PSV pakt op de valreep een punt tegen Atlético Madrid", "PSV snatch a late point against Atlético Madrid")):
            self.assertEqual([], translation_faults(source, english, language), english)

    def test_headline_figures_must_be_in_the_story(self):
        self.assertTrue(claim_faults("Consulate owes R9.1m", "The city says it owes R8.1m."))
        self.assertTrue(claim_faults("Prices rise 5%", "Prices rose by 5 rand."))
        self.assertEqual([], claim_faults("Third child, 1,200 jobs and 2.50%", "Three jobs: 1200 posts, their third, 2.5 per cent"))
        self.assertTrue(claim_faults("100 jobs go", "It cuts 10 jobs."))

    def test_the_script_must_cover_the_title(self):
        road_town = "Here’s one idea from the Contifield article. A petition carried through Road Town in 1949."
        self.assertTrue(promise_fault("Independence Day Timor Leste | Contifield #shorts", road_town))
        self.assertIn("opens with a greeting instead of the subject", item_faults({"title": "Road Town petition 1949"}, [road_town]))
        self.assertEqual([], item_faults({"title": "Dating a Single Dad | MutualChapter"}, ["Dating a single dad? His calendar was full before you arrived."]))

    def test_one_event_in_two_wordings_is_one_story(self):
        self.assertTrue(same_story("Lee Majors, star of ‘The Six Million Dollar Man,’ dies at 87", "The Six Million Dollar Man star Lee Majors dies aged 87"))
        self.assertTrue(same_story("China reports three MERS cases in Urumqi, first since 2015", "China reports first MERS cases since 2015 in Urumqi"))
        self.assertFalse(same_story("New Zealand reach 240-4 at stumps on Day 1 in Adelaide", "New Zealand take narrow lead over Australia on day three in Perth"))
        self.assertFalse(same_story("William and Kate share Christmas pictures", "King Charles records Christmas message"))

    def test_dated_headlines_expire(self):
        """Contifield's preview picked "Public holidays this week: 9–15 November 2026" on 25 December."""
        day = date(2026, 12, 25)
        self.assertEqual(date(2026, 11, 15), past_date("Public holidays this week: 9–15 November 2026", day))
        for title in ("Public holidays this week: 21–27 December 2026", "Storm of 3 November 2026 remembered", "Laptop deals under R9,000"):
            self.assertIsNone(past_date(title, day), title)

    def test_news_that_has_been_overtaken_is_held(self):
        """The South African preview of 25 December told a bail ruling "due on Wednesday, 23 December"."""
        day = date(2026, 12, 25)
        for line in ("The application is due for a ruling on Wednesday, 23 December.", "Families can follow Santa online on December 24."):
            self.assertIsNotNone(overdue(line, day), line)
        for line in ("Spacewalks are planned for Dec. 24 and Dec. 26.", "He was arrested on 23 December.", "The rule will start on 2 January.",
                     "Trials will begin on January 11 2027.", "The store will close at 5 p.m."):
            self.assertIsNone(overdue(line, day), line)
        self.assertTrue(story_faults("Bail bid awaits judgment", ["The ruling is due on 23 December."], day=day))

    def test_shorter_ends_at_a_complete_clause_or_not_at_all(self):
        self.assertEqual("Shoots in the January break, bookings in July", shorter("Shoots in the January break, bookings in July: a season plan for Kyiv students", 60))
        self.assertEqual("Getting on with stylists and hair and make-up crews in Portugal",
                         shorter("Chair, rail and mirror: getting on with stylists and hair and make-up crews in Portugal", 85))
        self.assertIsNone(shorter("Counting the replacement days before Ramadan begins in the southern hemisphere", 40))

    def test_an_upload_is_checked_again_and_a_hold_is_a_warning(self):
        news = "In this Short: full script\n\n1. ⁇ ins a balance. It did.\n   https://globalnewsflix.com/a/1/x\n\nRead more Israel news on Global Newsflix:\nx\n\nImage credits\n1. Photo: וואלה"
        self.assertTrue(held_faults({"title": "Jerusalem wins again in the league", "description": news}))
        fine = news.replace("⁇ ins a balance. It did.", "Jerusalem wins again in the league. It did.")
        self.assertEqual([], held_faults({"title": "Jerusalem wins again in the league", "description": fine}))   # the agency's Hebrew name is a credit
        self.assertEqual("warning", shortfall({"short": {}}, {}, {}, {"short": "cut off with dots"})[0])


if __name__ == "__main__":
    unittest.main()
