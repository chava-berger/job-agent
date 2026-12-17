"""Built-in list of tech companies hiring in Israel, used by automatic discovery.

Only company names are listed here: which careers platform each one uses (and its board id) is detected at
runtime by probing the public Greenhouse/Lever APIs, and the result is cached. Extra slug guesses can be given
where the board id is unlikely to match the plain name. Add companies freely; unknown ones are just skipped.
"""

CATALOG: list[dict] = [
    {"name": n} if isinstance(n, str) else {"name": n[0], "slugs": n[1]}
    for n in [
        "Wix", ("monday.com", ["mondaycom", "monday"]), "Fiverr", ("Check Point", ["checkpoint"]), "CyberArk",
        "SentinelOne", "Snyk", "Lightricks", "Riskified", "Payoneer", "Taboola", "Outbrain", "JFrog", "Gong",
        "Rapyd", "Lemonade", ("HiBob", ["hibob", "bob"]), "Similarweb", "AppsFlyer", "Melio", ("Papaya Global", ["papayaglobal"]),
        "Tipalti", "Yotpo", "Armis", "Wiz", ("Cato Networks", ["catonetworks", "cato"]), "Island", "Axonius",
        ("Transmit Security", ["transmitsecurity"]), "Pagaya", "Forter", "Via", "Moovit", "Nayax", "Glassbox",
        "Playtika", "Plarium", ("Moon Active", ["moonactive"]), "Kaltura", "WalkMe", "Cellebrite", "Coralogix",
        "Firebolt", "Redis", ("Aqua Security", ["aquasec", "aquasecurity"]), ("Orca Security", ["orcasecurity", "orca"]),
        "Pentera", "Claroty", "Cybereason", "Imperva", "Verbit", "Bringg", "Optimove", "Guesty", "Lusha",
        "HoneyBook", "Tufin", "Zesty", "Cloudinary", "Lightrun", "Komodor", ("Port", ["getport", "port"]),
        "Hunters", ("Cyera", ["cyera"]), "Aidoc", "Nexxen", ("Next Insurance", ["nextinsurance"]), "Hippo",
        "eToro", "Plus500", ("Sapiens", ["sapiens"]), ("Mobileye", ["mobileye"]), "Innovid", "Fireblocks",
        "Varonis", "Cyolo", ("Upwind", ["upwind"]), "Vast Data", ("Run:ai", ["runai"]), "Deci", "AI21",
        ("Tabnine", ["tabnine"]), "Jit", "Spot", "Explorium", "Dream Security", "Sygnia", "OpenWeb", "Duda",
        ("Elementor", ["elementor"]), "Rapid7", "Unity", "Mend", ("Pecan AI", ["pecan", "pecanai"]), "Augury",
    ]
]
