"""Przypadki do oceny modeli z oczekiwanymi wynikami (dane obrazow: tests/eval/data, generator: make_data.py)."""

from __future__ import annotations

DOCUMENTS = [
    ("faktura_spotify_roczna.pdf", [("spotify", "239.88", "PLN", "yearly")]),
    ("faktura_netflix_netto_vat.pdf", [("netflix", "49.00", "PLN", "monthly")]),
    ("faktura_openai_usd.pdf", [("chatgpt", "20.00", "USD", "monthly")]),
    ("faktura_dazn_eur.pdf", [("dazn", "29.99", "EUR", "monthly")]),
    ("faktura_dwie_strony_m365.pdf", [("microsoft 365", "1234.50", "PLN", "yearly")]),
    ("skan_canal_plus.jpg", [("canal", "59.00", "PLN", "monthly")]),
    ("appstore_subskrypcje.png", [("apple music", "21.99", "PLN", "monthly"), ("icloud", "4.99", "PLN", "monthly"),
                                  ("tinder", "59.99", "PLN", "monthly"), ("duolingo", "239.99", "PLN", "yearly")]),
    ("bank_powiadomienia.png", [("netflix", "49.00", "PLN", None), ("spotify", "26.99", "PLN", None)]),
    ("google_play.png", [("disney", "37.99", "PLN", "monthly"), ("max", "29.99", "PLN", "monthly")]),
    ("dlugi_zrzut.png", [("youtube", "29.99", "PLN", "monthly"), ("storytel", "39.90", "PLN", "monthly"),
                         ("xbox", "54.99", "PLN", "monthly"), ("nordvpn", "249.00", "PLN", "yearly"),
                         ("canva", "53.99", "PLN", "monthly"), ("legimi", "34.99", "PLN", "monthly")]),
    ("email_xbox.png", [("xbox", "54.99", "PLN", "monthly")]),
    ("bez_subskrypcji.png", []),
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
    ("Netflix to 67 zł, Spotify mam rocznie za 239,88, a z Disneya zrezygnowałem; dodaj Audible 39,90",
     {"Netflix": ("67", "monthly"), "Spotify": ("239.88", "yearly"), "HBO Max": ("39.99", "monthly"),
      "Audible": ("39.90", "monthly")}),
    ("hbo już nie mam i spotify kosztuje 29,99",
     {"Netflix": ("49", "monthly"), "Disney+": ("37.99", "monthly"), "Spotify": ("29.99", "monthly")}),
    ("Disney płacę raz w roku 379,90 zł",
     {"Netflix": ("49", "monthly"), "Disney+": ("379.90", "yearly"), "Spotify": ("26.99", "monthly"),
      "HBO Max": ("39.99", "monthly")}),
    ("Mam też Tidal za 29,99 i YouTube Premium 29,99 zł miesięcznie",
     {"Netflix": ("49", "monthly"), "Disney+": ("37.99", "monthly"), "Spotify": ("26.99", "monthly"),
      "HBO Max": ("39.99", "monthly"), "Tidal": ("29.99", "monthly"), "YouTube Premium": ("29.99", "monthly")}),
]

PREFERENCES = [
    ("Chcę uporządkować subskrypcje, ale bez płacenia kar", {"avoid_penalties": True}),
    ("Zostaw mi po jednej platformie do filmów i muzyki", {"duplicates": 1.0}),
    ("Tnij śmiało, nie obchodzi mnie ile usług wyleci", {"aggressiveness": 1.0}),
    ("Pozbądź się tego, z czego nie korzystam, i zostaw Spotify", {"usage": 1.0, "keep": ["Spotify"]}),
    ("Netflixa nie ruszaj, resztę oceń", {"keep": ["Netflix"]}),
]
