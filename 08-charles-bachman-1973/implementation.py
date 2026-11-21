"""
A small CODASYL-style network database, built the way Charles Bachman's
Integrated Data Store (IDS, General Electric, 1964) and the CODASYL Data
Base Task Group's 1969/1971 standard described it.

BEFORE this: each application owned its own flat files. Payroll's employee
file and scheduling's employee file were two separate copies of the same
facts, kept in sync by hand (or not kept in sync at all). Finding "every
employee in this department" meant reading the whole file, start to end,
checking every record.

AFTER this: there is ONE shared pool of records (self.records below).
Relationships between record types are declared once, as named SETS
(define_set), and physically wired together as rings of pointers -- not
recomputed, not duplicated. An "owner" record (e.g. a DEPARTMENT) points to
its first "member" record (an EMPLOYEE); each member points to the next;
the last member points back to the owner, closing the ring. Finding every
member is a pointer walk, not a file scan: FIND FIRST, then FIND NEXT,
FIND NEXT, ... until you loop back to the owner.

This is the "network" model (as opposed to the strictly tree-shaped
hierarchical model IBM's IMS used): a record can be a member of several
different SET TYPES at once, each with its own owner. A WORKS_ON record in
this chapter's demo is simultaneously a member of an EMPLOYEE's ring and a
PROJECT's ring -- two independent owners, which is exactly what a tree
cannot express and a network can. That junction-record pattern (WORKS_ON
linking EMPLOYEE and PROJECT) is also precisely how many-to-many
relationships had to be modeled: a set type can only give a member ONE
owner, so a genuine many-to-many needs a small linking record type that is
a member of two different one-to-many sets.

Bachman called the resulting style of programming "The Programmer as
Navigator" (his 1973 Turing Award lecture): instead of reading a tape start
to finish, you steer -- FIND, then FIND OWNER, then FIND NEXT -- through a
web of pre-wired relationships to the exact records you want.

Pipeline:
    deftype / defset         -> declare the schema (record types, set types)
    store / connect          -> populate records and wire them into rings
    find / first / next /
    prior / owner            -> navigate (CODASYL's DML verbs)
    disconnect / erase       -> unwire and remove

Run:
    python3 implementation.py              # interactive REPL, empty schema
    python3 implementation.py company.ndb  # load and run a command script
    python3 implementation.py --test       # self-test suite
    python3 implementation.py --verbose    # REPL that prints every pointer update
"""

import sys

VERBOSE = False


def log(msg):
    if VERBOSE:
        print(f"    [internals] {msg}")


class NetworkDBError(Exception):
    pass


class NetworkDB:
    """A minimal CODASYL-style network database: record types, set types
    (owner-coupled rings of pointers), and the FIND/STORE/CONNECT DML."""

    def __init__(self):
        self.record_types = {}       # type name -> list of field names
        self.sets = {}               # set name -> dict(owner_type, member_type, membership, insertion)
        self.records = {}            # record id -> dict(type, fields, pointers)
        self.index = {}               # type name -> list of record ids (for CALC-style FIND)
        self._next_id = 1

        # Currency indicators -- CODASYL's "cursors." The engine always
        # remembers where you last were, so FIND NEXT / FIND OWNER know
        # where to navigate from without you repeating the record id.
        self.current_of_run_unit = None
        self.current_of_record_type = {}
        self.current_of_set = {}

    # ---- schema definition ------------------------------------------------

    def define_record_type(self, name, fields):
        self.record_types[name] = list(fields)

    def define_set(self, name, owner_type, member_type, membership="MANDATORY", insertion="MANUAL"):
        if membership not in ("MANDATORY", "OPTIONAL"):
            raise NetworkDBError(f"membership must be MANDATORY or OPTIONAL, got {membership}")
        if insertion not in ("AUTOMATIC", "MANUAL"):
            raise NetworkDBError(f"insertion must be AUTOMATIC or MANUAL, got {insertion}")
        self.sets[name] = {
            "owner_type": owner_type,
            "member_type": member_type,
            "membership": membership,
            "insertion": insertion,
        }

    # ---- STORE / CONNECT / DISCONNECT / ERASE ------------------------------

    def store(self, record_type, fields, owner_sets=None):
        """STORE: create a new record. If this type owns any set types, it
        starts as the owner of an empty ring (next/prior point to itself).
        If `owner_sets` is given ({set_name: owner_id}), the new record is
        immediately CONNECTed into those set occurrences -- mirroring
        CODASYL's AUTOMATIC insertion class."""
        if record_type not in self.record_types:
            raise NetworkDBError(f"no such record type: {record_type}")
        rec_id = self._next_id
        self._next_id += 1
        pointers = {}
        for set_name, sdef in self.sets.items():
            if sdef["owner_type"] == record_type:
                pointers[set_name] = {"next": rec_id, "prior": rec_id, "owner": None}
        self.records[rec_id] = {"type": record_type, "fields": dict(fields), "pointers": pointers}
        self.index.setdefault(record_type, []).append(rec_id)
        log(f"STORE {record_type} #{rec_id} {fields}")
        self.current_of_run_unit = rec_id
        self.current_of_record_type[record_type] = rec_id
        if owner_sets:
            for set_name, owner_id in owner_sets.items():
                self.connect(set_name, owner_id, rec_id)
        return rec_id

    def connect(self, set_name, owner_id, member_id):
        """CONNECT: splice member_id into owner_id's ring, at the tail (just
        before the ring closes back to the owner)."""
        sdef = self._set(set_name)
        owner = self._record(owner_id)
        member = self._record(member_id)
        if owner["type"] != sdef["owner_type"]:
            raise NetworkDBError(f"#{owner_id} is a {owner['type']}, not owner type {sdef['owner_type']} of {set_name}")
        if member["type"] != sdef["member_type"]:
            raise NetworkDBError(f"#{member_id} is a {member['type']}, not member type {sdef['member_type']} of {set_name}")
        existing = member["pointers"].get(set_name)
        if existing and existing["owner"] is not None:
            raise NetworkDBError(
                f"#{member_id} is already a member of {set_name} (owned by #{existing['owner']}); "
                f"disconnect or reconnect first"
            )
        last_id = owner["pointers"][set_name]["prior"]  # last member, or the owner itself if the ring is empty
        member["pointers"][set_name] = {"next": owner_id, "prior": last_id, "owner": owner_id}
        self._record(last_id)["pointers"][set_name]["next"] = member_id
        owner["pointers"][set_name]["prior"] = member_id
        log(f"CONNECT {set_name}: owner #{owner_id} <- member #{member_id} (after #{last_id})")

    def disconnect(self, set_name, member_id):
        self._disconnect(set_name, member_id, force=False)

    def reconnect(self, set_name, member_id, new_owner_id):
        """CODASYL's RECONNECT: move a member from its current owner to a
        new one in a single step, bypassing the MANDATORY-membership check
        that a bare DISCONNECT would hit (the member is never left
        ownerless, even momentarily)."""
        self._disconnect(set_name, member_id, force=True)
        self.connect(set_name, new_owner_id, member_id)

    def _disconnect(self, set_name, member_id, force):
        sdef = self._set(set_name)
        member = self._record(member_id)
        ptrs = member["pointers"].get(set_name)
        if not ptrs or ptrs["owner"] is None:
            raise NetworkDBError(f"#{member_id} is not currently a member of {set_name}")
        if sdef["membership"] == "MANDATORY" and not force:
            raise NetworkDBError(
                f"{set_name} membership is MANDATORY -- #{member_id} can't be disconnected "
                f"without a RECONNECT to a new owner"
            )
        prior_id, next_id = ptrs["prior"], ptrs["next"]
        self._record(prior_id)["pointers"][set_name]["next"] = next_id
        self._record(next_id)["pointers"][set_name]["prior"] = prior_id
        member["pointers"][set_name] = {"next": member_id, "prior": member_id, "owner": None}
        log(f"DISCONNECT {set_name}: member #{member_id} removed, #{prior_id} relinked to #{next_id}")

    def erase(self, record_id, cascade=False):
        """ERASE: delete a record. A record that owns a non-empty ring
        can't be erased unless cascade=True (CODASYL's "ERASE ALL"), which
        erases its whole membership first."""
        rec = self._record(record_id)
        for set_name, ptrs in list(rec["pointers"].items()):
            if ptrs["owner"] is not None:
                self._disconnect(set_name, record_id, force=True)
            else:
                first = ptrs["next"]
                if first != record_id:
                    if not cascade:
                        raise NetworkDBError(
                            f"#{record_id} still owns members in {set_name}; use cascade=True (ERASE ALL)"
                        )
                    member_id = first
                    while True:
                        next_id = self._record(member_id)["pointers"][set_name]["next"]
                        self.erase(member_id, cascade=True)
                        if next_id == record_id:
                            break
                        member_id = next_id
        self.index[rec["type"]].remove(record_id)
        del self.records[record_id]
        log(f"ERASE #{record_id}")

    # ---- FIND (navigation) -------------------------------------------------

    def find_calc(self, record_type, **key):
        """FIND ANY ... USING <key>: locate a record by field values. In a
        real CODASYL system this is an index (CALC) lookup; here it's a
        linear scan over that type's records, which is the same contract."""
        for rec_id in self.index.get(record_type, []):
            fields = self.records[rec_id]["fields"]
            if all(fields.get(k) == v for k, v in key.items()):
                self._set_currency(record_type, rec_id)
                log(f"FIND {record_type} USING {key} -> #{rec_id}")
                return rec_id
        return None

    def find_first(self, set_name, owner_id):
        return self._walk_from_owner(set_name, owner_id, "next")

    def find_last(self, set_name, owner_id):
        return self._walk_from_owner(set_name, owner_id, "prior")

    def _walk_from_owner(self, set_name, owner_id, direction):
        owner = self._record(owner_id)
        candidate = owner["pointers"][set_name][direction]
        if self._record(candidate)["pointers"][set_name]["owner"] is None:
            self.current_of_set[set_name] = owner_id
            return None  # ring is empty: the "next" member is the owner itself
        self._set_currency(self.records[candidate]["type"], candidate)
        self.current_of_set[set_name] = candidate
        return candidate

    def find_next(self, set_name):
        return self._walk_from_current(set_name, "next")

    def find_prior(self, set_name):
        return self._walk_from_current(set_name, "prior")

    def _walk_from_current(self, set_name, direction):
        current_id = self.current_of_set.get(set_name)
        if current_id is None:
            raise NetworkDBError(f"no current of set {set_name} -- FIND FIRST within it first")
        candidate = self._record(current_id)["pointers"][set_name][direction]
        if self._record(candidate)["pointers"][set_name]["owner"] is None:
            self.current_of_set[set_name] = candidate  # landed back on the owner: ring exhausted
            return None
        self._set_currency(self.records[candidate]["type"], candidate)
        self.current_of_set[set_name] = candidate
        return candidate

    def find_owner(self, set_name, member_id=None):
        """FIND OWNER WITHIN <set>: jump from a member straight to its
        owner -- one pointer hop, no matter how large the ring is."""
        rid = member_id if member_id is not None else self.current_of_run_unit
        if rid is None:
            raise NetworkDBError("no current record to find the owner of")
        owner_id = self._record(rid)["pointers"].get(set_name, {}).get("owner")
        if owner_id is None:
            raise NetworkDBError(f"#{rid} is not a member of any {set_name} occurrence")
        self._set_currency(self.records[owner_id]["type"], owner_id)
        self.current_of_set[set_name] = owner_id
        return owner_id

    def _set_currency(self, record_type, rec_id):
        self.current_of_run_unit = rec_id
        self.current_of_record_type[record_type] = rec_id

    # ---- helpers ------------------------------------------------------------

    def _record(self, rec_id):
        if rec_id not in self.records:
            raise NetworkDBError(f"no such record: #{rec_id}")
        return self.records[rec_id]

    def _set(self, set_name):
        if set_name not in self.sets:
            raise NetworkDBError(f"no such set: {set_name}")
        return self.sets[set_name]

    def ring(self, set_name, owner_id):
        """Not a CODASYL verb -- a convenience for teaching/--verbose: walk
        the whole ring and return it as a plain list of member ids."""
        members = []
        current = self.find_first(set_name, owner_id)
        while current is not None:
            members.append(current)
            current = self.find_next(set_name)
        return members

    def describe(self, rec_id):
        rec = self.records[rec_id]
        return f"#{rec_id} {rec['type']} {rec['fields']}"


# ---- a default demo schema, matching the chapter's README worked example ---

def build_company_schema(db):
    db.define_record_type("DEPARTMENT", ["name"])
    db.define_record_type("EMPLOYEE", ["name"])
    db.define_record_type("PROJECT", ["name"])
    db.define_record_type("WORKS_ON", ["hours"])
    db.define_set("DEPT_EMP", owner_type="DEPARTMENT", member_type="EMPLOYEE",
                  membership="MANDATORY", insertion="AUTOMATIC")
    db.define_set("EMP_WORKSON", owner_type="EMPLOYEE", member_type="WORKS_ON",
                  membership="OPTIONAL", insertion="AUTOMATIC")
    db.define_set("PROJ_WORKSON", owner_type="PROJECT", member_type="WORKS_ON",
                  membership="OPTIONAL", insertion="AUTOMATIC")


# ---------------------------------------------------------------------------
# REPL / script runner
# ---------------------------------------------------------------------------

HELP = """\
Commands (CODASYL's DML, spelled out):
  deftype TYPE field1 field2 ...
  defset SET owner=TYPE member=TYPE [membership=MANDATORY|OPTIONAL] [insertion=AUTOMATIC|MANUAL]
  store TYPE field=value ...                       (MANUAL insertion types)
  store TYPE field=value ... into SET owner=ID      (AUTOMATIC insertion types)
  connect SET owner=ID member=ID
  disconnect SET member=ID
  reconnect SET member=ID owner=ID
  find TYPE field=value                            (FIND ANY ... USING key)
  first SET owner=ID                                (FIND FIRST WITHIN SET)
  next SET                                          (FIND NEXT WITHIN SET)
  prior SET                                         (FIND PRIOR WITHIN SET)
  owner SET [member=ID]                             (FIND OWNER WITHIN SET)
  ring SET owner=ID                                 (walk the whole ring at once)
  get ID
  erase ID [cascade]
  schema
  help
  quit
"""


def parse_kv_args(tokens):
    kv = {}
    rest = []
    for tok in tokens:
        if "=" in tok:
            k, v = tok.split("=", 1)
            kv[k] = int(v) if v.lstrip("-").isdigit() else v
        else:
            rest.append(tok)
    return kv, rest


def run_command(db, line, echo=print):
    line = line.strip()
    if not line or line.startswith("#"):
        return
    tokens = line.split()
    cmd, args = tokens[0].lower(), tokens[1:]

    try:
        if cmd == "deftype":
            name, fields = args[0], args[1:]
            db.define_record_type(name, fields)
            echo(f"defined record type {name} ({', '.join(fields)})")

        elif cmd == "defset":
            name = args[0]
            kv, _ = parse_kv_args(args[1:])
            db.define_set(name, owner_type=kv["owner"], member_type=kv["member"],
                          membership=kv.get("membership", "MANDATORY"),
                          insertion=kv.get("insertion", "MANUAL"))
            echo(f"defined set {name}: owner={kv['owner']} member={kv['member']} "
                 f"membership={kv.get('membership', 'MANDATORY')} insertion={kv.get('insertion', 'MANUAL')}")

        elif cmd == "store":
            record_type = args[0]
            rest = args[1:]
            owner_sets = None
            if "into" in rest:
                i = rest.index("into")
                set_name = rest[i + 1]
                kv_fields, _ = parse_kv_args(rest[:i])
                kv_owner, _ = parse_kv_args(rest[i + 2:])
                owner_sets = {set_name: kv_owner["owner"]}
                fields = kv_fields
            else:
                fields, _ = parse_kv_args(rest)
            rec_id = db.store(record_type, fields, owner_sets=owner_sets)
            echo(f"stored {record_type} #{rec_id} {fields}")

        elif cmd == "connect":
            set_name = args[0]
            kv, _ = parse_kv_args(args[1:])
            db.connect(set_name, kv["owner"], kv["member"])
            echo(f"connected #{kv['member']} into {set_name} owned by #{kv['owner']}")

        elif cmd == "disconnect":
            set_name = args[0]
            kv, _ = parse_kv_args(args[1:])
            db.disconnect(set_name, kv["member"])
            echo(f"disconnected #{kv['member']} from {set_name}")

        elif cmd == "reconnect":
            set_name = args[0]
            kv, _ = parse_kv_args(args[1:])
            db.reconnect(set_name, kv["member"], kv["owner"])
            echo(f"reconnected #{kv['member']} to {set_name} owned by #{kv['owner']}")

        elif cmd == "find":
            record_type = args[0]
            kv, _ = parse_kv_args(args[1:])
            rec_id = db.find_calc(record_type, **kv)
            echo(db.describe(rec_id) if rec_id is not None else "not found")

        elif cmd == "first":
            set_name = args[0]
            kv, _ = parse_kv_args(args[1:])
            rec_id = db.find_first(set_name, kv["owner"])
            echo(db.describe(rec_id) if rec_id is not None else "(empty set)")

        elif cmd == "next":
            rec_id = db.find_next(args[0])
            echo(db.describe(rec_id) if rec_id is not None else "(end of set)")

        elif cmd == "prior":
            rec_id = db.find_prior(args[0])
            echo(db.describe(rec_id) if rec_id is not None else "(start of set)")

        elif cmd == "owner":
            set_name = args[0]
            kv, _ = parse_kv_args(args[1:])
            rec_id = db.find_owner(set_name, kv.get("member"))
            echo(db.describe(rec_id))

        elif cmd == "ring":
            set_name = args[0]
            kv, _ = parse_kv_args(args[1:])
            members = db.ring(set_name, kv["owner"])
            if members:
                echo(" -> ".join(db.describe(m) for m in members))
            else:
                echo("(empty set)")

        elif cmd == "get":
            echo(db.describe(int(args[0])))

        elif cmd == "erase":
            cascade = "cascade" in args[1:]
            db.erase(int(args[0]), cascade=cascade)
            echo(f"erased #{args[0]}")

        elif cmd == "schema":
            for name, fields in db.record_types.items():
                echo(f"  record {name}: {', '.join(fields)}")
            for name, sdef in db.sets.items():
                echo(f"  set {name}: owner={sdef['owner_type']} member={sdef['member_type']} "
                     f"membership={sdef['membership']} insertion={sdef['insertion']}")

        elif cmd in ("help", "?"):
            echo(HELP)

        else:
            echo(f"unknown command: {cmd} (try 'help')")

    except (NetworkDBError, KeyError, IndexError, ValueError) as exc:
        echo(f"error: {exc}")


def run_script(path):
    db = NetworkDB()
    with open(path) as f:
        for line in f:
            line = line.rstrip("\n")
            if line.strip() and not line.strip().startswith("#"):
                print(f"ndb> {line}")
            run_command(db, line)


def repl():
    db = NetworkDB()
    print("Network database REPL. Type 'help' for commands, 'quit' to exit.")
    print("Nothing is defined yet -- start with 'deftype' and 'defset', or")
    print("load a script: python3 implementation.py company.ndb")
    while True:
        try:
            line = input("ndb> ")
        except EOFError:
            break
        if line.strip().lower() in ("quit", "exit"):
            break
        run_command(db, line)


# ---------------------------------------------------------------------------
# Self-test suite
# ---------------------------------------------------------------------------

def run_tests():
    passed = 0
    failed = 0

    def check(label, condition):
        nonlocal passed, failed
        if condition:
            passed += 1
            print(f"  ok   {label}")
        else:
            failed += 1
            print(f"  FAIL {label}")

    def fresh_company():
        db = NetworkDB()
        build_company_schema(db)
        eng = db.store("DEPARTMENT", {"name": "Engineering"})
        sales = db.store("DEPARTMENT", {"name": "Sales"})
        ada = db.store("EMPLOYEE", {"name": "Ada"}, owner_sets={"DEPT_EMP": eng})
        grace = db.store("EMPLOYEE", {"name": "Grace"}, owner_sets={"DEPT_EMP": eng})
        bob = db.store("EMPLOYEE", {"name": "Bob"}, owner_sets={"DEPT_EMP": sales})
        compiler = db.store("PROJECT", {"name": "Compiler"})
        billing = db.store("PROJECT", {"name": "Billing"})
        w1 = db.store("WORKS_ON", {"hours": 20}, owner_sets={"EMP_WORKSON": ada, "PROJ_WORKSON": compiler})
        w2 = db.store("WORKS_ON", {"hours": 10}, owner_sets={"EMP_WORKSON": ada, "PROJ_WORKSON": billing})
        w3 = db.store("WORKS_ON", {"hours": 15}, owner_sets={"EMP_WORKSON": grace, "PROJ_WORKSON": compiler})
        ids = dict(eng=eng, sales=sales, ada=ada, grace=grace, bob=bob,
                   compiler=compiler, billing=billing, w1=w1, w2=w2, w3=w3)
        return db, ids

    # 1. STORE with AUTOMATIC insertion connects immediately.
    db, ids = fresh_company()
    check("Ada's DEPT_EMP owner is Engineering right after STORE",
          db.records[ids["ada"]]["pointers"]["DEPT_EMP"]["owner"] == ids["eng"])

    # 2. FIND FIRST / FIND NEXT walks the whole ring, in insertion order.
    db, ids = fresh_company()
    first = db.find_first("DEPT_EMP", ids["eng"])
    second = db.find_next("DEPT_EMP")
    check("Engineering's ring is Ada then Grace", [first, second] == [ids["ada"], ids["grace"]])

    # 3. The ring closes: FIND NEXT past the last member returns None.
    third = db.find_next("DEPT_EMP")
    check("FIND NEXT past the last member returns None (ring closed)", third is None)

    # 4. FIND FIRST on an empty set occurrence returns None.
    db, ids = fresh_company()
    empty_dept = db.store("DEPARTMENT", {"name": "Legal"})
    check("FIND FIRST on a department with no employees is None",
          db.find_first("DEPT_EMP", empty_dept) is None)

    # 5. A WORKS_ON record has two independent owners at once -- the network property.
    db, ids = fresh_company()
    check("w1's EMP_WORKSON owner is Ada", db.find_owner("EMP_WORKSON", ids["w1"]) == ids["ada"])
    check("w1's PROJ_WORKSON owner is Compiler", db.find_owner("PROJ_WORKSON", ids["w1"]) == ids["compiler"])

    # 6. Navigating "what projects does Ada work on" via two pointer hops per answer.
    db, ids = fresh_company()
    w = db.find_first("EMP_WORKSON", ids["ada"])
    projects = []
    while w is not None:
        projects.append(db.find_owner("PROJ_WORKSON", w))
        w = db.find_next("EMP_WORKSON")
    check("Ada works on exactly Compiler and Billing",
          sorted(projects) == sorted([ids["compiler"], ids["billing"]]))

    # 7. CONNECT refuses a member that's already connected to that set type.
    db, ids = fresh_company()
    try:
        db.connect("DEPT_EMP", ids["sales"], ids["ada"])
        check("CONNECT on an already-connected member raises", False)
    except NetworkDBError:
        check("CONNECT on an already-connected member raises", True)

    # 8. DISCONNECT on a MANDATORY set is refused without a RECONNECT.
    db, ids = fresh_company()
    try:
        db.disconnect("DEPT_EMP", ids["ada"])
        check("DISCONNECT on a MANDATORY set raises", False)
    except NetworkDBError:
        check("DISCONNECT on a MANDATORY set raises", True)

    # 9. RECONNECT moves a MANDATORY member without ever leaving it ownerless.
    db, ids = fresh_company()
    db.reconnect("DEPT_EMP", ids["ada"], ids["sales"])
    check("RECONNECT moves Ada to Sales", db.find_owner("DEPT_EMP", ids["ada"]) == ids["sales"])
    check("Engineering's ring now has only Grace", db.ring("DEPT_EMP", ids["eng"]) == [ids["grace"]])

    # 10. DISCONNECT on an OPTIONAL set relinks the ring correctly.
    db, ids = fresh_company()
    db.disconnect("PROJ_WORKSON", ids["w3"])
    check("disconnecting w3 leaves Compiler's ring with just w1",
          db.ring("PROJ_WORKSON", ids["compiler"]) == [ids["w1"]])
    check("w3 itself is now ownerless in PROJ_WORKSON",
          db.records[ids["w3"]]["pointers"]["PROJ_WORKSON"]["owner"] is None)

    # 11. ERASE refuses to delete an owner with members still connected.
    db, ids = fresh_company()
    try:
        db.erase(ids["eng"])
        check("ERASE without cascade on a non-empty owner raises", False)
    except NetworkDBError:
        check("ERASE without cascade on a non-empty owner raises", True)

    # 12. ERASE with cascade removes the owner and every member transitively.
    db, ids = fresh_company()
    db.erase(ids["ada"], cascade=True)
    check("cascading erase of Ada also erases her WORKS_ON records",
          ids["w1"] not in db.records and ids["w2"] not in db.records)
    check("Compiler's ring no longer includes w1 after the cascade",
          db.ring("PROJ_WORKSON", ids["compiler"]) == [ids["w3"]])

    # 13. FIND NEXT with no prior FIND FIRST raises (no currency established).
    db, ids = fresh_company()
    try:
        db.find_next("DEPT_EMP")
        check("FIND NEXT with no currency raises", False)
    except NetworkDBError:
        check("FIND NEXT with no currency raises", True)

    # 14. FIND ANY (CALC) locates a record by field value.
    db, ids = fresh_company()
    found = db.find_calc("EMPLOYEE", name="Grace")
    check("FIND ANY EMPLOYEE USING name=Grace finds Grace", found == ids["grace"])

    print(f"\n{passed} passed, {failed} failed")
    return failed == 0


if __name__ == "__main__":
    if "--verbose" in sys.argv:
        VERBOSE = True
        sys.argv.remove("--verbose")

    if "--test" in sys.argv:
        ok = run_tests()
        sys.exit(0 if ok else 1)
    elif len(sys.argv) > 1:
        run_script(sys.argv[1])
    else:
        repl()
