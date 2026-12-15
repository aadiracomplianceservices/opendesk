"""Countries and cities for the location drop-downs, plus helpers to match job locations.

Each city has coordinates (for the radius check) and other spellings (Köln = Cologne = Koeln),
so a job listed as "Cologne, Germany" matches when you pick Köln.
"""

from __future__ import annotations

import math
import re
import unicodedata

# country -> (other names for the country, {city: (lat, lon, [other spellings])})
COUNTRIES: dict[str, tuple[list[str], dict[str, tuple[float, float, list[str]]]]] = {
    "Germany": (["germany", "deutschland"], {
        "Aachen": (50.776, 6.084, []),
        "Augsburg": (48.370, 10.898, []),
        "Bergisch Gladbach": (50.992, 7.136, []),
        "Berlin": (52.520, 13.405, []),
        "Bielefeld": (52.030, 8.532, []),
        "Bochum": (51.482, 7.216, []),
        "Bonn": (50.737, 7.098, []),
        "Braunschweig": (52.269, 10.521, ["brunswick"]),
        "Bremen": (53.079, 8.802, []),
        "Bremerhaven": (53.540, 8.581, []),
        "Chemnitz": (50.828, 12.921, []),
        "Darmstadt": (49.873, 8.651, []),
        "Dortmund": (51.514, 7.468, []),
        "Dresden": (51.050, 13.738, []),
        "Duisburg": (51.434, 6.762, []),
        "Düren": (50.804, 6.493, ["dueren"]),
        "Düsseldorf": (51.227, 6.773, ["duesseldorf"]),
        "Erfurt": (50.978, 11.029, []),
        "Erlangen": (49.590, 11.004, []),
        "Eschborn": (50.143, 8.569, []),
        "Eschweiler": (50.817, 6.272, []),
        "Essen": (51.456, 7.012, []),
        "Frankfurt am Main": (50.110, 8.682, ["frankfurt"]),
        "Frechen": (50.912, 6.811, []),
        "Freiburg im Breisgau": (47.999, 7.842, ["freiburg"]),
        "Gelsenkirchen": (51.518, 7.086, []),
        "Göttingen": (51.541, 9.916, ["goettingen"]),
        "Gütersloh": (51.906, 8.378, ["guetersloh"]),
        "Hagen": (51.367, 7.463, []),
        "Halle (Saale)": (51.483, 11.970, ["halle"]),
        "Hamburg": (53.551, 9.994, []),
        "Hamm": (51.681, 7.815, []),
        "Hannover": (52.376, 9.732, ["hanover"]),
        "Heidelberg": (49.399, 8.672, []),
        "Heilbronn": (49.142, 9.219, []),
        "Herzogenaurach": (49.567, 10.885, []),
        "Hildesheim": (52.154, 9.958, []),
        "Hürth": (50.877, 6.876, ["huerth"]),
        "Ingolstadt": (48.766, 11.426, []),
        "Jena": (50.927, 11.589, []),
        "Jülich": (50.922, 6.361, ["juelich"]),
        "Kaiserslautern": (49.444, 7.769, []),
        "Karlsruhe": (49.007, 8.404, []),
        "Kassel": (51.312, 9.479, []),
        "Kiel": (54.323, 10.123, []),
        "Koblenz": (50.356, 7.594, []),
        "Köln": (50.938, 6.960, ["cologne", "koeln"]),
        "Konstanz": (47.660, 9.175, ["constance"]),
        "Krefeld": (51.339, 6.586, []),
        "Leipzig": (51.340, 12.375, []),
        "Leverkusen": (51.046, 7.019, []),
        "Lübeck": (53.866, 10.687, ["luebeck"]),
        "Ludwigshafen": (49.477, 8.445, []),
        "Lüneburg": (53.250, 10.414, ["lueneburg"]),
        "Magdeburg": (52.121, 11.628, []),
        "Mainz": (49.993, 8.247, []),
        "Mannheim": (49.487, 8.466, []),
        "Mönchengladbach": (51.180, 6.443, ["moenchengladbach"]),
        "München": (48.137, 11.575, ["munich", "muenchen"]),
        "Münster": (51.960, 7.626, ["muenster"]),
        "Neuss": (51.198, 6.685, []),
        "Nürnberg": (49.452, 11.077, ["nuremberg", "nuernberg"]),
        "Oberhausen": (51.470, 6.852, []),
        "Oldenburg": (53.144, 8.214, []),
        "Osnabrück": (52.280, 8.047, ["osnabrueck"]),
        "Paderborn": (51.718, 8.757, []),
        "Potsdam": (52.391, 13.064, []),
        "Ratingen": (51.297, 6.849, []),
        "Regensburg": (49.013, 12.102, []),
        "Remscheid": (51.179, 7.189, []),
        "Rostock": (54.092, 12.099, []),
        "Saarbrücken": (49.240, 6.997, ["saarbruecken"]),
        "Sankt Augustin": (50.775, 7.197, ["st. augustin"]),
        "Schwerin": (53.629, 11.414, []),
        "Siegburg": (50.800, 7.207, []),
        "Siegen": (50.874, 8.024, []),
        "Solingen": (51.171, 7.083, []),
        "Stuttgart": (48.776, 9.183, []),
        "Trier": (49.750, 6.637, []),
        "Troisdorf": (50.816, 7.156, []),
        "Tübingen": (48.521, 9.057, ["tuebingen"]),
        "Ulm": (48.401, 9.988, []),
        "Walldorf": (49.306, 8.642, []),
        "Wiesbaden": (50.078, 8.240, []),
        "Wolfsburg": (52.423, 10.787, []),
        "Wuppertal": (51.256, 7.150, []),
        "Würselen": (50.819, 6.130, ["wuerselen"]),
        "Würzburg": (49.792, 9.953, ["wuerzburg"]),
    }),
    "Netherlands": (["netherlands", "the netherlands", "nederland", "niederlande", "holland"], {
        "Almere": (52.371, 5.222, []),
        "Amersfoort": (52.156, 5.387, []),
        "Amsterdam": (52.370, 4.895, []),
        "Arnhem": (51.985, 5.899, []),
        "Breda": (51.589, 4.776, []),
        "Delft": (52.012, 4.357, []),
        "Den Haag": (52.070, 4.300, ["the hague", "'s-gravenhage", "s-gravenhage"]),
        "Eindhoven": (51.441, 5.470, []),
        "Enschede": (52.221, 6.894, []),
        "Groningen": (53.219, 6.567, []),
        "Haarlem": (52.387, 4.646, []),
        "Heerlen": (50.888, 5.979, []),
        "Leiden": (52.160, 4.497, []),
        "Maastricht": (50.851, 5.691, []),
        "Nijmegen": (51.842, 5.853, []),
        "Rotterdam": (51.924, 4.478, []),
        "Schiphol": (52.310, 4.768, []),
        "Tilburg": (51.556, 5.091, []),
        "Utrecht": (52.091, 5.122, []),
        "Venlo": (51.370, 6.172, []),
        "Wageningen": (51.970, 5.665, []),
        "Zwolle": (52.517, 6.083, []),
    }),
    "Belgium": (["belgium", "belgique", "belgie", "belgien"], {
        "Antwerpen": (51.219, 4.402, ["antwerp", "anvers"]),
        "Brugge": (51.209, 3.225, ["bruges", "brügge"]),
        "Brussels": (50.850, 4.352, ["bruxelles", "brussel", "brüssel"]),
        "Charleroi": (50.411, 4.444, []),
        "Eupen": (50.629, 6.036, []),
        "Gent": (51.054, 3.717, ["ghent", "gand"]),
        "Hasselt": (50.930, 5.338, []),
        "Kortrijk": (50.828, 3.265, ["courtrai"]),
        "Leuven": (50.880, 4.700, ["louvain"]),
        "Liège": (50.633, 5.567, ["luik", "lüttich"]),
        "Louvain-la-Neuve": (50.668, 4.612, []),
        "Mechelen": (51.026, 4.478, ["malines"]),
        "Mons": (50.454, 3.952, ["bergen"]),
        "Namur": (50.467, 4.867, []),
    }),
    "Luxembourg": (["luxembourg", "luxemburg"], {
        "Luxembourg City": (49.611, 6.130, ["luxembourg", "luxemburg"]),
        "Esch-sur-Alzette": (49.496, 5.981, []),
        "Differdange": (49.524, 5.891, []),
    }),
    "Austria": (["austria", "österreich"], {
        "Bregenz": (47.503, 9.747, []),
        "Dornbirn": (47.414, 9.744, []),
        "Graz": (47.070, 15.439, []),
        "Innsbruck": (47.269, 11.404, []),
        "Klagenfurt": (46.624, 14.308, []),
        "Linz": (48.306, 14.286, []),
        "Salzburg": (47.809, 13.055, []),
        "St. Pölten": (48.204, 15.626, ["sankt pölten", "st. poelten"]),
        "Villach": (46.610, 13.855, []),
        "Wels": (48.157, 14.025, []),
        "Wien": (48.208, 16.373, ["vienna"]),
    }),
    "Switzerland": (["switzerland", "schweiz", "suisse", "svizzera"], {
        "Basel": (47.560, 7.589, ["bâle"]),
        "Bern": (46.948, 7.447, ["berne"]),
        "Genève": (46.204, 6.143, ["geneva", "genf"]),
        "Lausanne": (46.520, 6.634, []),
        "Lugano": (46.004, 8.951, []),
        "Luzern": (47.050, 8.309, ["lucerne"]),
        "St. Gallen": (47.424, 9.377, ["sankt gallen"]),
        "Winterthur": (47.500, 8.724, []),
        "Zug": (47.166, 8.516, []),
        "Zürich": (47.377, 8.541, ["zurich", "zuerich"]),
    }),
    "France": (["france", "frankreich"], {
        "Bordeaux": (44.838, -0.579, []),
        "Grenoble": (45.188, 5.724, []),
        "La Défense": (48.892, 2.236, []),
        "Lille": (50.629, 3.057, []),
        "Lyon": (45.764, 4.836, []),
        "Marseille": (43.296, 5.370, []),
        "Metz": (49.120, 6.176, []),
        "Montpellier": (43.611, 3.877, []),
        "Mulhouse": (47.750, 7.336, []),
        "Nancy": (48.692, 6.184, []),
        "Nantes": (47.218, -1.554, []),
        "Nice": (43.710, 7.262, ["nizza"]),
        "Paris": (48.857, 2.352, []),
        "Rennes": (48.117, -1.678, []),
        "Strasbourg": (48.573, 7.752, ["straßburg", "strassburg"]),
        "Toulouse": (43.605, 1.444, []),
    }),
    "Italy": (["italy", "italia", "italien"], {
        "Bari": (41.117, 16.872, []),
        "Bologna": (44.494, 11.343, []),
        "Bolzano": (46.498, 11.355, ["bozen"]),
        "Firenze": (43.770, 11.256, ["florence", "florenz"]),
        "Genova": (44.405, 8.946, ["genoa", "genua"]),
        "Milano": (45.464, 9.190, ["milan", "mailand"]),
        "Napoli": (40.852, 14.268, ["naples", "neapel"]),
        "Padova": (45.406, 11.877, ["padua"]),
        "Roma": (41.903, 12.496, ["rome", "rom"]),
        "Torino": (45.070, 7.687, ["turin"]),
        "Trento": (46.067, 11.121, []),
        "Venezia": (45.441, 12.316, ["venice", "venedig"]),
        "Verona": (45.438, 10.992, []),
    }),
    "Spain": (["spain", "españa", "spanien"], {
        "Alicante": (38.345, -0.481, []),
        "Barcelona": (41.385, 2.173, []),
        "Bilbao": (43.263, -2.935, []),
        "Madrid": (40.417, -3.704, []),
        "Málaga": (36.721, -4.421, []),
        "Palma": (39.570, 2.650, ["palma de mallorca"]),
        "San Sebastián": (43.318, -1.981, ["donostia"]),
        "Sevilla": (37.389, -5.984, ["seville"]),
        "Valencia": (39.470, -0.376, []),
        "Valladolid": (41.652, -4.725, []),
        "Zaragoza": (41.649, -0.889, []),
    }),
    "Portugal": (["portugal"], {
        "Lisboa": (38.722, -9.139, ["lisbon", "lissabon"]),
        "Porto": (41.158, -8.629, ["oporto"]),
    }),
    "Poland": (["poland", "polska", "polen"], {
        "Gdańsk": (54.352, 18.646, ["danzig"]),
        "Gdynia": (54.519, 18.531, []),
        "Katowice": (50.264, 19.023, []),
        "Kraków": (50.065, 19.945, ["cracow", "krakau"]),
        "Łódź": (51.759, 19.456, []),
        "Lublin": (51.246, 22.568, []),
        "Poznań": (52.406, 16.925, ["posen"]),
        "Szczecin": (53.429, 14.553, ["stettin"]),
        "Warszawa": (52.230, 21.011, ["warsaw", "warschau"]),
        "Wrocław": (51.108, 17.039, ["breslau"]),
    }),
    "Czechia": (["czechia", "czech republic", "tschechien", "česko"], {
        "Brno": (49.195, 16.608, ["brünn"]),
        "Praha": (50.075, 14.438, ["prague", "prag"]),
    }),
    "Denmark": (["denmark", "danmark", "dänemark"], {
        "Aarhus": (56.163, 10.204, ["århus"]),
        "København": (55.676, 12.568, ["copenhagen", "kopenhagen"]),
        "Odense": (55.404, 10.402, []),
    }),
    "Sweden": (["sweden", "sverige", "schweden"], {
        "Göteborg": (57.709, 11.975, ["gothenburg"]),
        "Malmö": (55.605, 13.004, []),
        "Stockholm": (59.329, 18.069, []),
    }),
    "Ireland": (["ireland", "irland", "éire"], {
        "Cork": (51.899, -8.476, []),
        "Dublin": (53.350, -6.260, []),
        "Galway": (53.271, -9.057, []),
        "Limerick": (52.668, -8.630, []),
    }),
    "United Kingdom": (["united kingdom", "uk", "england", "scotland", "wales",
                        "great britain", "großbritannien"], {
        "Belfast": (54.597, -5.930, []),
        "Birmingham": (52.486, -1.890, []),
        "Bristol": (51.455, -2.588, []),
        "Cambridge": (52.205, 0.122, []),
        "Cardiff": (51.481, -3.179, []),
        "Edinburgh": (55.953, -3.188, []),
        "Glasgow": (55.864, -4.252, []),
        "Leeds": (53.801, -1.549, []),
        "Liverpool": (53.408, -2.991, []),
        "London": (51.507, -0.128, []),
        "Manchester": (53.481, -2.243, []),
        "Newcastle upon Tyne": (54.978, -1.618, ["newcastle"]),
        "Nottingham": (52.954, -1.150, []),
        "Oxford": (51.752, -1.258, []),
        "Sheffield": (53.383, -1.465, []),
    }),
}

REMOTE_WORDS = ["remote", "home office", "homeoffice", "home-office", "work from home",
                "anywhere", "fully remote"]


def fold(text: str) -> str:
    """Lowercase and drop accents, so 'Düsseldorf' and 'Dusseldorf' compare equal."""
    text = (text or "").lower().replace("ß", "ss").replace("ł", "l")
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c))


def _pattern(names) -> re.Pattern:
    alts = sorted({fold(n) for n in names}, key=len, reverse=True)
    return re.compile(r"(?<![a-z])(?:" + "|".join(re.escape(a) for a in alts) + r")(?![a-z])")


# (country, city) -> compiled pattern of all its spellings
_CITY_PATTERNS = {
    (country, city): _pattern([city, *aliases])
    for country, (_, cities) in COUNTRIES.items()
    for city, (_, _, aliases) in cities.items()
}
_COUNTRY_PATTERNS = {country: _pattern([country, *names])
                     for country, (names, _) in COUNTRIES.items()}


def coords(country: str, city: str) -> tuple[float, float]:
    lat, lon, _ = COUNTRIES[country][1][city]
    return lat, lon


def km_between(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 6371 * 2 * math.asin(math.sqrt(h))


def find_city(location: str):
    """The known city named earliest in a job's location text, as (country, city), or None."""
    text = fold(location)
    best, best_pos = None, None
    for key, pat in _CITY_PATTERNS.items():
        m = pat.search(text)
        if m and (best_pos is None or m.start() < best_pos):
            best, best_pos = key, m.start()
    return best


def find_country(location: str):
    text = fold(location)
    for country, pat in _COUNTRY_PATTERNS.items():
        if pat.search(text):
            return country
    return None


def is_remote(location: str) -> bool:
    text = fold(location)
    return any(w in text for w in REMOTE_WORDS)


def match(location: str, cities, whole_countries, radius_km):
    """Check a job location against the selection.

    cities: list of (country, city) picked in the drop-down.
    whole_countries: countries picked with no city (search the whole country).
    Returns (ok, distance_km): distance to the nearest picked city when known.
    """
    found = find_city(location)
    if found:
        here = coords(*found)
        dist = min((km_between(here, coords(*c)) for c in cities), default=None)
        if dist is not None and dist <= radius_km:
            return True, round(dist)
        if found[0] in whole_countries:
            return True, None if dist is None else round(dist)
        return False, None
    country = find_country(location)
    return (country in whole_countries), None


# Two-letter country codes, used by JSearch and Jooble
ISO_CODES = {
    "Germany": "de", "Netherlands": "nl", "Belgium": "be", "Luxembourg": "lu", "Austria": "at",
    "Switzerland": "ch", "France": "fr", "Italy": "it", "Spain": "es", "Portugal": "pt",
    "Poland": "pl", "Czechia": "cz", "Denmark": "dk", "Sweden": "se", "Ireland": "ie",
    "United Kingdom": "gb",
}
