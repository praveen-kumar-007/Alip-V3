"""Places, police stations, courts, banks, bank branches, offices and companies as the papers write them, and which
written values are ONE (6 December 2026, D-37).

The papers of one case write the same place or body in many ways:
    "P.S. Sitabuldi"  "Sitabuldi Police Station"  "SITABULDI P. STN."  "Thana Sitabuldi"
    "M/s Sample Traders Pvt. Ltd."  "Sample Traders Private Limited"      "Sample Co-op. Bank"  "Sample Sahakari Bank"
    "Ganeshpeth"  "Ganesh Peth"  "Ganeshpet"                               "J.M.F.C. Nagpur"  "Judicial Magistrate First Class, Nagpur"
The user's instruction: when they are the same, treat them as the same and show them correctly. These rules say when two
written values ARE one, when they MAY be (a person decides) and when not:

  same      once case, punctuation, honorifics ("M/s"), abbreviations ("P.S.", "Bk", "Pvt. Ltd.", "Co-op", "J.M.F.C.")
            and spelling by sound (the rule of names.key: Peth/Pet, Nagpur/Nagpure) are set aside, the words are the same,
            also run together ("Ganesh Peth" / "Ganeshpeth") or in another order ("Court of Sessions" / "Sessions Court");
            the words the kind itself implies are not needed ("Sitabuldi" in a police-station column is "Sitabuldi
            Police Station"; a company with or without "Ltd.");
  part      the words of one are a part of the other's ("Sessions Court" / "Sessions Court, Nagpur"): for a court, police
            station, office or bank branch it is joined when exactly ONE entity of the case fits it, and put to a
            person when two or three fit; for a PLACE, a COMPANY or a BANK it is always put to a person ("Dharampeth"
            is not "Dharampeth, Nagpur" by rule: the city may be another; "Sample Trade Ltd." may be another
            company than "Sample Trade Finance Ltd.");
  may be    the remaining words are spelt nearly alike (90 % alike, the same first letter): a person decides;
  different everything else.

Pure functions, no database. The canonical form is always one of the forms the papers write: nothing is made up.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from app.domain import details
from app.domain import names as nm

KINDS = ("place", "police_station", "court", "bank", "bank_branch", "organisation", "office")
KIND_WORD = {"place": "place", "police_station": "police station", "court": "court", "bank": "bank", "bank_branch": "bank branch",
             "organisation": "company or body", "office": "office"}

# Abbreviations and spellings written the same way, set aside before comparing (order matters: longer forms first).
_EXPAND: list[tuple[str, str]] = [
    (r"&", " and "),
    (r"\bm\s*/\s*s\b\.?|\bmessrs\b\.?", " "),
    (r"\bpolice\s+stn\b\.?|\bp\.?\s*stn\b\.?|\bp\.\s*s\.?(?![a-z])|\bps\b\.?|\bthana\b|\bpolice\s+thana\b", " police station "),
    (r"\bj\.?\s*m\.?\s*f\.?\s*c\b\.?", " judicial magistrate first class "),
    (r"\bc\.?\s*j\.?\s*m\b\.?", " chief judicial magistrate "),
    (r"\bco\s*-?\s*op(?:erative|\.)?(?![a-z])|\bcooperative\b|\bsahakari\b", " cooperative "),
    (r"\bpvt\b\.?", " private "), (r"\bltd\b\.?", " limited "), (r"\bcorpn?\b\.?", " corporation "),
    (r"\bdeptt?\b\.?", " department "), (r"\bgovt\b\.?", " government "), (r"\bbrn?\b\.?", " branch "), (r"\bbk\b\.?", " bank "),
    (r"\bdistt?\b\.?", " district "), (r"\brd\b\.?", " road "), (r"\bnr\b\.", " near "), (r"\bsoc\b\.?", " society "),
    (r"\bassn\b\.?|\bassoc\b\.?", " association "), (r"\bmfg\b\.?", " manufacturing "), (r"\bintl\b\.?", " international "),
    (r"\bnatl\b\.?", " national "), (r"\baddl\b\.?", " additional "), (r"\bspl\b\.?", " special "), (r"\bdy\b\.?", " deputy "),
    (r"\basstt?\b\.?", " assistant "), (r"\bcommr\b\.?", " commissioner "), (r"\bf\.?\s*s\.?\s*l\b\.?", " forensic science laboratory "),
    (r"\blab\b\.?", " laboratory "), (r"\bhosp\b\.?", " hospital "), (r"\bsession\b", " sessions "),
]
_STOP = {"the", "of", "at", "and", "in", "on", "post", "a"}
# words a kind itself implies: not needed to tell one entity of that kind from another
_IMPLIED = {"police_station": {"police", "station"}, "court": {"court"}, "bank": {"bank", "limited"},
            "bank_branch": {"bank", "branch", "limited"}, "organisation": {"limited", "private", "company"}, "office": {"office"},
            "place": set()}
# kinds where a value whose words are a part of exactly one other entity's is joined to it. Not a company or a bank:
# "Sample Trade Ltd." may be another company than "Sample Trade Finance Ltd.", so that is put to a person
_PART_JOINS = {"police_station", "court", "bank_branch", "office"}
_NOTHING = re.compile(r"^(?:n\.?\s*a\.?|nil|none|not\s+(?:stated|known|mentioned|given|legible|readable)|unknown|illegible|"
                      r"blank|do|-+|\?+)$", re.IGNORECASE)

_WORDS = {
    "police_station": re.compile(r"\bpolice station\b"),
    "court": re.compile(r"\bcourt\b|\bmagistrate\b|\btribunal\b|\bsessions judge\b|\bjudge\b"),
    "bank": re.compile(r"\bbank\b"),
    "organisation": re.compile(r"\blimited\b|\bprivate\b|\bcompany\b|\bcorporation\b|\bsociety\b|\btrust\b|\bindustries\b|"
                               r"\benterprises?\b|\btraders\b|\bassociates\b|\bagenc(?:y|ies)\b|\bllp\b|\binc\b|\bfirm\b"),
    "office": re.compile(r"\boffice\b|\bdepartment\b|\blaboratory\b|\bcommissioner(?:ate)?\b|\bdirectorate\b|\bcollector(?:ate)?\b|"
                         r"\bregistrar\b|\btahsil\b|\bmalkhana\b|\bhospital\b|\bmunicipal\b|\bcrime branch\b|\bwing\b|\bcell\b|"
                         r"\bsquad\b|\bbureau\b|\bministry\b|\bauthority\b|\bboard\b"),
}
_BANK_PART = re.compile(r"^(.*?\bb(?:an)?k\b\.?(?:\s*,?\s*(?:ltd|limited)\b\.?)?)", re.IGNORECASE)
_BRANCH = re.compile(r"(?:^|,|\s)\s*([A-Za-z][A-Za-z .'-]{1,40}?)\s+(?:branch|br|brn)\b\.?|\b(?:branch|br\.|brn\.?)\s*[:,-]?\s*([A-Za-z][A-Za-z .'-]{1,40})",
                     re.IGNORECASE)


def _expanded(text: str) -> str:
    s = (text or "").lower()
    s = re.sub(r"\[[^\]]*\]", " ", s)                                          # the reader's notes: "[not legible]"
    for pattern, word in _EXPAND:
        s = re.sub(pattern, word, s)
    return re.sub(r"\s+", " ", s).strip()


def classify(written: str, default: str | None) -> str | None:
    """The kind of a written value: from its own words ("P.S.", "Court", "Bank", "Ltd.", "Office"), else the kind of the
    column it stands in. A value in a place column stays a place and one in a bank column a bank. None = not an entity
    (a person's name in an "author" column, for example). Pure."""
    if default in ("place", "bank"):
        return default
    s = _expanded(written)
    if details.special_bank(written):
        return "bank"
    for kind in ("police_station", "court", "bank", "organisation", "office"):
        if _WORDS[kind].search(s):
            return kind
    return default


def clean(written: str | None) -> str | None:
    """The written value as a name: blanks closed up, the leading "M/s", "At post", "Place:" and the trailing comma or
    full stop taken off. None when nothing is left or the value says nothing ("N.A.", "not stated", "[not legible]")."""
    s = re.sub(r"\[[^\]]*\]", " ", written or "")
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"^(?:at\s*(?:(?:&|and)\s*)?post|at|place|m\s*/\s*s|messrs)\b\.?\s*[:\-]?\s*", "", s, flags=re.IGNORECASE)
    s = s.strip(" ,;:-–")
    last = s.split()[-1] if s.split() else ""
    if s.endswith(".") and len(last.strip(".")) >= 5 and "." not in last.strip("."):     # "Nagpur." but not "B.O.I."
        s = s[:-1]
    if not s or _NOTHING.match(s):
        return None
    return s


@dataclass(frozen=True)
class Key:
    tokens: tuple[str, ...]                    # the telling words, each by its sound, in the written order
    joined: str                                # the same run together: "Ganesh Peth" = "Ganeshpeth"

    @property
    def word_set(self) -> frozenset[str]:
        return frozenset(self.tokens)


def _token_key(t: str) -> str:
    if t.isdigit():
        return t
    k = nm.key(t)
    return k[:-1] if len(k) >= 6 and k.endswith("e") and k[-2] not in "aeiou" else k   # Nagpure / Nagpur


def key(written: str, kind: str) -> Key | None:
    """What a value is compared by. None when it holds no telling word ("Police Station", "Bank", "Court"). Pure."""
    if not written:
        return None
    if kind == "bank_branch":
        bank_written, branch = bank_parts(written)
        bank = key(bank_written, "bank")
        if bank is None or not branch:
            return None
        own = key(branch, "place")
        if own is None:
            return None
        return Key((*bank.tokens, "|", *own.tokens), bank.joined + "|" + own.joined)
    if kind == "bank":
        special = details.special_bank(written)
        if special:
            return Key(("bank:" + special[1],), "bank:" + special[1])
    words = re.findall(r"[a-z0-9]+", _expanded(written))
    toks = tuple(_token_key(w) for w in words if w not in _STOP and w not in _IMPLIED.get(kind, set()))
    toks = tuple(t for t in toks if t)
    if not toks:
        return None
    return Key(toks, "".join(toks))


def bank_parts(written: str) -> tuple[str, str | None]:
    """(the bank as written, the branch as written or None): "Bank of India, Sitabuldi Branch" -> ("Bank of India",
    "Sitabuldi"). Pure."""
    special = details.special_bank(written)
    if special:
        bank = special[0]
        rest = written[written.find(bank) + len(bank):] if bank in written else ""
    else:
        m = _BANK_PART.match(written)
        bank, rest = (m.group(1).strip(" ,"), written[m.end():]) if m else (written, "")
    b = _BRANCH.search(rest)
    branch = (b.group(1) or b.group(2) or "").strip(" .,") if b else ""
    return bank.strip(" ,"), (branch or None)


def facets(kind: str, written: str) -> list[tuple[str, str]]:
    """The entities one written value names: a bank value that names its branch names the bank and the branch. Pure."""
    if kind != "bank":
        return [(kind, written)]
    bank, branch = bank_parts(written)
    if not branch:
        return [("bank", written)]
    return [("bank", clean(bank) or written), ("bank_branch", written)]


def compare(a: Key, b: Key) -> tuple[str, str]:
    """('same' | 'part' | 'maybe' | 'different', why) for two keys of one kind. 'part' = a's words are a part of b's."""
    if a.joined == b.joined:
        return "same", "the same words once case, punctuation, abbreviations and spelling are set aside"
    if sorted(a.tokens) == sorted(b.tokens):
        return "same", "the same words in another order"
    if a.word_set < b.word_set or (len(a.joined) >= 4 and b.joined.startswith(a.joined) and len(a.tokens) < len(b.tokens)):
        return "part", "its words are a part of the other's"
    if (len(a.joined) >= 5 and len(b.joined) >= 5 and a.joined[0] == b.joined[0] and "|" not in a.joined + b.joined
            and SequenceMatcher(None, a.joined, b.joined).ratio() >= 0.9):
        return "maybe", "spelt nearly the same"
    return "different", "other words"


@dataclass
class Value:
    kind: str
    written: str
    key: Key


@dataclass
class Group:
    kind: str
    values: list[Value]
    joined_why: list[str] = field(default_factory=list)

    def canonical(self, counts: dict[str, int] | None = None) -> str:
        """The fullest written form (most words written out, not abbreviated), then the spelling the papers use most
        often, then one not written all in capitals, then the longer. Always one of the written forms."""
        seen = counts or {}

        def spelling(v: Value) -> str:
            return re.sub(r"[^a-z0-9]", "", v.written.lower())

        often: dict[str, int] = {}
        for v in self.values:
            often[spelling(v)] = often.get(spelling(v), 0) + max(1, seen.get(v.written, 1))

        def rank(v: Value) -> tuple[int, int, bool, int, str]:
            out_words = sum(1 for t in re.findall(r"[A-Za-z][A-Za-z.'-]*", v.written)
                            if len(t.strip(".")) >= 4 and not t.endswith(".") and not (t.isupper() and len(t) <= 4))
            return out_words, often[spelling(v)], not v.written.isupper(), len(v.written), v.written

        return max(self.values, key=rank).written


@dataclass
class Grouping:
    groups: list[Group]
    maybe: list[tuple[int, int, str]]                                         # (group, group, why): a person decides
    left_out: list[tuple[str, str]]                                           # (kind, written): names nothing


Decisions = set[tuple[str, frozenset[str]]]


def group(values: list[tuple[str, str]], same: Decisions | None = None, different: Decisions | None = None) -> Grouping:
    """Put the written values (kind, written) of one case into entities. Pure.

    same / different: a person's decisions, each (kind, the pair of written forms); they override the rules.
    Values of different kinds are never joined."""
    same, different = same or set(), different or set()
    left_out: list[tuple[str, str]] = []
    vals: list[Value] = []
    for kind, written in dict.fromkeys(values):
        k = key(clean(written) or "", kind)
        if k is None:
            left_out.append((kind, written))
        else:
            vals.append(Value(kind, written, k))

    def pair_in(decided: Decisions, g: Group, v: Value) -> bool:
        return any((v.kind, frozenset((m.written, v.written))) in decided for m in g.values)

    groups: list[Group] = []
    for v in sorted(vals, key=lambda x: (x.kind, -len(x.key.tokens), x.written)):
        home, why = None, ""
        for g in groups:
            if g.kind != v.kind or pair_in(different, g, v):
                continue
            if pair_in(same, g, v):
                home, why = g, "decided by a person"
                break
            verdicts = [compare(m.key, v.key) for m in g.values]
            if all(x == "same" for x, _ in verdicts):
                home, why = g, verdicts[0][1]
                break
        if home is None:
            groups.append(Group(v.kind, [v]))
        else:
            home.values.append(v)
            home.joined_why.append(f"{v.written}: {why}")

    def blocked(g: Group, h: Group) -> bool:
        return any((g.kind, frozenset((m.written, n.written))) in different for m in g.values for n in h.values)

    # a value whose words are a part of another entity's
    merge_into: dict[int, int] = {}
    maybe: list[tuple[int, int, str]] = []
    for i, g in enumerate(groups):
        fits = [j for j, h in enumerate(groups) if j != i and h.kind == g.kind and not blocked(g, h)
                and all(any(compare(m.key, n.key)[0] == "part" for n in h.values) for m in g.values)]
        if len(fits) == 1 and g.kind in _PART_JOINS:
            merge_into[i] = fits[0]
        elif 1 <= len(fits) <= 3:
            for j in fits:
                why = (f"{g.values[0].written} may be {groups[j].canonical()}: its words are a part of the other's"
                       + (f", and it fits {len(fits)} {KIND_WORD[g.kind]}s of the case" if len(fits) > 1 else ""))
                maybe.append((min(i, j), max(i, j), why))
    # names spelt nearly alike
    for i, g in enumerate(groups):
        for j in range(i + 1, len(groups)):
            h = groups[j]
            if h.kind != g.kind or blocked(g, h) or any(a == i and b == j for a, b, _ in maybe):
                continue
            if any(compare(m.key, n.key)[0] == "maybe" for m in g.values for n in h.values):
                maybe.append((i, j, f"{g.values[0].written} / {h.values[0].written}: spelt nearly the same"))
    # join the parts that fit one entity only (never into a group that is itself joined elsewhere)
    for i, j in list(merge_into.items()):
        if j in merge_into:
            del merge_into[i]
            maybe.append((min(i, j), max(i, j), f"{groups[i].values[0].written} may be {groups[j].canonical()}: its words are a part of the other's"))
            continue
        for v in groups[i].values:
            groups[j].values.append(v)
            groups[j].joined_why.append(f"{v.written}: the only {KIND_WORD[v.kind]} of that name in the case")
    keep = [i for i in range(len(groups)) if i not in merge_into]
    new_index = {old: new for new, old in enumerate(keep)}
    for i, j in merge_into.items():
        new_index[i] = new_index[j]
    out_maybe: list[tuple[int, int, str]] = []
    for a, b, why in maybe:
        x, y = sorted((new_index[a], new_index[b]))
        if x != y and (x, y) not in {(p, q) for p, q, _ in out_maybe}:
            out_maybe.append((x, y, why))
    return Grouping([groups[i] for i in keep], out_maybe, left_out)
