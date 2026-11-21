"""
Charles Bachman's idea, distilled: a "set" is a ring of pointers.

BEFORE Integrated Data Store (IDS, General Electric, 1964): every application
had its own private file. Payroll kept its own copy of "which department is
this employee in." Scheduling kept another copy. If an employee switched
departments, somebody had to remember to fix it in every file that mentioned
them, and the files quietly disagreed with each other.

AFTER IDS: there is ONE record for the employee. Related record types are
tied together with physical pointers, not duplicated data. Bachman called a
single such relationship a SET: one OWNER record (say, a department) and a
ring of MEMBER records (its employees). The owner points to the first
member, each member points to the next, and the last member points back to
the owner, closing the ring. To find "every employee in this department,"
you walk pointers -- you never scan a file.

The part that makes this a NETWORK model, not a strict tree: one record can
sit in several independent rings at once. Below, Ada is a MEMBER of the
Engineering department's ring, AND a MEMBER of the Compiler project's ring,
at the same time. A tree only lets a record have one parent. Bachman's
sets let a record have as many independent owners as the schema defines
relationships for -- that's the "network" in network database.
"""

# A record is just a dict with a name and a pointer slot per set it is in.
# pointers[set_name] = {"next": ..., "owner": ...}
# An OWNER's own "next" pointer is where the ring begins.

engineering = {"name": "Engineering", "pointers": {}}
compiler = {"name": "Compiler", "pointers": {}}
ada = {"name": "Ada", "pointers": {}}
grace = {"name": "Grace", "pointers": {}}

records = {"Engineering": engineering, "Compiler": compiler, "Ada": ada, "Grace": grace}


def connect(set_name, owner, member):
    """CONNECT: splice `member` into `owner`'s ring, right after the owner."""
    if set_name not in owner["pointers"]:
        owner["pointers"][set_name] = {"next": owner["name"]}  # empty ring points to itself
    first_member_name = owner["pointers"][set_name]["next"]
    member["pointers"][set_name] = {"next": first_member_name, "owner": owner["name"]}
    owner["pointers"][set_name]["next"] = member["name"]


def walk_ring(set_name, owner):
    """FIND FIRST / FIND NEXT WITHIN <set>: follow pointers until we loop
    back to the owner. This is the whole trick -- no scanning, just hops."""
    current_name = owner["pointers"][set_name]["next"]
    while current_name != owner["name"]:
        current = records[current_name]
        yield current["name"]
        current_name = current["pointers"][set_name]["next"]


# Ring 1: DEPT-EMP, owner Engineering, members Ada and Grace.
connect("DEPT-EMP", engineering, ada)
connect("DEPT-EMP", engineering, grace)

# Ring 2: PROJ-EMP, owner Compiler, member Ada.
# Ada now sits in TWO rings at once -- she has two independent owners.
connect("PROJ-EMP", compiler, ada)

print("Who works in Engineering?")
for name in walk_ring("DEPT-EMP", engineering):
    print(" ", name)

print("Who works on Compiler?")
for name in walk_ring("PROJ-EMP", compiler):
    print(" ", name)

print("\nAda's owner in DEPT-EMP:", ada["pointers"]["DEPT-EMP"]["owner"])
print("Ada's owner in PROJ-EMP:", ada["pointers"]["PROJ-EMP"]["owner"])
print("One record, two owners at once. That's the network model.")
