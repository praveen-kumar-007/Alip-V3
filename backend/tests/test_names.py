"""Which written names are one person (D-35, 5 December 2026). Every name here is INVENTED; the shapes are those the
first real file writes: initials, honorifics, a middle name left out, a surname spelt two ways, an alias, a bare surname."""

from __future__ import annotations

from app.domain import names as nm
from app.pipeline.s9c_people import written_names


def groups_of(found: list[str], **kw: object) -> list[list[str]]:
    g = nm.group(found, **kw)  # type: ignore[arg-type]
    return sorted(sorted({n.written for n in grp.names}) for grp in g.groups)


def test_a_written_name_is_cleaned_to_the_person_s_name() -> None:
    assert nm.clean("Shri Ravindra Bhaskar Tolani, age 45 years, R/o Sample Lane") == ["Ravindra Bhaskar Tolani"]
    assert nm.clean("[R. B.] Shri Tolani") == ["R. B. Tolani"]
    assert nm.clean("Ajit s/o Mohan Kelkarwar") == ["Ajit Mohan Kelkarwar"]
    assert nm.clean("Rony alias Ronak Mehtani") == ["Rony Mehtani", "Ronak Mehtani"]
    assert nm.clean("Ku. Sarla Pendse") == ["Sarla Pendse"] and nm.clean("Prakash bhai") == ["Prakash"]
    for not_a_name in ("Shri Branch Manager, Sample Bank", "00.00 1) A letter of the Sample Merchants Pvt. Ltd.", "Sd/- [signature]", "151", ""):
        assert nm.clean(not_a_name) == [], not_a_name
    assert written_names("1) Shri Ravi Tolani, Vice President, Sample Ltd., and 2) Shri Om Pendse, Manager") == ["Ravi Tolani", "Om Pendse"]
    assert written_names("Shri Ravi Tolani, Shri Om Pendse, Sau. Sarla Pendse") == ["Ravi Tolani", "Om Pendse", "Sarla Pendse"]


def test_short_forms_and_spellings_of_one_person_are_one_person() -> None:
    found = ["Ravindra Bhaskar Tolani", "Ravindra Tolani", "R. B. Tolani", "Ravindra Bh. Tolani", "Tolani",
             "Ketaki Sheth", "Ketaki Seth", "Ketaki Mohanlal Seth", "Sarla Mevawala", "Sarla Mewawala", "Sarla",
             "Natthuji Gopalrao Awre", "Natthu Awre", "Ashatai Kolhe", "Ashabai Kolhe", "Pradip Junnare", "Pradipkumar Junnare"]
    assert groups_of(found) == [
        ["Ashabai Kolhe", "Ashatai Kolhe"], ["Ketaki Mohanlal Seth", "Ketaki Seth", "Ketaki Sheth"],
        ["Natthu Awre", "Natthuji Gopalrao Awre"], ["Pradip Junnare", "Pradipkumar Junnare"],
        ["R. B. Tolani", "Ravindra Bh. Tolani", "Ravindra Bhaskar Tolani", "Ravindra Tolani", "Tolani"],
        ["Sarla", "Sarla Mevawala", "Sarla Mewawala"]]


def test_different_people_stay_apart_and_what_fits_two_is_put_to_a_person() -> None:
    found = ["Om Pendse", "Omkar Pendse", "Sarla Pendse", "S. Pendse", "Pendse", "Subba Rane", "Subhash Rane",
             "Jay Vora", "Jaykumar Vora", "Jayesh Vora", "Vinay Bhimrao Dhole", "Vinay Natthuji Dhole"]
    g = nm.group(found)
    by_name = {n.written: i for i, grp in enumerate(g.groups) for n in grp.names}
    assert by_name["Om Pendse"] != by_name["Omkar Pendse"] != by_name["Sarla Pendse"]             # no ending of a name joins Om and Omkar
    assert by_name["Subba Rane"] != by_name["Subhash Rane"]
    assert by_name["Jaykumar Vora"] != by_name["Jayesh Vora"]                                     # "Jay Vora" does not chain them
    assert by_name["S. Pendse"] == by_name["Sarla Pendse"]                                        # an initial that fits one person only joins it
    assert by_name["Pendse"] not in (by_name["Om Pendse"], by_name["Sarla Pendse"], by_name["Omkar Pendse"])   # a surname that fits three: alone
    maybe = {(min(a, b), max(a, b)) for a, b, _ in g.maybe}
    assert (min(by_name["Pendse"], by_name["Om Pendse"]), max(by_name["Pendse"], by_name["Om Pendse"])) in maybe
    pair = (min(by_name["Vinay Bhimrao Dhole"], by_name["Vinay Natthuji Dhole"]), max(by_name["Vinay Bhimrao Dhole"], by_name["Vinay Natthuji Dhole"]))
    assert pair in maybe                                                                           # the middle names differ: a person decides


def test_a_person_s_decision_is_obeyed() -> None:
    found = ["Vinay Bhimrao Dhole", "Vinay Natthuji Dhole", "S. Pendse", "Om Pendse", "Sarla Pendse"]
    same = {frozenset(("Vinay Bhimrao Dhole", "Vinay Natthuji Dhole")), frozenset(("S. Pendse", "Sarla Pendse"))}
    assert groups_of(found, same=same) == [["Om Pendse"], ["S. Pendse", "Sarla Pendse"], ["Vinay Bhimrao Dhole", "Vinay Natthuji Dhole"]]
    apart = nm.group(["Ketaki Seth", "Ketaki Sheth"], different={frozenset(("Ketaki Seth", "Ketaki Sheth"))})
    assert len(apart.groups) == 2 and apart.maybe == []


def test_initials_stand_for_the_one_person_they_fit() -> None:
    """The user's example (6 December 2026, D-37): "V B Singh" and "Vikash Bharti Singh" are one person when he is the
    only Singh with those initials. The names are invented."""
    written = ["V B Singh", "V. B. Singh", "Vikash Bharti Singh", "Vikas Bharati Singh", "Shri V.B. Singh", "Shri V.B.Singh", "VB Singh"]
    cleaned = [n for w in written for n in written_names(w)]
    assert cleaned == ["V B Singh", "V. B. Singh", "Vikash Bharti Singh", "Vikas Bharati Singh", "V. B. Singh", "V. B. Singh", "V. B. Singh"]
    g = nm.group(cleaned)
    assert len(g.groups) == 1 and g.maybe == []
    assert g.groups[0].canonical() in ("Vikash Bharti Singh", "Vikas Bharati Singh")
    # the form written most often is the canonical one when two are equally full
    counts = {"Vikash Bharti Singh": 3, "Vikas Bharati Singh": 1}
    assert g.groups[0].canonical(counts=counts) == "Vikash Bharti Singh"
    # a name written all in capitals keeps its capitals: "VIKASH" is a name, not six initials
    assert written_names("VIKASH BHARTI SINGH") == ["VIKASH BHARTI SINGH"]
    assert len(nm.group(["VIKASH BHARTI SINGH", "Vikash Bharti Singh", "V. B. Singh"]).groups) == 1


def test_initials_that_fit_two_people_are_put_to_a_person() -> None:
    g = nm.group(["V B Singh", "V. B. Singh", "Vikash Bharti Singh", "Vinod Bihari Singh"])
    by_name = {n.written: i for i, grp in enumerate(g.groups) for n in grp.names}
    assert by_name["Vikash Bharti Singh"] != by_name["Vinod Bihari Singh"]
    assert by_name["V B Singh"] == by_name["V. B. Singh"]                                        # the two short forms stay together
    alone = by_name["V B Singh"]
    assert alone not in (by_name["Vikash Bharti Singh"], by_name["Vinod Bihari Singh"])
    maybe = {(a, b) for a, b, _ in g.maybe}
    for other in ("Vikash Bharti Singh", "Vinod Bihari Singh"):
        assert (min(alone, by_name[other]), max(alone, by_name[other])) in maybe
    # a middle initial that does not fit is not joined: "V. K. Singh" is not Vikash Bharti Singh
    apart = nm.group(["V. K. Singh", "Vikash Bharti Singh"])
    assert len(apart.groups) == 2
