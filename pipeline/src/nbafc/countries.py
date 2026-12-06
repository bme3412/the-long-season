"""Birth-country names as the feed writes them -> ISO 3166-1 alpha-2 codes (lowercase, as used by flag icons).
England, Scotland, Wales and Northern Ireland use the subdivision flags (gb-eng etc.), as the feed lists them that way."""
ISO2 = {
    "USA": "us", "United States": "us", "France": "fr", "Canada": "ca", "Spain": "es", "Australia": "au", "Germany": "de",
    "Nigeria": "ng", "Cameroon": "cm", "Switzerland": "ch", "England": "gb-eng", "Scotland": "gb-sct", "Wales": "gb-wls",
    "Northern Ireland": "gb-nir", "United Kingdom": "gb", "Great Britain": "gb", "Netherlands": "nl", "Bahamas": "bs",
    "Serbia": "rs", "Belgium": "be", "Senegal": "sn", "Georgia": "ge", "Dominican Republic": "do",
    "Bosnia & Herzegovina": "ba", "Bosnia and Herzegovina": "ba", "Lithuania": "lt", "Israel": "il", "Russia": "ru",
    "Austria": "at", "Portugal": "pt", "Nicaragua": "ni", "Mexico": "mx", "Japan": "jp", "Finland": "fi", "Greece": "gr",
    "Congo": "cg", "Republic of Congo": "cg", "Democratic Republic of Congo": "cd", "DR Congo": "cd", "Brazil": "br",
    "Czech Republic": "cz", "Czechia": "cz", "Guinea": "gn", "Slovenia": "si", "New Zealand": "nz", "Jamaica": "jm",
    "Ukraine": "ua", "Sweden": "se", "Italy": "it", "Croatia": "hr", "Türkiye": "tr", "Turkey": "tr", "South Sudan": "ss",
    "Sudan": "sd", "Latvia": "lv", "Montenegro": "me", "Argentina": "ar", "Puerto Rico": "pr", "China": "cn",
    "South Korea": "kr", "Philippines": "ph", "Poland": "pl", "Denmark": "dk", "Norway": "no", "Iceland": "is",
    "Ireland": "ie", "Estonia": "ee", "Hungary": "hu", "Romania": "ro", "Bulgaria": "bg", "North Macedonia": "mk",
    "Macedonia": "mk", "Albania": "al", "Egypt": "eg", "Mali": "ml", "Ghana": "gh", "Angola": "ao", "Tunisia": "tn",
    "Morocco": "ma", "Gabon": "ga", "Venezuela": "ve", "Colombia": "co", "Haiti": "ht", "Panama": "pa", "Uruguay": "uy",
    "Lebanon": "lb", "Iran": "ir", "Jordan": "jo", "India": "in", "Taiwan": "tw", "Belarus": "by", "Slovakia": "sk",
    "St. Lucia": "lc", "Saint Lucia": "lc", "US Virgin Islands": "vi", "U.S. Virgin Islands": "vi", "Trinidad and Tobago": "tt",
}


def code(country: str | None) -> str | None:
    return ISO2.get(country.strip()) if country else None
