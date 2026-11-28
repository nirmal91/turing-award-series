"""
Concept: the network data model (Charles Bachman, Integrated Data Store, 1963).

Before this, data lived in flat files. If program A and program B both
needed "this customer's orders," each one re-read the whole order file and
checked every record against the customer's id -- and each probably kept its
own private copy of the data to begin with, because there was no shared
place to put it.

Bachman's idea: store each record ONCE, in a shared database, and link
related records directly with pointers instead of re-deriving the
relationship by scanning. A "set" is just a named one-to-many link: one
OWNER record, many MEMBER records, wired together in a ring. Finding "this
customer's orders" becomes "follow the pointer from the customer, then keep
following NEXT" -- you never touch a record that isn't part of the answer.

This is what Bachman meant, in his 1973 Turing lecture, by "the programmer
as navigator": you don't address data by a global coordinate (like a record
number in a file). You move through it one relationship at a time, starting
from wherever you currently are -- the same way you'd navigate a city by
streets, not by coordinates.
"""


def store(records, ref, fields):
    """Create one record. Every record gets pointer slots alongside its data
    -- in a real network database these pointers live in the record itself,
    on disk, not in a separate index."""
    records[ref] = dict(fields)
    records[ref]["_next"] = None
    records[ref]["_prior"] = None
    records[ref]["_owner"] = None
    return ref


def connect(records, rings, owner_ref, member_ref):
    """Wire member_ref into owner_ref's ring, at the end."""
    occurrence = rings.setdefault(owner_ref, [])
    if occurrence:
        last = occurrence[-1]
        records[last]["_next"] = member_ref
        records[member_ref]["_prior"] = last
    occurrence.append(member_ref)
    records[member_ref]["_owner"] = owner_ref


def find_first(rings, owner_ref):
    occurrence = rings.get(owner_ref, [])
    return occurrence[0] if occurrence else None


def find_next(records, member_ref):
    return records[member_ref]["_next"]


def find_owner(records, member_ref):
    """One pointer lookup. No scan, no matter how many members are in the
    ring or where member_ref happens to sit in it."""
    return records[member_ref]["_owner"]


if __name__ == "__main__":
    records = {}
    rings = {}

    store(records, "CUSTOMER:1", {"name": "Alice"})
    store(records, "ORDER:101", {"item": "Widget"})
    store(records, "ORDER:102", {"item": "Gadget"})
    store(records, "ORDER:103", {"item": "Cable"})

    connect(records, rings, "CUSTOMER:1", "ORDER:101")
    connect(records, rings, "CUSTOMER:1", "ORDER:102")
    connect(records, rings, "CUSTOMER:1", "ORDER:103")

    print("Alice's orders, found by navigating -- no scan of any order file:")
    current = find_first(rings, "CUSTOMER:1")
    while current is not None:
        print("  ", current, records[current]["item"])
        current = find_next(records, current)

    print("From any order, jump straight back to its customer:")
    print("  ORDER:102 ->", find_owner(records, "ORDER:102"))
