"""Which written places, banks, police stations, courts, offices and companies are one (D-37, 6 December 2026).

Every name here is SYNTHETIC or a public place name used only as a spelling sample; no value is taken from a case paper.
The shapes are those the user named: case and punctuation, "M/s", "Bk" / "Bank", "P.S." / "Police Station",
"Pvt. Ltd." / "Private Limited", "Co-op" / "Co-operative", Ganeshpeth / Ganesh Peth / Ganeshpet, Nagpur / Nagpure.
"""

from __future__ import annotations

from app.domain import entities as en


def groups_of(values: list[tuple[str, str]], **kw: object) -> list[list[str]]:
    g = en.group(values, **kw)  # type: ignore[arg-type]
    return sorted(sorted({v.written for v in grp.values}) for grp in g.groups)


def test_the_kind_of_a_value_is_read_from_its_words() -> None:
    assert en.classify("P.S. Sitabuldi", "office") == "police_station"
    assert en.classify("Sitabuldi Police Stn.", None) == "police_station"
    assert en.classify("J.M.F.C. Nagpur", None) == "court"
    assert en.classify("Court of the Chief Judicial Magistrate, Nagpur", "office") == "court"
    assert en.classify("Bank of India, Sitabuldi Branch", None) == "bank"
    assert en.classify("M/s Sample Traders Pvt. Ltd.", None) == "organisation"
    assert en.classify("Forensic Science Laboratory, Nagpur", None) == "office"
    assert en.classify("Shri Ravi Tolani", None) is None                      # a person's name is not an entity
    assert en.classify("Ganeshpeth, Nagpur", "place") == "place"
    assert en.classify("Bank premises at Dharampeth", "place") == "place"    # a place column stays a place


def test_a_written_value_is_cleaned_and_values_that_name_nothing_are_left_out() -> None:
    assert en.clean("  M/s. Sample Traders Pvt. Ltd.,  ") == "Sample Traders Pvt. Ltd."
    assert en.clean("At post Ganeshpeth, Nagpur.") == "Ganeshpeth, Nagpur"
    assert en.clean("Place: Sadar") == "Sadar"
    for nothing in ("", "  ", "-", "N.A.", "not stated", "[not legible]", "Police Station", "Bank", "Court"):
        assert en.key(en.clean(nothing) or "", en.classify(nothing, "office") or "office") is None, nothing


def test_spellings_abbreviations_and_word_order_of_one_entity_are_one() -> None:
    values = [
        ("police_station", "P.S. Sitabuldi"), ("police_station", "Sitabuldi Police Station"), ("police_station", "SITABULDI P. STN."),
        ("police_station", "Sitabuldi"), ("police_station", "Ps Sitabuldi"), ("police_station", "Thana Sitabuldi"),
        ("organisation", "M/s Sample Traders Pvt. Ltd."), ("organisation", "Sample Traders Private Limited"), ("organisation", "SAMPLE TRADERS"),
        ("bank", "Sample Co-op. Bank"), ("bank", "Sample Co-operative Bk."), ("bank", "Sample Sahakari Bank"),
        ("place", "Ganeshpeth"), ("place", "Ganesh Peth"), ("place", "Ganeshpet"),
        ("place", "Nagpur"), ("place", "Nagpure"), ("place", "NAGPUR"),
        ("court", "Court of Sessions, Nagpur"), ("court", "Sessions Court Nagpur"),
        ("court", "J.M.F.C. Nagpur"), ("court", "Judicial Magistrate First Class, Nagpur"),
    ]
    assert groups_of(values) == [
        ["Court of Sessions, Nagpur", "Sessions Court Nagpur"],
        ["Ganesh Peth", "Ganeshpet", "Ganeshpeth"],
        ["J.M.F.C. Nagpur", "Judicial Magistrate First Class, Nagpur"],
        ["M/s Sample Traders Pvt. Ltd.", "SAMPLE TRADERS", "Sample Traders Private Limited"],
        ["NAGPUR", "Nagpur", "Nagpure"],
        ["P.S. Sitabuldi", "Ps Sitabuldi", "SITABULDI P. STN.", "Sitabuldi", "Sitabuldi Police Station", "Thana Sitabuldi"],
        ["Sample Co-op. Bank", "Sample Co-operative Bk.", "Sample Sahakari Bank"],
    ]
    g = en.group(values)
    ps = next(grp for grp in g.groups if any(v.written == "P.S. Sitabuldi" for v in grp.values))
    assert ps.canonical() == "Sitabuldi Police Station"                       # the fullest form the papers write
    assert all(":" in why for why in ps.joined_why)                           # every joining keeps its reason


def test_banks_named_in_short_forms_share_the_bank_and_a_branch_is_its_own_entity() -> None:
    values = [("bank", "Maharashtra State Co-op. Bank"), ("bank", "MSC Bank"), ("bank", "Maha. State Co-op. Bank, Fort Branch"),
              ("bank", "Bank of India"), ("bank", "B.O.I."), ("bank", "Indian Bank")]
    found = [f for kind, w in values for f in en.facets(kind, w)]
    kinds = sorted({k for k, _ in found})
    assert kinds == ["bank", "bank_branch"]
    assert ("bank_branch", "Maha. State Co-op. Bank, Fort Branch") in found
    groups = groups_of(found)
    assert ["Bank of India", "B.O.I."] in [sorted(x, reverse=True) for x in groups] or ["B.O.I.", "Bank of India"] in groups
    assert ["Indian Bank"] in groups                                           # Indian Bank is not Bank of India
    msc = next(x for x in groups if "MSC Bank" in x)
    assert "Maharashtra State Co-op. Bank" in msc and "Maha. State Co-op. Bank" in msc


def test_different_entities_stay_apart_and_what_may_be_one_is_put_to_a_person() -> None:
    values = [("police_station", "Sitabuldi Police Station"), ("police_station", "Sadar Police Station"),
              ("organisation", "Sample Traders Ltd."), ("organisation", "Sample Finance Ltd."),
              ("bank", "Bank of India"), ("bank", "Indian Bank"),
              ("place", "Dharampeth"), ("place", "Dharampeth, Nagpur"), ("place", "Sadar"),
              ("court", "Sessions Court, Nagpur"), ("court", "Sessions Court, Mumbai"), ("court", "Sessions Court")]
    g = en.group(values)
    where = {v.written: i for i, grp in enumerate(g.groups) for v in grp.values}
    assert where["Sitabuldi Police Station"] != where["Sadar Police Station"]
    assert where["Sample Traders Ltd."] != where["Sample Finance Ltd."]
    assert where["Bank of India"] != where["Indian Bank"]
    # a place written with and without its city MAY be one: a person decides (a place is never joined on a part)
    assert where["Dharampeth"] != where["Dharampeth, Nagpur"]
    maybe = {(a, b) for a, b, _ in g.maybe}
    assert (min(where["Dharampeth"], where["Dharampeth, Nagpur"]), max(where["Dharampeth"], where["Dharampeth, Nagpur"])) in maybe
    # "Sessions Court" fits two courts of the case: not joined, put to a person
    sc = where["Sessions Court"]
    assert sc not in (where["Sessions Court, Nagpur"], where["Sessions Court, Mumbai"])
    assert (min(sc, where["Sessions Court, Nagpur"]), max(sc, where["Sessions Court, Nagpur"])) in maybe
    # when only one court fits, the short form is joined to it, with the reason
    one = en.group([("court", "Sessions Court, Nagpur"), ("court", "Sessions Court")])
    assert len(one.groups) == 1 and "only" in one.groups[0].joined_why[0]


def test_a_person_s_decision_is_obeyed() -> None:
    values = [("place", "Dharampeth"), ("place", "Dharampeth, Nagpur"), ("place", "Nagpur"), ("place", "Nagpure")]
    same = {("place", frozenset(("Dharampeth", "Dharampeth, Nagpur")))}
    different = {("place", frozenset(("Nagpur", "Nagpure")))}
    assert groups_of(values, same=same, different=different) == [["Dharampeth", "Dharampeth, Nagpur"], ["Nagpur"], ["Nagpure"]]
    apart = en.group(values, different=different)
    where = {v.written: i for i, grp in enumerate(apart.groups) for v in grp.values}
    assert (min(where["Nagpur"], where["Nagpure"]), max(where["Nagpur"], where["Nagpure"])) not in {(a, b) for a, b, _ in apart.maybe}


def test_a_company_or_bank_is_never_joined_on_a_part_of_its_name() -> None:
    g = en.group([("organisation", "Sample Trade Ltd."), ("organisation", "Sample Trade Finance Ltd."),
                  ("bank", "Sample Bank"), ("bank", "Sample Urban Co-op. Bank")])
    assert len(g.groups) == 4 and len(g.maybe) == 2                            # both pairs are put to a person
