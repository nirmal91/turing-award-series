"""
The network data model, built the way Charles Bachman described it for the
Integrated Data Store (IDS), General Electric, 1963, and later standardized
by the CODASYL Data Base Task Group (1969 / 1971 reports).

BEFORE this: data lived in flat, sequential files. Records carried redundant
copies of whatever foreign key they needed ("this order's customer_id"), and
finding "every order for this customer" meant reading the WHOLE file and
checking that field on every record, in order, no matter where the matches
were. flat_file_scan() below does exactly that -- it has no way to go faster
than examining every record, and if two different programs both needed
"orders by customer," each kept its own copy of this logic and often its own
copy of the file.

AFTER this: records are stored once, in a shared database, and related
records are wired together directly with pointers. A "set" is a named
one-to-many relationship: one OWNER record occurrence, many MEMBER record
occurrences, linked in a ring (OWNER -> first member -> next -> ... -> last
member, each member also pointing back to the owner). Finding "this
customer's orders" is no longer a search -- it's a walk: FIND FIRST, then
FIND NEXT, FIND NEXT, until the ring ends. FIND OWNER jumps straight back,
one pointer, regardless of how deep into the ring you are.

The feature that makes this a NETWORK model and not a hierarchy: a member
record can belong to several DIFFERENT set types at once. The same ORDER can
be a member of a CUSTOMER-ORDERS set (owned by a customer) and a
PRODUCT-ORDERS set (owned by a product) simultaneously. A strict tree -- the
contemporaneous hierarchical model (IBM's IMS) -- gives every record exactly
one parent. Bachman's model does not have that restriction.

Bachman called the result "the programmer as navigator" (his 1973 Turing
lecture title): you don't address a record by a global coordinate like a
record number. You move through the database one relationship at a time,
starting from wherever your "currency" -- DBTG's term for "where you
currently are" -- happens to be.

Pipeline:
    schema (schema CUSTOMER-ORDERS owner=CUSTOMER member=ORDER)
        -> record (store customers, orders, products)
        -> connect (wire a member into an owner's set occurrence -- build the ring)
        -> first / next / owner (navigate the ring -- no scanning, no coordinates)

Run:
    python3 implementation.py              # interactive REPL
    python3 implementation.py practice.ids # load and run a database script
    python3 implementation.py --test       # self-test suite
    python3 implementation.py --verbose    # REPL that prints every pointer update
"""

import sys

VERBOSE = False


# -- Records and the network database ---------------------------------------
#
# A record is a typed, keyed bundle of fields, plus two kinds of pointer
# bookkeeping: owner_of (the set occurrences THIS record owns, if any) and
# member_of (the set occurrences THIS record belongs to, if any). A record
# can appear in both roles, and can be a member of several different set
# types at once -- that's the whole network idea.

class Record:
    def __init__(self, rtype, key, fields):
        self.rtype = rtype
        self.key = key
        self.fields = fields
        self.owner_of = {}   # set_name -> {"first": ref or None, "last": ref or None}
        self.member_of = {}  # set_name -> {"owner": ref, "next": ref or None, "prior": ref or None}


class Database:
    def __init__(self):
        self.schema = {}         # set_name -> (owner_type, member_type)
        self.records = {}        # ref ("TYPE:key") -> Record
        self.cu_run_unit = None       # the single "current record" indicator
        self.cu_record_type = {}      # rtype -> ref or None ("current of record type")
        self.cu_set = {}              # set_name -> ref or None ("current of set")

    def define_set(self, set_name, owner_type, member_type):
        self.schema[set_name] = (owner_type, member_type)
        if VERBOSE:
            print("  schema: %s  OWNER=%s MEMBER=%s" % (set_name, owner_type, member_type))

    def store(self, rtype, key, fields):
        ref = "%s:%s" % (rtype, key)
        if ref in self.records:
            raise ValueError("record already exists: %s" % ref)
        self.records[ref] = Record(rtype, key, fields)
        self.cu_run_unit = ref
        self.cu_record_type[rtype] = ref
        if VERBOSE:
            print("  stored %s  fields=%s" % (ref, fields))
        return ref

    def connect(self, set_name, owner_ref, member_ref):
        owner_type, member_type = self._set_types(set_name)
        owner = self._get(owner_ref)
        member = self._get(member_ref)
        if owner.rtype != owner_type:
            raise ValueError("%s is not an %s record -- %s needs an %s owner"
                              % (owner_ref, owner_type, set_name, owner_type))
        if member.rtype != member_type:
            raise ValueError("%s is not a %s record -- %s needs a %s member"
                              % (member_ref, member_type, set_name, member_type))
        if set_name in member.member_of:
            raise ValueError(
                "%s already belongs to a %s set occurrence (owned by %s) -- "
                "a record can own only one occurrence of a given set type at a time"
                % (member_ref, set_name, member.member_of[set_name]["owner"]))

        occurrence = owner.owner_of.setdefault(set_name, {"first": None, "last": None})
        last_ref = occurrence["last"]
        member.member_of[set_name] = {"owner": owner_ref, "next": None, "prior": last_ref}
        if last_ref is None:
            occurrence["first"] = member_ref
        else:
            self.records[last_ref].member_of[set_name]["next"] = member_ref
        occurrence["last"] = member_ref

        self.cu_run_unit = member_ref
        self.cu_record_type[member_type] = member_ref
        self.cu_set[set_name] = member_ref
        if VERBOSE:
            print("  connected %s into %s owned by %s (position %d)"
                  % (member_ref, set_name, owner_ref, self._position(set_name, owner_ref, member_ref)))

    def find_first(self, set_name, owner_ref):
        owner_type, member_type = self._set_types(set_name)
        owner = self._get(owner_ref)
        if owner.rtype != owner_type:
            raise ValueError("%s is not an %s record" % (owner_ref, owner_type))
        occurrence = owner.owner_of.get(set_name, {"first": None, "last": None})
        first_ref = occurrence["first"]
        if first_ref is None:
            self.cu_set[set_name] = None
            if VERBOSE:
                print("  %s's %s set occurrence is empty" % (owner_ref, set_name))
            return None
        self._land_on(set_name, member_type, first_ref)
        return first_ref

    def find_next(self, set_name):
        current = self.cu_set.get(set_name)
        if current is None:
            raise ValueError("no currency for set %s -- call FIND FIRST before FIND NEXT" % set_name)
        record = self._get(current)
        if set_name not in record.member_of:
            raise ValueError("%s is not a member of set %s -- call FIND FIRST to re-enter it" % (current, set_name))
        nxt = record.member_of[set_name]["next"]
        if nxt is None:
            self.cu_set[set_name] = None
            if VERBOSE:
                print("  end of set %s reached from %s" % (set_name, current))
            return None
        _, member_type = self._set_types(set_name)
        self._land_on(set_name, member_type, nxt)
        return nxt

    def find_owner(self, set_name):
        current = self.cu_set.get(set_name)
        if current is None:
            raise ValueError("no currency for set %s -- call FIND FIRST before FIND OWNER" % set_name)
        record = self._get(current)
        if set_name not in record.member_of:
            raise ValueError("%s is not a member of set %s (already at the owner?)" % (current, set_name))
        owner_ref = record.member_of[set_name]["owner"]
        owner_type, _ = self._set_types(set_name)
        self._land_on(set_name, owner_type, owner_ref)
        if VERBOSE:
            print("  jumped from %s straight to owner %s -- one pointer, no walk back through the ring"
                  % (current, owner_ref))
        return owner_ref

    def _land_on(self, set_name, rtype, ref):
        self.cu_run_unit = ref
        self.cu_record_type[rtype] = ref
        self.cu_set[set_name] = ref

    def _position(self, set_name, owner_ref, member_ref):
        owner = self._get(owner_ref)
        occurrence = owner.owner_of.get(set_name, {"first": None})
        position = 0
        current = occurrence["first"]
        while current is not None:
            position += 1
            if current == member_ref:
                return position
            current = self._get(current).member_of[set_name]["next"]
        return -1

    def _set_types(self, set_name):
        if set_name not in self.schema:
            raise ValueError("no such set type: %s (define it with 'schema' first)" % set_name)
        return self.schema[set_name]

    def _get(self, ref):
        if ref not in self.records:
            raise ValueError("no such record: %s" % ref)
        return self.records[ref]


# -- Before: a flat file and a linear scan -----------------------------------

def flat_file_scan(flat_records, field_name, value):
    """What finding "this customer's orders" required before IDS: records
    sit in a plain file, one per line, each carrying a redundant copy of
    whatever key you'd want to look it up by later. There is no shortcut --
    read every record, check the field, keep the ones that match. This
    always examines every record, whether the matches are at the front, the
    back, or scattered through the middle."""
    matches = []
    examined = 0
    for record in flat_records:
        examined += 1
        if record.get(field_name) == value:
            matches.append(record)
    return matches, examined


# -- REPL / database-script commands -----------------------------------------

BANNER = """The network data model (Charles Bachman, Integrated Data Store, 1963).
Commands:
  schema NAME owner=TYPE member=TYPE     define a set type (one owner type, many members)
  record TYPE id=KEY [field=value ...]   store a record, e.g. record CUSTOMER id=1 name=Alice
  connect SET owner=REF member=REF       wire a member into an owner's set occurrence
  first SET owner=REF                    FIND FIRST: navigate to the set occurrence's first member
  next SET                               FIND NEXT: navigate to the next member in the set
  owner SET                              FIND OWNER: jump straight back to the owner
  show REF                               print a record's fields and pointers (e.g. show ORDER:101)
  currency                               print every currency indicator (where you are right now)
  scan REF                               compare a flat-file scan against navigation, same data
  help                                   show this again
Ctrl-D to quit."""


def parse_kv(tokens):
    kv = {}
    for token in tokens:
        if "=" not in token:
            raise ValueError("expected key=value, got: %s" % token)
        key, value = token.split("=", 1)
        kv[key] = value
    return kv


def print_landing(ref, label):
    if ref is None:
        print("  %s -> (nothing: empty set occurrence, or end of set)" % label)
    else:
        print("  %s -> %s" % (label, ref))


def do_scan(db, customer_ref, set_name="CUSTOMER-ORDERS"):
    flat_orders = []
    for ref, record in db.records.items():
        if record.rtype == "ORDER":
            fields = dict(record.fields)
            fields["_ref"] = ref
            flat_orders.append(fields)

    matches, examined = flat_file_scan(flat_orders, "customer", customer_ref)
    print("  before (flat-file scan): examined %d order record(s), found %d match(es): %s"
          % (examined, len(matches), [m["_ref"] for m in matches]))

    hops = 0
    nav_found = []
    try:
        current = db.find_first(set_name, customer_ref)
    except ValueError as err:
        print("  after (navigation): %s" % err)
        return
    while current is not None:
        hops += 1
        nav_found.append(current)
        current = db.find_next(set_name)
    print("  after (navigation): %d hop(s) along the owner's pointer chain: %s"
          % (hops, nav_found))


def do_command(line, db):
    parts = line.split()
    if len(parts) == 0:
        return
    cmd = parts[0]

    if cmd == "schema" and len(parts) >= 2:
        name = parts[1]
        kv = parse_kv(parts[2:])
        owner_type = kv.get("owner")
        member_type = kv.get("member")
        if owner_type is None or member_type is None:
            print("usage: schema NAME owner=TYPE member=TYPE")
            return
        db.define_set(name, owner_type, member_type)
        print("defined set %s: owner=%s member=%s" % (name, owner_type, member_type))

    elif cmd == "record" and len(parts) >= 2:
        rtype = parts[1]
        kv = parse_kv(parts[2:])
        key = kv.pop("id", None)
        if key is None:
            print("usage: record TYPE id=KEY [field=value ...]")
            return
        ref = db.store(rtype, key, kv)
        print("stored %s  %s" % (ref, kv))

    elif cmd == "connect" and len(parts) >= 2:
        set_name = parts[1]
        kv = parse_kv(parts[2:])
        owner_ref = kv.get("owner")
        member_ref = kv.get("member")
        if owner_ref is None or member_ref is None:
            print("usage: connect SET owner=REF member=REF")
            return
        db.connect(set_name, owner_ref, member_ref)
        print("connected %s into %s owned by %s" % (member_ref, set_name, owner_ref))

    elif cmd == "first" and len(parts) >= 2:
        set_name = parts[1]
        kv = parse_kv(parts[2:])
        owner_ref = kv.get("owner")
        if owner_ref is None:
            print("usage: first SET owner=REF")
            return
        result = db.find_first(set_name, owner_ref)
        print_landing(result, "FIND FIRST %s owner=%s" % (set_name, owner_ref))

    elif cmd == "next" and len(parts) == 2:
        set_name = parts[1]
        result = db.find_next(set_name)
        print_landing(result, "FIND NEXT %s" % set_name)

    elif cmd == "owner" and len(parts) == 2:
        set_name = parts[1]
        result = db.find_owner(set_name)
        print_landing(result, "FIND OWNER %s" % set_name)

    elif cmd == "show" and len(parts) == 2:
        record = db._get(parts[1])
        print("  %s  fields=%s" % (parts[1], record.fields))
        if record.owner_of:
            print("    owns:      %s" % record.owner_of)
        if record.member_of:
            print("    member of: %s" % record.member_of)

    elif cmd == "currency" and len(parts) == 1:
        print("  current of run unit:    %s" % db.cu_run_unit)
        print("  current of record type: %s" % db.cu_record_type)
        print("  current of set:         %s" % db.cu_set)

    elif cmd == "scan" and len(parts) == 2:
        do_scan(db, parts[1])

    elif cmd == "help":
        print(BANNER)

    else:
        print("unknown command: %s (try 'help')" % line)


def repl():
    db = Database()
    print(BANNER)
    while True:
        try:
            line = input("ids> ")
        except EOFError:
            print()
            return
        if line.strip() == "":
            continue
        try:
            do_command(line.strip(), db)
        except (ValueError, KeyError) as err:
            print("error: %s" % err)


def run_file(path):
    """Load and run a database script: one command per line, '#' starts a
    comment. Each command is echoed before it runs, the same as typing it
    into the REPL by hand."""
    db = Database()
    with open(path) as source_file:
        lines = source_file.readlines()
    for raw_line in lines:
        line = raw_line.split("#")[0].strip()
        if line == "":
            continue
        print("ids> " + line)
        try:
            do_command(line, db)
        except (ValueError, KeyError) as err:
            print("error: %s" % err)


# -- Self-test suite ----------------------------------------------------------

def run_tests():
    passed = 0
    total = 0

    def check(description, condition):
        nonlocal passed, total
        total += 1
        mark = "PASS" if condition else "FAIL"
        if condition:
            passed += 1
        print("[%s] %s" % (mark, description))

    # 1. Basic ring: connect order follows navigation order.
    db = Database()
    db.define_set("CUSTOMER-ORDERS", "CUSTOMER", "ORDER")
    db.store("CUSTOMER", "1", {"name": "Alice"})
    db.store("ORDER", "101", {"item": "Widget"})
    db.store("ORDER", "102", {"item": "Gadget"})
    db.store("ORDER", "103", {"item": "Cable"})
    db.connect("CUSTOMER-ORDERS", "CUSTOMER:1", "ORDER:101")
    db.connect("CUSTOMER-ORDERS", "CUSTOMER:1", "ORDER:102")
    db.connect("CUSTOMER-ORDERS", "CUSTOMER:1", "ORDER:103")
    first = db.find_first("CUSTOMER-ORDERS", "CUSTOMER:1")
    second = db.find_next("CUSTOMER-ORDERS")
    third = db.find_next("CUSTOMER-ORDERS")
    check("navigation follows connect order: 101, 102, 103",
          (first, second, third) == ("ORDER:101", "ORDER:102", "ORDER:103"))

    # 2. End of set: one step past the last member returns None and clears currency.
    end = db.find_next("CUSTOMER-ORDERS")
    check("end of set returns None after the last member", end is None)
    check("currency clears at end of set", db.cu_set["CUSTOMER-ORDERS"] is None)

    # 3. FIND OWNER jumps straight back, from any position, in one step.
    db.find_first("CUSTOMER-ORDERS", "CUSTOMER:1")
    db.find_next("CUSTOMER-ORDERS")
    db.find_next("CUSTOMER-ORDERS")  # now sitting on ORDER:103, the third member
    owner = db.find_owner("CUSTOMER-ORDERS")
    check("FIND OWNER from the third member still lands on the owner directly", owner == "CUSTOMER:1")

    # 4. An owner with no members yet: FIND FIRST on an empty set occurrence.
    db.store("CUSTOMER", "2", {"name": "Bob"})
    empty = db.find_first("CUSTOMER-ORDERS", "CUSTOMER:2")
    check("FIND FIRST on a customer with no orders returns None", empty is None)

    # 5. FIND NEXT with no prior FIND FIRST raises an error.
    fresh = Database()
    fresh.define_set("CUSTOMER-ORDERS", "CUSTOMER", "ORDER")
    raised = False
    try:
        fresh.find_next("CUSTOMER-ORDERS")
    except ValueError:
        raised = True
    check("FIND NEXT without currency raises an error", raised)

    # 6. FIND OWNER with no prior FIND FIRST raises an error.
    raised = False
    try:
        fresh.find_owner("CUSTOMER-ORDERS")
    except ValueError:
        raised = True
    check("FIND OWNER without currency raises an error", raised)

    # 7. A record can belong to only ONE occurrence of a given set type at a time.
    one_owner = Database()
    one_owner.define_set("CUSTOMER-ORDERS", "CUSTOMER", "ORDER")
    one_owner.store("CUSTOMER", "1", {})
    one_owner.store("CUSTOMER", "2", {})
    one_owner.store("ORDER", "1", {})
    one_owner.connect("CUSTOMER-ORDERS", "CUSTOMER:1", "ORDER:1")
    raised = False
    try:
        one_owner.connect("CUSTOMER-ORDERS", "CUSTOMER:2", "ORDER:1")
    except ValueError:
        raised = True
    check("a record can own only one CUSTOMER-ORDERS occurrence at a time", raised)

    # 8. THE network feature: the same record is a member of TWO DIFFERENT
    #    set types at once. Impossible in a strict hierarchy (one parent only).
    net = Database()
    net.define_set("CUSTOMER-ORDERS", "CUSTOMER", "ORDER")
    net.define_set("PRODUCT-ORDERS", "PRODUCT", "ORDER")
    net.store("CUSTOMER", "1", {})
    net.store("PRODUCT", "widget", {})
    net.store("ORDER", "1", {})
    net.connect("CUSTOMER-ORDERS", "CUSTOMER:1", "ORDER:1")
    net.connect("PRODUCT-ORDERS", "PRODUCT:widget", "ORDER:1")
    from_customer = net.find_first("CUSTOMER-ORDERS", "CUSTOMER:1")
    from_product = net.find_first("PRODUCT-ORDERS", "PRODUCT:widget")
    check("ORDER:1 is reachable from its customer", from_customer == "ORDER:1")
    check("the SAME ORDER:1 is also reachable from its product -- two owners, two set types, one record",
          from_product == "ORDER:1")

    # 9. Connecting the wrong record type as owner raises an error.
    net.store("CUSTOMER", "9", {})
    net.store("ORDER", "9", {})
    raised = False
    try:
        net.connect("CUSTOMER-ORDERS", "PRODUCT:widget", "ORDER:9")
    except ValueError:
        raised = True
    check("connecting a PRODUCT as the owner of a CUSTOMER-ORDERS set raises an error", raised)

    # 10. Storing a record with a key already in use raises an error.
    raised = False
    try:
        net.store("CUSTOMER", "1", {})
    except ValueError:
        raised = True
    check("storing a record with a key already in use raises an error", raised)

    # 11. Two different owners keep two independent rings -- navigating one
    #     does not disturb the other.
    two = Database()
    two.define_set("CUSTOMER-ORDERS", "CUSTOMER", "ORDER")
    two.store("CUSTOMER", "A", {})
    two.store("CUSTOMER", "B", {})
    two.store("ORDER", "1", {})
    two.store("ORDER", "2", {})
    two.store("ORDER", "3", {})
    two.connect("CUSTOMER-ORDERS", "CUSTOMER:A", "ORDER:1")
    two.connect("CUSTOMER-ORDERS", "CUSTOMER:A", "ORDER:2")
    two.connect("CUSTOMER-ORDERS", "CUSTOMER:B", "ORDER:3")
    a_first = two.find_first("CUSTOMER-ORDERS", "CUSTOMER:A")
    a_second = two.find_next("CUSTOMER-ORDERS")
    a_end = two.find_next("CUSTOMER-ORDERS")
    check("customer A's ring has exactly its 2 orders, in order",
          (a_first, a_second, a_end) == ("ORDER:1", "ORDER:2", None))
    b_first = two.find_first("CUSTOMER-ORDERS", "CUSTOMER:B")
    check("customer B's ring is untouched by A's navigation", b_first == "ORDER:3")

    # 12. The "before": a flat-file scan finds the right records, but always
    #     examines every one of them, regardless of where the matches fall.
    flat = [
        {"id": "1", "customer_id": "A"},
        {"id": "2", "customer_id": "B"},
        {"id": "3", "customer_id": "A"},
        {"id": "4", "customer_id": "C"},
    ]
    matches, examined = flat_file_scan(flat, "customer_id", "A")
    check("flat-file scan finds the right records", [m["id"] for m in matches] == ["1", "3"])
    check("flat-file scan always examines every record, win or lose", examined == len(flat))

    print()
    print("%d/%d passed" % (passed, total))
    return passed == total


# -- Entry point --------------------------------------------------------------

def main():
    global VERBOSE
    args = sys.argv[1:]
    if "--test" in args:
        ok = run_tests()
        sys.exit(0 if ok else 1)
    if "--verbose" in args:
        VERBOSE = True
        print("(verbose mode: every pointer update and currency change is printed)\n")
    files = [a for a in args if not a.startswith("--")]
    if len(files) > 0:
        run_file(files[0])
        return
    repl()


if __name__ == "__main__":
    main()
