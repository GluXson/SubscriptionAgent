"""Model-evaluation cases with expected results (image data: tests/eval/data, generator: make_data.py)."""

from __future__ import annotations

DOCUMENTS = [
    ("invoice_spotify_yearly.pdf", [("spotify", "239.88", "PLN", "yearly")]),
    ("invoice_netflix_net_vat.pdf", [("netflix", "49.00", "PLN", "monthly")]),
    ("invoice_openai_usd.pdf", [("chatgpt", "20.00", "USD", "monthly")]),
    ("invoice_dazn_eur.pdf", [("dazn", "29.99", "EUR", "monthly")]),
    ("invoice_two_pages_m365.pdf", [("microsoft 365", "1234.50", "PLN", "yearly")]),
    ("scan_canal_plus.jpg", [("canal", "59.00", "PLN", "monthly")]),
    ("appstore_subscriptions.png", [("apple music", "21.99", "PLN", "monthly"), ("icloud", "4.99", "PLN", "monthly"),
                                  ("tinder", "59.99", "PLN", "monthly"), ("duolingo", "239.99", "PLN", "yearly")]),
    ("bank_notifications.png", [("netflix", "49.00", "PLN", None), ("spotify", "26.99", "PLN", None)]),
    ("google_play.png", [("disney", "37.99", "PLN", "monthly"), ("max", "29.99", "PLN", "monthly")]),
    ("long_screenshot.png", [("youtube", "29.99", "PLN", "monthly"), ("storytel", "39.90", "PLN", "monthly"),
                         ("xbox", "54.99", "PLN", "monthly"), ("nordvpn", "249.00", "PLN", "yearly"),
                         ("canva", "53.99", "PLN", "monthly"), ("legimi", "34.99", "PLN", "monthly")]),
    ("email_xbox.png", [("xbox", "54.99", "PLN", "monthly")]),
    ("no_subscriptions.png", []),
]

DOMAINS = [
    ("storytel.com", "subscription"), ("legimi.pl", "subscription"), ("nordvpn.com", "subscription"),
    ("tidal.com", "subscription"), ("crunchyroll.com", "subscription"), ("allegro.pl", "program"),
    ("empik.com", "program"), ("amazon.pl", "program"), ("mediaexpert.pl", "none"), ("google.com", "none"),
    ("mbank.pl", "none"), ("olx.pl", "none"), ("wp.pl", "none"), ("pyszne.pl", "none"), ("ceneo.pl", "none"),
]

OVERLAPS = [
    (["Netflix", "HBO Max", "Spotify", "Tidal", "Audible", "Xbox Game Pass", "ChatGPT Plus", "Claude Pro",
      "Dropbox", "Google One", "Duolingo"],
     [{"Netflix", "HBO Max"}, {"Spotify", "Tidal"}, {"ChatGPT Plus", "Claude Pro"}, {"Dropbox", "Google One"}]),
    (["Disney+", "SkyShowtime", "Player.pl", "Storytel", "Empik Go", "Legimi", "NordVPN"],
     [{"Disney+", "SkyShowtime", "Player.pl"}, {"Storytel", "Empik Go", "Legimi"}]),
    (["Spotify", "Audible", "Netflix", "Canva Pro"], []),
]

LIST = [("Netflix", "49", "monthly"), ("Disney+", "37.99", "monthly"), ("Spotify", "26.99", "monthly"),
        ("HBO Max", "39.99", "monthly")]

CORRECTIONS = [
    ("Netflix is 67 PLN, I pay Spotify yearly 239.88, I cancelled Disney; add Audible 39.90",
     {"Netflix": ("67", "monthly"), "Spotify": ("239.88", "yearly"), "HBO Max": ("39.99", "monthly"),
      "Audible": ("39.90", "monthly")}),
    ("i no longer have hbo and spotify costs 29.99",
     {"Netflix": ("49", "monthly"), "Disney+": ("37.99", "monthly"), "Spotify": ("29.99", "monthly")}),
    ("I pay Disney once a year 379.90 PLN",
     {"Netflix": ("49", "monthly"), "Disney+": ("379.90", "yearly"), "Spotify": ("26.99", "monthly"),
      "HBO Max": ("39.99", "monthly")}),
    ("I also have Tidal for 29.99 and YouTube Premium 29.99 PLN monthly",
     {"Netflix": ("49", "monthly"), "Disney+": ("37.99", "monthly"), "Spotify": ("26.99", "monthly"),
      "HBO Max": ("39.99", "monthly"), "Tidal": ("29.99", "monthly"), "YouTube Premium": ("29.99", "monthly")}),
]

PREFERENCES = [
    ("I want to tidy up my subscriptions, but without paying penalties", {"avoid_penalties": True}),
    ("Leave me one platform for films and one for music", {"duplicates": 1.0}),
    ("Cut boldly, I don't care how many services go", {"aggressiveness": 1.0}),
    ("Get rid of what I don't use, and keep Spotify", {"usage": 1.0, "keep": ["Spotify"]}),
    ("Don't touch Netflix, assess the rest", {"keep": ["Netflix"]}),
]
