"""People's names as the papers write them, and which written names are ONE person (5 December 2026, D-35).

The papers of one case write the same person in many ways:
    "Sunil Chhatrapal Kedar"  "Shri Sunil Kedar"  "Sunil [Kedar]"
    "Ashok Namdevrao Chaudhari"  "A. N. Chaudhari"  "Ashok Na. Chaudhari"  "Shri Chaudhari"
    "Ketan Seth"  "Ketan Sheth"  "Ketan Kantilal Seth"         "Ku. Kanan Mevawala"  "Kanan Mewawala"
The user's instruction: a name written short or spelt differently, when it is the same person, is treated as the same
person. These rules say when two written names ARE one person, when they MAY be (a person decides), and when not.

  same      the surnames agree (spelling variants allowed), the first given names agree (a full name, or its initial),
            and where both write a middle name, those agree too;
  may be    a short name ("S. Agarwal", "Chaudhari", "Kanan") that fits more than one person, or two names whose
            middle names differ;
  different everything else.

Pure functions, no database. Never decides on its own between two people: an initial or a bare surname is joined to a
person only when exactly one person of the case fits it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

_HONORIFIC = re.compile(r"^(?:shri|shree|sri|sh|smt|shrimati|sau|sou|ku|kum|kumari|mr|mrs|ms|miss|dr|prof|late|adv|advocate|capt|col|"
                        r"major|mohd|md)\.?$", re.IGNORECASE)
# words that show a written "name" is not a person's name (a paper, a company, an office, a post)
_NOT_A_NAME = re.compile(
    r"\b(?:letter|letters|bill|cheque|cheques|document|documents|copy|copies|xerox|company|co\.?|ltd|limited|pvt|private|bank|branch|manager|"
    r"office|officer|president|director|directors|secretary|chairman|department|police|station|court|government|govt|state|district|"
    r"page|pages|sr|no|nos|item|items|articles?|seized|panchnama|memo|statement|transaction|transactions|services?|management|trust|"
    r"society|association|india|nagpur|mumbai|bombay|pune|delhi|r/o|resident|aged?|years?|occupation|sd|signature|unknown|not|read|"
    r"the|and|of|for|with|from|to|in|on|at|by|regarding|about|accused|witness|complainant|investigating|inspector|constable|head)\b",
    re.IGNORECASE)
_RELATION = re.compile(r"\b(?:s/o|d/o|w/o|son\s+of|daughter\s+of|wife\s+of)\b", re.IGNORECASE)
_ALIAS = re.compile(r"\s+(?:alias|@|urf|a/k/a)\s+", re.IGNORECASE)
_CUT = re.compile(r",|;|\(|\s[-–—]\s|\s+(?:aged?|r/o|resident|residing|occupation|age)\b", re.IGNORECASE)
# Marathi and Gujarati words of respect written onto a given name: "Ashatai" = "Asha", "Natthuji" = "Natthu", "Ketan bhai"
_RESPECT_SUFFIX = re.compile(r"(?:tai|bai|ji|bhai|ben|bhau|rao)$")


def clean(written: str) -> list[str]:
    """The written name without honorifics, brackets, the relation word and what follows a comma, as one or more names
    (an alias gives two: "Manoj alias Mike Shah" -> ["Manoj Shah", "Mike Shah"]). Empty when it is not a name. Pure."""
    s = re.sub(r"[\[\]{}*\"“”]", " ", written or "")
    s = re.sub(r"^\W*(?:\(?[0-9]{1,2}[).]\s*)", "", s)                          # "1) Shri ...", "(2) ..."
    s = _CUT.split(s, maxsplit=1)[0]
    s = _RELATION.sub(" ", s)
    parts = [p for p in _ALIAS.split(s) if p.strip()]
    out: list[str] = []
    surname = _tokens(parts[-1])[-1:] if parts and len(_tokens(parts[-1])) >= 2 else []
    for i, part in enumerate(parts):
        toks = _tokens(part)
        if i < len(parts) - 1 and len(toks) == 1 and surname:
            toks = toks + surname                                               # "Manoj alias Mike Shah": Manoj takes the surname
        name = " ".join(toks)
        if name and looks_like_name(name):
            out.append(name)
    return out


def _tokens(part: str) -> list[str]:
    toks = [t for t in re.split(r"\s+", part.strip()) if t]
    toks = [t for t in toks if not _HONORIFIC.match(t)]
    toks = [t for t in toks if t not in ("bhai", "ji", "tai", "bai", "saheb", "sahab", "ben")]   # "Ketan bhai": a word of respect, not a surname
    all_capitals = not re.search(r"[a-z]", part)
    out = []
    for i, t in enumerate(toks):                                                # "A.N." -> "A." "N."
        glued = re.fullmatch(r"((?:[A-Za-z]\.){1,3})([A-Za-z][A-Za-z'’-]+)", t)  # "V.B.Singh" -> "V." "B." "Singh" (D-37)
        if re.fullmatch(r"(?:[A-Za-z]\.){2,}", t):
            out += [c + "." for c in t.replace(".", "")]
        elif glued:
            out += [c + "." for c in glued.group(1).replace(".", "")] + [glued.group(2)]
        elif not all_capitals and re.fullmatch(r"[A-Z]{2,3}", t) and i < len(toks) - 1:
            out += [c + "." for c in t]                                         # "VB Singh": capitals before a written-out name are initials
        else:
            out.append(t.strip(".,:;-") + ("." if t.endswith(".") and len(t.strip(".")) <= 3 else ""))
    return [t for t in out if t.strip(".")]


def looks_like_name(name: str) -> bool:
    """A person's name: one to five words of letters, no digits, none of the words of a paper, company or post. Pure."""
    toks = name.split()
    if not 1 <= len(toks) <= 5 or re.search(r"[0-9/]", name) or len(name) > 60:
        return False
    if _NOT_A_NAME.search(name):
        return False
    return all(re.fullmatch(r"[A-Za-z][A-Za-z.'’-]*", t) for t in toks) and any(len(t.strip(".")) >= 3 for t in toks)


def key(token: str) -> str:
    """The sound of one word, for comparing spellings: Sheth/Seth, Mevawala/Mewawala, Chaudhari/Choudhari,
    Adharkar/Adarkar, Vanjara/Vanzara, Natthu/Nathu. Pure."""
    t = re.sub(r"[^a-z]", "", token.lower())
    t = t.replace("ph", "f").replace("z", "j").replace("w", "v").replace("q", "k").replace("ck", "k")
    t = re.sub(r"([bcdgjkpst])h", r"\1", t)                                    # sh, th, dh, bh, ch, kh, gh, jh
    t = t.replace("ee", "i").replace("oo", "u").replace("ou", "o").replace("au", "o").replace("aa", "a")
    t = re.sub(r"y$", "i", t)
    t = re.sub(r"eo(?=rao$|$)", "ev", t)                                         # Namdeo / Namdev, Namdeorao / Namdevrao
    t = re.sub(r"(.)\1+", r"\1", t)                                              # doubled letters
    return t


def given_key(token: str) -> str:
    """A given name's sound without a word of respect written onto it ("Ashatai", "Natthuji" -> "asa", "natu")."""
    k = key(token)
    bare = _RESPECT_SUFFIX.sub("", k)
    return bare if len(bare) >= 3 else k


def is_initial(token: str) -> bool:
    """"A.", "N", "Na." (a short form written with a dot) are initials."""
    bare = token.strip(".")
    return len(bare) == 1 or (token.endswith(".") and len(bare) <= 3)


def _close(a: str, b: str) -> bool:
    return a == b or (len(a) >= 5 and len(b) >= 5 and a[0] == b[0] and SequenceMatcher(None, a, b).ratio() >= 0.85)


def _given_match(a: str, b: str) -> bool:
    """Two given names (or an initial and a name) that can be the same."""
    if is_initial(a) or is_initial(b):
        ia, ib = key(a.strip(".")), key(b.strip("."))
        short, long_ = (ia, ib) if len(ia) <= len(ib) else (ib, ia)
        return bool(short) and long_.startswith(short)
    ga, gb = given_key(a), given_key(b)
    if _close(ga, gb):
        return True
    short, long_ = (ga, gb) if len(ga) <= len(gb) else (gb, ga)
    # "Pradip" / "Pradipkumar", "Mukesh" / "Mukeshchandra", "Raj" / "Rajkumar": the longer adds a known name ending only
    # (not "Subba" / "Subhash")
    return len(short) >= 3 and long_.startswith(short) and long_[len(short):] in _NAME_ENDINGS


_NAME_ENDINGS = {key(w) for w in ("kumar", "chandra", "chand", "lal", "prasad", "rao", "nath", "singh", "das", "bhai", "ji", "bhau", "kant")}


@dataclass
class Name:
    written: str
    tokens: list[str] = field(default_factory=list)

    @property
    def surname(self) -> str | None:
        return self.tokens[-1] if len(self.tokens) >= 2 else None

    @property
    def given(self) -> list[str]:
        return self.tokens[:-1] if len(self.tokens) >= 2 else []

    @property
    def single(self) -> str | None:
        return self.tokens[0] if len(self.tokens) == 1 else None

    @property
    def full(self) -> bool:
        """A first given name written in full (not an initial)."""
        return bool(self.given) and not is_initial(self.given[0])


def parse(name: str) -> Name:
    return Name(name, name.split())


def compare(a: Name, b: Name) -> tuple[str, str]:
    """('same' | 'maybe' | 'different', why) for two names of two or more words. Pure."""
    if not (a.surname and b.surname):
        return "different", "a single word"
    sa, sb = key(a.surname), key(b.surname)
    if not _close(sa, sb):
        return "different", "other surname"
    if not _given_match(a.given[0], b.given[0]):
        return "different", "other first name"
    exact_surname = sa == sb
    if len(a.given) >= 2 and len(b.given) >= 2 and not _given_match(a.given[1], b.given[1]):
        return "maybe", f"the middle names differ ({a.given[1]} / {b.given[1]})"
    if not exact_surname and not (a.full and b.full):
        return "maybe", f"the surname is spelt differently ({a.surname} / {b.surname}) and one name has only an initial"
    how = "same surname" if exact_surname else f"surname spelt {a.surname} / {b.surname}"
    if a.full and b.full:
        return "same", f"{how}, same first name"
    return "same", f"{how}, the initial stands for the first name"


@dataclass
class Group:
    names: list[Name]
    joined_why: list[str] = field(default_factory=list)

    def canonical(self, preferred: set[str] | None = None, counts: dict[str, int] | None = None) -> str:
        """The FULLEST written form of the person (user, 6 Dec 2026: "use the full name"): the one with the most written-out
        words ("Bhaurao Vishwanath Aswar" before "Bhaurao Aswar" and "B. V. Aswar"); between two equally full forms, the
        one in the lists of accused and witnesses, then the one the papers write most often (counts), then the longer."""
        chosen = preferred or set()
        seen = counts or {}
        return max(self.names, key=lambda n: (sum(1 for t in n.tokens if not is_initial(t)), len(n.tokens), n.written in chosen,
                                              seen.get(n.written, 0), len(n.written), n.written)).written


def _alike(m: Name, n: Name, has_fits: bool) -> bool:
    """May a short name n stand with the short name m (both fitting no full name, or the same several)?"""
    if m.written == n.written:
        return True
    if m.single and n.single:
        return key(m.single) == key(n.single)
    if n.single:                                                                # "Bele" with "K. B. Bele" when no full name fits
        return bool(m.surname) and key(m.surname or "") == key(n.single) and not has_fits
    return not m.single and compare(m, n)[0] == "same"


@dataclass
class Grouping:
    groups: list[Group]
    maybe: list[tuple[int, int, str]]                                         # (group, group, why): a person decides


def group(names: list[str], same: set[frozenset[str]] | None = None, different: set[frozenset[str]] | None = None) -> Grouping:
    """Put the distinct cleaned names of one case into people. Pure.

    same / different: a person's decisions, each a pair of cleaned names; they override the rules.
    1. Names with a first given name written in full are joined when 'same' to EVERY name of the other group (no chaining:
       "Jay Mehta" does not join "Jaykumar Mehta" and "Jayesh Mehta" into one).
    2. A name with only an initial, or a single word, joins a group only when exactly one group fits it; when several fit,
       it stands alone and each fit is put to a person.
    """
    same, different = same or set(), different or set()
    distinct = list(dict.fromkeys(n for n in names if n))
    parsed = [parse(n) for n in distinct]
    groups: list[Group] = []

    def blocked(g: Group, n: Name) -> bool:
        return any(frozenset((m.written, n.written)) in different for m in g.names)

    def forced(g: Group, n: Name) -> bool:
        return any(frozenset((m.written, n.written)) in same for m in g.names)

    full = [n for n in parsed if n.full]
    short = [n for n in parsed if not n.full]
    maybe: list[tuple[int, int, str]] = []
    for n in sorted(full, key=lambda x: (-len(x.tokens), x.written)):           # the fullest forms first
        home = None
        for g in groups:
            if blocked(g, n):
                continue
            verdicts = [compare(m, n) for m in g.names if m.full]
            if forced(g, n) or (verdicts and all(v == "same" for v, _ in verdicts)):
                home, why = g, (verdicts[0][1] if verdicts else "decided by a person")
                break
        if home is None:
            groups.append(Group([n]))
        else:
            home.names.append(n)
            home.joined_why.append(f"{n.written}: {why}")
    # pairs of full-name groups that MAY be one person (a middle name differs, a spelling with an initial)
    for i, g in enumerate(groups):
        for j in range(i + 1, len(groups)):
            h = groups[j]
            verdicts = [compare(m, n) for m in g.names for n in h.names if m.full and n.full]
            if (verdicts and any(v == "maybe" for v, _ in verdicts) and not any(v == "different" for v, _ in verdicts)
                    and not any(frozenset((m.written, n.written)) in different for m in g.names for n in h.names)):
                maybe.append((i, j, next(w for v, w in verdicts if v == "maybe")))
    first_groups = len(groups)
    for n in sorted(short, key=lambda x: (-len(x.tokens), x.written)):
        fits: list[tuple[int, str]] = []
        for gi, g in enumerate(groups[:first_groups]):
            if blocked(g, n):
                continue
            if forced(g, n):
                fits = [(gi, "decided by a person")]
                break
            if n.single:
                k = key(n.single)
                surname_fit = any(m.surname and _close(key(m.surname), k) for m in g.names)
                given_fit = any(m.given and _given_match(m.given[0], n.single) and not is_initial(m.given[0]) for m in g.names)
                if surname_fit or given_fit:
                    fits.append((gi, "the only person of that surname in the case" if surname_fit else "the only person of that first name in the case"))
            else:
                answers = [compare(m, n)[0] for m in g.names if m.full]
                if answers and all(v == "same" for v in answers):
                    fits.append((gi, compare(g.names[0], n)[1]))
        if len(fits) == 1:
            gi, why = fits[0]
            groups[gi].names.append(n)
            groups[gi].joined_why.append(f"{n.written}: {why}")
            continue
        # a person said that two short forms ("S. D. Nivasan", "S. D. Srinivasan") are one: they stand together
        told = next((g for g in groups[first_groups:] if forced(g, n) and not blocked(g, n)), None)
        if told is not None:
            told.names.append(n)
            told.joined_why.append(f"{n.written}: decided by a person")
            continue
        # no fit, or more than one: the name stands alone (joined to an equal short form already standing alone)
        own = next((g for g in groups[first_groups:] if any(_alike(m, n, bool(fits)) for m in g.names)), None)
        if own is None:
            groups.append(Group([n]))
            own = groups[-1]
        else:
            own.names.append(n)
        oi = groups.index(own)
        if 2 <= len(fits) <= 3:
            for gi, _why in fits:
                pair = (min(gi, oi), max(gi, oi), f"{n.written} may be {groups[gi].canonical()}: it fits {len(fits)} people of the case")
                if pair[:2] not in {(a, b) for a, b, _ in maybe}:
                    maybe.append(pair)
    return Grouping(groups, maybe)
