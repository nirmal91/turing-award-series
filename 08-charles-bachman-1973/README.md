# Week 08 — Charles W. Bachman (1973)

**ACM Turing Award citation:** *"For his outstanding contributions to database technology."*

---

## My Take

*[Placeholder — written by Nirmal, not AI]*

---

## The Code

[`concept.py`](./concept.py) — the network data model in about 60 lines: records stored once, linked into a ring by a `connect()` call, walked with `find_first()` / `find_next()` / `find_owner()`. No scanning, ever.

[`implementation.py`](./implementation.py) — a full working version: typed records, set-type schemas, ring-structured set occurrences with real owner/next/prior pointers, DBTG-style currency indicators (where you "currently are" in the database), and a flat-file scanner standing in for what you had to do before this existed.

```
schema (schema CUSTOMER-ORDERS owner=CUSTOMER member=ORDER)
    -> record (store customers, orders, products)
    -> connect (wire a member into an owner's set occurrence -- build the ring)
    -> first / next / owner (navigate the ring -- no scanning, no coordinates)
```

What it supports:
- `schema`: define a set type — one owner record type, many member record occurrences
- `record`: store a typed, keyed record (`record ORDER id=101 item=Widget`)
- `connect`: wire a member into an owner's set occurrence, building the ring one link at a time
- `first` / `next` / `owner`: FIND FIRST, FIND NEXT, FIND OWNER — the three navigation primitives from the 1971 CODASYL DBTG specification
- A record can be a member of several *different* set types at once — the feature that makes this a network, not a hierarchy
- `scan`: runs the same lookup two ways — a flat-file linear scan (the "before") and a pointer walk (the "after") — on the same data, so you can see the difference directly
- A REPL, a database-script loader, a 16-case test suite, and a verbose mode that prints every pointer and currency update

```bash
python3 concept.py                       # the core idea, plain
python3 implementation.py                # interactive REPL
python3 implementation.py practice.ids   # load and run a database script
python3 implementation.py --test         # test suite (16 cases)
python3 implementation.py --verbose      # REPL that prints every pointer update
```

Example session:

```
ids> schema CUSTOMER-ORDERS owner=CUSTOMER member=ORDER
defined set CUSTOMER-ORDERS: owner=CUSTOMER member=ORDER
ids> record CUSTOMER id=1 name=Alice
stored CUSTOMER:1  {'name': 'Alice'}
ids> record ORDER id=101 item=Widget
stored ORDER:101  {'item': 'Widget'}
ids> record ORDER id=102 item=Gadget
stored ORDER:102  {'item': 'Gadget'}
ids> connect CUSTOMER-ORDERS owner=CUSTOMER:1 member=ORDER:101
connected ORDER:101 into CUSTOMER-ORDERS owned by CUSTOMER:1
ids> connect CUSTOMER-ORDERS owner=CUSTOMER:1 member=ORDER:102
connected ORDER:102 into CUSTOMER-ORDERS owned by CUSTOMER:1
ids> first CUSTOMER-ORDERS owner=CUSTOMER:1
  FIND FIRST CUSTOMER-ORDERS owner=CUSTOMER:1 -> ORDER:101
ids> next CUSTOMER-ORDERS
  FIND NEXT CUSTOMER-ORDERS -> ORDER:102
ids> owner CUSTOMER-ORDERS
  FIND OWNER CUSTOMER-ORDERS -> CUSTOMER:1
```

`owner CUSTOMER-ORDERS` lands back on `CUSTOMER:1` in one step from `ORDER:102` — it doesn't walk `102 -> 101 -> owner`. The owner pointer is stored directly on the member record, so finding the owner is always one hop, no matter how many members are ahead of it in the ring.

---

## Full Worked Example

This uses the exact data in [`practice.ids`](./practice.ids): two customers, two products, three orders — with `ORDER:101` deliberately shared between a customer's set and a product's set, to make the "network, not hierarchy" point concrete.

### Setup

```
schema CUSTOMER-ORDERS owner=CUSTOMER member=ORDER
schema PRODUCT-ORDERS  owner=PRODUCT  member=ORDER

record CUSTOMER id=1 name=Alice
record CUSTOMER id=2 name=Bob
record PRODUCT  id=widget name=Widget
record ORDER    id=101 item=Widget customer=CUSTOMER:1
record ORDER    id=102 item=Gadget customer=CUSTOMER:1
record ORDER    id=103 item=Widget customer=CUSTOMER:2
```

Each `record` call stores a bundle of fields and gives the record two empty pointer dictionaries: `owner_of` (set occurrences it owns, if any) and `member_of` (set occurrences it belongs to, if any). Nothing is linked yet.

### Building the ring, one `connect` at a time

**`connect CUSTOMER-ORDERS owner=CUSTOMER:1 member=ORDER:101`**

`CUSTOMER:1` has no `CUSTOMER-ORDERS` occurrence yet, so this is the first member. The owner's occurrence record and the member's pointer record both get written:

```
CUSTOMER:1.owner_of["CUSTOMER-ORDERS"]  = {first: "ORDER:101", last: "ORDER:101"}
ORDER:101.member_of["CUSTOMER-ORDERS"]  = {owner: "CUSTOMER:1", next: None, prior: None}
```

**`connect CUSTOMER-ORDERS owner=CUSTOMER:1 member=ORDER:102`**

Now there's already a `last` (`ORDER:101`). The new member gets linked in after it, and `ORDER:101`'s `next` pointer is patched to point at it:

```
CUSTOMER:1.owner_of["CUSTOMER-ORDERS"]  = {first: "ORDER:101", last: "ORDER:102"}
ORDER:101.member_of["CUSTOMER-ORDERS"]  = {owner: "CUSTOMER:1", next: "ORDER:102", prior: None}
ORDER:102.member_of["CUSTOMER-ORDERS"]  = {owner: "CUSTOMER:1", next: None,        prior: "ORDER:101"}
```

That's the whole ring-building rule: three pointers (`next`, `prior`, `owner`) per membership, patched in place as each new member joins.

### Happy path: walking Alice's ring

```
first CUSTOMER-ORDERS owner=CUSTOMER:1
```
Looks up `CUSTOMER:1.owner_of["CUSTOMER-ORDERS"]["first"]` directly — no search — and lands on it: `-> ORDER:101`. "Landing" means three currency indicators get set: current of run unit, current of record type `ORDER`, and current of set `CUSTOMER-ORDERS` — all become `ORDER:101`.

```
next CUSTOMER-ORDERS
```
Reads `ORDER:101.member_of["CUSTOMER-ORDERS"]["next"]`, which is `"ORDER:102"`. Lands there: `-> ORDER:102`.

```
owner CUSTOMER-ORDERS
```
Reads `ORDER:102.member_of["CUSTOMER-ORDERS"]["owner"]`, which is `"CUSTOMER:1"` — stored directly on `ORDER:102` back when it was connected. One lookup, regardless of position: `-> CUSTOMER:1`. This is the detail that made CODASYL systems usable at scale: going "up" never costs more than going "across," because the owner pointer doesn't depend on how deep into the ring you are.

### Edge case 1: an empty set occurrence

Bob (`CUSTOMER:2`) owns exactly one order (`ORDER:103`) in this data, but imagine a brand-new customer with none yet. `first CUSTOMER-ORDERS owner=CUSTOMER:9` would look up `owner_of.get("CUSTOMER-ORDERS", {"first": None})["first"]`, find `None`, and report "empty set occurrence" rather than landing anywhere. `implementation.py --test` asserts exactly this.

### Edge case 2: FIND NEXT without a prior FIND FIRST

`next CUSTOMER-ORDERS`, called on a database where nobody has navigated into `CUSTOMER-ORDERS` yet, has no currency to start from — `cu_set["CUSTOMER-ORDERS"]` is `None` — and raises an error telling you to call `first` first. Navigation has no absolute starting point; you always move *from* somewhere.

### Edge case 3: trying to give a record two owners of the *same* set type

```
connect CUSTOMER-ORDERS owner=CUSTOMER:2 member=ORDER:101
```

`ORDER:101` already has a `CUSTOMER-ORDERS` entry in its `member_of` dict (owned by `CUSTOMER:1`). This raises an error: a record can own only one occurrence of a *given set type* at a time. That rule is what makes a "set" a clean one-to-many relationship instead of a many-to-many tangle.

### The payoff: the same record, two owners, two *different* set types

```
connect PRODUCT-ORDERS owner=PRODUCT:widget member=ORDER:101
```

This succeeds, even though `ORDER:101` is already a member of `CUSTOMER-ORDERS`. `member_of` is a dictionary keyed by set name, so `ORDER:101` now holds two independent entries side by side:

```
ORDER:101.member_of = {
    "CUSTOMER-ORDERS": {owner: "CUSTOMER:1",      next: "ORDER:102", prior: None},
    "PRODUCT-ORDERS":  {owner: "PRODUCT:widget",  next: "ORDER:103", prior: None},
}
```

One record, reachable two completely different ways: "Alice's orders" and "everyone who ordered a widget" both pass through `ORDER:101`, and neither ring knows the other exists. A strict hierarchical database (IBM's contemporaneous IMS) gives every record exactly one parent — this would be impossible there without physically duplicating the order. That one dictionary holding two keys *is* the network model.

### Before vs. after, on the same data

```
scan CUSTOMER:1
  before (flat-file scan): examined 3 order record(s), found 2 match(es): ['ORDER:101', 'ORDER:102']
  after (navigation): 2 hop(s) along the owner's pointer chain: ['ORDER:101', 'ORDER:102']
```

Same answer, two completely different costs. The scan reads every `ORDER` record and checks a field on each one — 3 reads to find 2 matches, and that ratio gets worse, not better, as the file grows. The navigation takes exactly as many steps as there are results: 2 hops for 2 orders, no matter how many other orders exist elsewhere in the database.

---

## ELI5

Imagine every toy in your room has a little card taped to it with your name on it, in case anyone needs to know whose toy it is. If your teacher wants every one of Alice's toys, she has to pick up **every single toy in the room** and read its card — even the ones that obviously aren't Alice's. That takes forever, and if two teachers both want to know the same thing, they each do this separately, every time.

Charles Bachman had a better idea. Instead of writing a name on every toy, build one shelf for each kid, and tie a string from each of their toys to the next one on their shelf. Now if someone asks for Alice's toys, you walk straight to Alice's shelf and follow the string, toy to toy. You never touch a toy that isn't hers.

Here's the clever part: the same toy can have *two* strings at once — one to Alice's shelf, and another to a "red toys" shelf. One toy, two trails, depending on what you're looking for. That's what his database did: instead of searching everything every time, you build the trails once, and just follow them.

---

## ELI10

Charles Bachman didn't start out as a computer scientist. He trained as a mechanical engineer at the University of Michigan and spent the 1950s at Dow Chemical, where he ended up running their early computing operations almost by accident — someone had to, and he was curious enough to volunteer. In 1960 he moved to General Electric in New York, and it was there, working on a factory-management system for a GE plant in Philadelphia, that he ran into a problem nobody had solved cleanly yet: dozens of programs all needed the same manufacturing data — parts, orders, schedules — and each one kept reading and re-reading flat files, checking fields against each other by hand. There was no shared place to put the data once and let every program use it.

His answer was the Integrated Data Store, IDS, running on a GE 235 computer with real production data by the summer of 1963. Instead of flat files, IDS stored records once and linked related ones directly with pointers, in structures Bachman called "sets" — one owner record, many member records, wired together in a ring you could walk. A customer's orders weren't found by scanning a file; you jumped straight to them and followed the chain. He described the idea in a short 1965 trade-journal paper, and by 1969 a committee called CODASYL — the same group behind the COBOL language — had taken the idea and built a formal standard out of it: the Data Base Task Group specification, finalized in 1971, which became the blueprint for a whole generation of commercial systems (Honeywell's IDS/II, Cullinet's IDMS, Univac's DMS-1100).

When Bachman won the Turing Award in 1973, he titled his acceptance lecture "The Programmer as Navigator" — and the title was the point. Before, a programmer thought of data the way you'd watch a conveyor belt: records pass by, one at a time, in whatever order the file happens to store them. Bachman wanted programmers to think like someone finding their way through a city: you don't need global coordinates, you just need to know your current location and which street to take next. He was also, by his own telling, the first Turing Award winner without a PhD — he'd gotten there from a chemical plant, not a university lab.

The network model Bachman built didn't stay dominant forever. Ted Codd published the relational model in 1970, arguing that programmers shouldn't have to know the physical shape of a database at all — just ask a question, in a declarative language, and let the system figure out how to answer it. That argument mostly won: SQL databases are what almost everyone reaches for today. But the instinct Bachman had — store a record once, link it directly to the other records it actually relates to, and walk those links instead of searching everything — never went away. It's exactly how modern graph databases like Neo4j work, and it's the same idea underneath every "node has an edge to another node" system built since.

---

## CS Graduate Level — The Network Model, Navigation, and What Came After

### 1. Before IDS: flat files and the coupling problem

**Before.** In the late 1950s and early 1960s, data lived in sequential files — punched cards, magnetic tape — and each application program owned both the data's physical layout *and* the logic for finding anything in it. If program A needed "every order for customer X," it read the order file from the start and checked a `customer_id` field on every record, because the file had no other structure to exploit. If program B needed the same thing, it wrote its own copy of that same scanning logic, often against its own copy of the file, because there was no shared store to point both programs at. Any change to the file's physical layout — a new field, a reordered record — meant finding and fixing every program that touched it. `flat_file_scan()` in `implementation.py` is this world, exactly: it has no way to go faster than examining every record, because there is nothing in a flat file *to* exploit.

**What was new.** Bachman's Integrated Data Store (General Electric, operational 1963, described in a 1965 trade-journal paper) introduced the idea of a shared, *integrated* database: one copy of the data, multiple programs reading and writing it, with the relationships between records encoded directly in the data itself rather than re-derived by every program that needed them. This is the origin of what the field now calls **data independence** — separating the logical structure an application reasons about from the physical bytes on disk.

### 2. The network model: records, sets, and rings

**What was new, technically.** The CODASYL Data Base Task Group's April 1971 report formalized Bachman's structures into a standard: a database is built from **record types** (a named bundle of fields) and **set types** (a named one-to-many relationship between an owner record type and a member record type). A *set occurrence* is one instance of that relationship — one actual owner record and its actual member records — physically realized as a ring: the owner points to the first member, each member points to the next, the last member's `next` closes the loop (or terminates, depending on the implementation), and — crucially — **every member also stores a direct pointer back to its owner.**

```python
occurrence = owner.owner_of.setdefault(set_name, {"first": None, "last": None})
last_ref = occurrence["last"]
member.member_of[set_name] = {"owner": owner_ref, "next": None, "prior": last_ref}
if last_ref is None:
    occurrence["first"] = member_ref
else:
    self.records[last_ref].member_of[set_name]["next"] = member_ref
occurrence["last"] = member_ref
```

That direct owner pointer is why `find_owner()` is always a single lookup (`record.member_of[set_name]["owner"]`), never a walk backward through the ring to find where it started. The DBTG specification also introduced **currency indicators**: at any moment, the system tracks the "current record of the run unit," the "current record of each record type," and the "current record of each set type" — i.e., *where you are*, for each of several simultaneous frames of reference. `FIND NEXT`, `FIND OWNER`, and the other DML verbs are all defined *relative to currency*, never by an absolute address. `implementation.py`'s `cu_run_unit`, `cu_record_type`, and `cu_set` are a direct implementation of this.

**The feature that makes it a *network*, not a tree.** The hierarchical model — IBM's IMS, roughly contemporaneous — restricts every record to exactly one parent, so the whole database is a forest of trees. CODASYL's model drops that restriction: a member record type can appear in several different set types at once, each with a different owner. `implementation.py` represents this directly — `Record.member_of` is a dict keyed by set name, so one `ORDER` record carries one `member_of["CUSTOMER-ORDERS"]` entry *and* one `member_of["PRODUCT-ORDERS"]` entry, independently. That's not a simplification for this chapter; it's the actual technical content of "network" in "network data model" — the relationship graph is not required to be acyclic or single-parented.

**Schema notation.** Bachman also gave the field a diagramming convention — the **Bachman diagram** ("Data Structure Diagrams," *DATA BASE*, 1969): boxes for record types, arrows for set types, pointed from owner to member. It's a visual shorthand for exactly the schema this chapter's `schema` command declares in text. Peter Chen cited Bachman's diagrams directly as an influence when he published the entity-relationship model in 1976 — the ER diagram most database courses teach today is a direct descendant.

### 3. The navigational / relational split

**The tension.** CODASYL's DML required a program to know the *set structure* to retrieve anything — you had to know which sets existed and navigate them explicitly, one `FIND` at a time, the way `implementation.py`'s REPL commands do. Ted Codd's 1970 paper, "A Relational Model of Data for Large Shared Data Banks," argued this was a design flaw: application code shouldn't need to know the physical access path at all. A relational system takes a **declarative** query (expressed, eventually, in SQL) and figures out the access path itself; the logical schema and the physical storage can change independently of every program that queries it. Bachman and Codd disagreed publicly and substantively about which approach served programmers better — Bachman's camp argued navigational access gave programmers direct, predictable control over performance; Codd's camp argued that control wasn't worth the coupling cost. For the overwhelming majority of general-purpose applications, Codd's argument won: relational databases and SQL became, and remain, the default.

**What didn't disappear.** The navigational instinct Bachman built — store a relationship once, as a direct link, and walk it instead of searching for it — is exactly how modern **graph databases** (Neo4j and others) work: nodes, labeled edges, and traversal queries that follow edges directly rather than joining tables. It's also how in-memory pointer-based data structures (linked lists, trees, the adjacency lists underneath most graph algorithms) have always worked; CODASYL's contribution was building a *persistent, shared, multi-application* database around that same idea, decades before "graph database" was a product category.

### 4. What descended from it, concretely

- **Data independence** — separating what a program asks for from how the data is physically stored — is foundational to every database system built since, relational or not.
- **Schema / subschema** — DBTG distinguished a single global schema from per-program "subschemas" (restricted views of it), an early form of the view/abstraction layer every modern database exposes.
- **Bachman diagrams → ER diagrams** — directly cited by Peter Chen as a predecessor notation.
- **Graph databases** — the navigational, pointer-following access pattern CODASYL standardized is the dominant paradigm again, just rebranded, wherever relationships matter more than tabular joins.
- **IDMS, DMS-1100, IDS/II** — commercial systems built directly on the DBTG specification; some, in modified forms, still run production workloads today, more than fifty years later.

---

## Papers and Citations

| Paper | Venue | Year |
|---|---|---|
| [Integrated Data Store](https://en.wikipedia.org/wiki/Integrated_Data_Store) | DPMA Quarterly | 1965 |
| [Data Structure Diagrams](https://en.wikipedia.org/wiki/Bachman_diagram) *(introduced the Bachman diagram notation)* | DATA BASE (ACM SIGBDP), 1(2):4-10 | 1969 |
| [The Programmer as Navigator](https://doi.org/10.1145/355611.362534) *(Turing Award Lecture)* | Communications of the ACM, 16(11) | 1973 |
| [CODASYL Data Base Task Group — April 1971 Report](https://en.wikipedia.org/wiki/Data_Base_Task_Group) | CODASYL | 1971 |
| [The Origin of the Integrated Data Store (IDS): The First Direct-Access DBMS](https://doi.org/10.1109/MAHC.2009.110) | IEEE Annals of the History of Computing, 31(4) | 2009 |
| [A Relational Model of Data for Large Shared Data Banks](https://doi.org/10.1145/362384.362685) *(Codd — the alternative the field eventually standardized on)* | Communications of the ACM, 13(6) | 1970 |

---

*Previous: [Week 07 — Edsger W. Dijkstra (1972)](../07-edsger-dijkstra-1972/)*
