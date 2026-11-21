# Week 08 — Charles W. Bachman (1973)

**ACM Turing Award citation:** *"For his outstanding contributions to database technology."*

---

## My Take

*[Placeholder — written by Nirmal, not AI]*

---

## The Code

[`concept.py`](./concept.py) — the pure idea in about 60 lines: a "set" is a ring of pointers (an owner and its members, linked in a circle), and a record can sit in two independent rings at once. That second part is the whole network-vs-tree distinction in one tiny script.

[`implementation.py`](./implementation.py) — a real CODASYL-style network database: a schema of record types and named set types, records wired together as circular doubly-linked rings, and the actual DML verbs (STORE, CONNECT, FIND FIRST/NEXT/PRIOR, FIND OWNER, DISCONNECT, RECONNECT, ERASE) that Bachman's Integrated Data Store and the 1969/1971 CODASYL standard defined.

```
deftype / defset        -> declare the schema (record types, set types)
store / connect         -> populate records, wire them into owner-coupled rings
find / first / next /
prior / owner           -> navigate the rings (no scanning, just pointer hops)
disconnect / erase      -> unwire and remove
```

What it supports:
- Arbitrary record types and set types, defined at runtime (not hardcoded to one schema)
- `MANDATORY` vs `OPTIONAL` set membership, and `AUTOMATIC` vs `MANUAL` insertion — real CODASYL concepts, enforced: you cannot bare-`DISCONNECT` a mandatory member, you have to `RECONNECT` it to a new owner in one step
- Full currency tracking (CODASYL's "current of set," "current of record type," "current of run unit") so `FIND NEXT` and `FIND OWNER` know where you are without you repeating a record id
- `CASCADE` erase (CODASYL's `ERASE ALL`) vs. a plain `ERASE` that refuses to delete an owner whose ring isn't empty
- A REPL, a `.ndb` script loader, a 14-case test suite, and a verbose mode that prints every pointer update as it happens

```bash
python3 concept.py                    # the core idea, plain
python3 implementation.py             # interactive REPL, empty schema
python3 implementation.py company.ndb # load and run the chapter's demo database
python3 implementation.py --test      # test suite (14 cases)
python3 implementation.py --verbose   # REPL that prints every pointer update
```

Example session (`python3 implementation.py company.ndb`, trimmed):

```
ndb> store EMPLOYEE name=Ada into DEPT_EMP owner=1
stored EMPLOYEE #3 {'name': 'Ada'}
ndb> store WORKS_ON hours=20 into EMP_WORKSON owner=3
stored WORKS_ON #8 {'hours': 20}
ndb> connect PROJ_WORKSON owner=6 member=8
connected #8 into PROJ_WORKSON owned by #6
...
ndb> first EMP_WORKSON owner=3
#8 WORKS_ON {'hours': 20}
ndb> owner PROJ_WORKSON
#6 PROJECT {'name': 'Compiler'}
ndb> next EMP_WORKSON
#9 WORKS_ON {'hours': 10}
ndb> owner PROJ_WORKSON
#7 PROJECT {'name': 'Billing'}
ndb> next EMP_WORKSON
(end of set)
```

Two pointer hops (`first` into Ada's `WORKS_ON` ring, `owner` to jump up to the project) found each answer. Nothing in that database was scanned.

---

## Full Worked Example

This walks the exact database `company.ndb` builds, with the exact record ids the engine assigns — copy these commands into the REPL and you'll see the same numbers.

### Setup: the schema

Four record types, three set types:

```
DEPARTMENT(name)        EMPLOYEE(name)        PROJECT(name)        WORKS_ON(hours)

DEPT_EMP:     owner=DEPARTMENT  member=EMPLOYEE   MANDATORY  AUTOMATIC
EMP_WORKSON:  owner=EMPLOYEE    member=WORKS_ON    OPTIONAL   AUTOMATIC
PROJ_WORKSON: owner=PROJECT     member=WORKS_ON    OPTIONAL   AUTOMATIC
```

`WORKS_ON` is a **junction record type**. This is the key design move, and it's worth sitting with: a set type gives a member exactly *one* owner. If employees worked on projects directly through a single `EMPLOYEE_PROJECT` set, each project could only have one employee (or each employee only one project) — a set type is strictly one-to-many. To get genuine many-to-many (many employees per project, many projects per employee), you add a small linking record — `WORKS_ON` — that is a member of *two* different one-to-many sets at once, one on each side. This is the direct ancestor of what a relational "join table" does with two foreign keys; CODASYL just made the record itself the join, physically wired in both directions.

### Building the database, step by step

```
store DEPARTMENT name=Engineering        -> #1
store DEPARTMENT name=Sales              -> #2
```
Both `DEPARTMENT` records are created as **owners** of empty `DEPT_EMP` rings: `#1.next = #1`, `#1.prior = #1` (a ring with zero members points to itself).

```
store EMPLOYEE name=Ada   into DEPT_EMP owner=1   -> #3
store EMPLOYEE name=Grace into DEPT_EMP owner=1   -> #4
store EMPLOYEE name=Bob   into DEPT_EMP owner=2   -> #5
```
`DEPT_EMP` is `AUTOMATIC`, so each `STORE` immediately `CONNECT`s the new employee into their department's ring, at the tail. After these three lines, the pointers look like:

```
#1 (Engineering)  ---next--> #3 (Ada) ---next--> #4 (Grace) ---next--> #1   (ring closes)
#1 (Engineering)  <--prior-- #4 (Grace) <--prior-- #3 (Ada) <--prior-- #1   (same ring, backwards)
#3.owner = #1     #4.owner = #1

#2 (Sales)        ---next--> #5 (Bob) ---next--> #2            (ring closes, one member)
#5.owner = #2
```

Walking `#1`'s ring (`ring DEPT_EMP owner=1`) gives exactly `#3 Ada -> #4 Grace`, confirmed by running it.

```
store PROJECT name=Compiler   -> #6
store PROJECT name=Billing    -> #7
```
Same deal: `#6` and `#7` start as owners of empty `PROJ_WORKSON` rings.

```
store WORKS_ON hours=20 into EMP_WORKSON owner=3   -> #8   (Ada, 20 hours)
connect PROJ_WORKSON owner=6 member=8              (now #8 is also in Compiler's ring)

store WORKS_ON hours=10 into EMP_WORKSON owner=3   -> #9   (Ada, 10 hours)
connect PROJ_WORKSON owner=7 member=9              (now #9 is also in Billing's ring)

store WORKS_ON hours=15 into EMP_WORKSON owner=4   -> #10  (Grace, 15 hours)
connect PROJ_WORKSON owner=6 member=10             (now #10 is also in Compiler's ring)
```

This is the moment that makes it a **network**, not a tree. Record `#8` is a member of two completely independent rings at the same time:

```
#8.pointers["EMP_WORKSON"]  = {owner: #3 (Ada)}
#8.pointers["PROJ_WORKSON"] = {owner: #6 (Compiler)}
```

A strict hierarchy (one parent per record, like IBM's IMS) cannot express this — `#8` would have to pick exactly one parent. CODASYL's answer is: a record can be a member of as many *different set types* as the schema defines, each with its own independent owner pointer. `#8` has two owners because it participates in two set types, not because any one set type gave it two owners.

### The happy path: "what projects does Ada work on?"

No scanning. Two pointer hops per answer, navigating `EMP_WORKSON` (Ada's ring of her `WORKS_ON` rows) and then jumping up via `PROJ_WORKSON` (that row's project):

```
1. first EMP_WORKSON owner=3     -> #8 WORKS_ON {hours: 20}     (first thing Ada works on)
2. owner PROJ_WORKSON            -> #6 PROJECT {name: Compiler} (jump up: whose project is this?)
3. next EMP_WORKSON               -> #9 WORKS_ON {hours: 10}     (next thing Ada works on)
4. owner PROJ_WORKSON            -> #7 PROJECT {name: Billing}  (jump up again)
5. next EMP_WORKSON               -> (end of set)                (ring closed: back to #3, Ada herself)
```

Answer: Ada works on **Compiler** and **Billing**. Step 5 is the ring closing — `#9`'s `next` pointer in `EMP_WORKSON` doesn't point to another `WORKS_ON` record, it points back to `#3` (Ada, the owner), and the engine recognizes "landed on the owner" as "end of set." That's the entire termination condition for the whole model: no counter, no length field, just "did I arrive back where I started."

### Edge case 1: disconnecting an optional member, and the ring has to be relinked

Before: Compiler's `PROJ_WORKSON` ring is `#8 -> #10 -> (back to #6)`.

```
disconnect PROJ_WORKSON member=10
```

internals: `DISCONNECT PROJ_WORKSON: member #10 removed, #8 relinked to #6`

`#10`'s neighbors in that ring were prior=`#8`, next=`#6` (the owner). Disconnecting `#10` means `#8`'s `next` must skip over `#10` straight to `#6`, and `#6`'s `prior` must skip back to `#8`. Afterward, `ring PROJ_WORKSON owner=6` returns just `[#8]` — `#10` itself is untouched in `EMP_WORKSON` (Grace still "owns" it there), it's only gone from `PROJ_WORKSON`. That's the point of per-set-type pointers: disconnecting from one relationship doesn't touch any other relationship the same record is in.

### Edge case 2: the failure case — you cannot bare-disconnect a MANDATORY member

```
disconnect DEPT_EMP member=3
```
```
error: DEPT_EMP membership is MANDATORY -- #3 can't be disconnected without a RECONNECT to a new owner
```

`DEPT_EMP` was declared `membership=MANDATORY`: an `EMPLOYEE` is not allowed to exist without belonging to some `DEPARTMENT`, not even for an instant. CODASYL's answer isn't "forbid moving employees between departments" — it's a single atomic verb, `RECONNECT`, that disconnects and reconnects as one step so the record is never, even momentarily, ownerless:

```
reconnect DEPT_EMP member=3 owner=2
```
```
reconnected #3 to DEPT_EMP owned by #2
```

Now `ring DEPT_EMP owner=1` (Engineering) returns just `[#4]` (Grace), and `ring DEPT_EMP owner=2` (Sales) returns `[#5, #3]` (Bob, then Ada). Ada moved departments with one call, and the `MANDATORY` guarantee was never violated.

---

## ELI5

A school used to have every teacher keep their own paper list of which kids were in their class. If a kid switched classes, someone had to tell every teacher, and sometimes they forgot, so the lists disagreed with each other. If you wanted to know "which classes does Sam take," you had to go ask every single teacher one by one.

Charles Bachman's idea: put one big chart on the wall, with yarn connecting each kid to each of their classes. Now you just follow the yarn from Sam straight to his classes, and from any class straight back to its kids. There's only one chart, so it can't disagree with itself, and you never have to go ask around the whole school.

---

## ELI10

In the early 1960s, a company's computer programs each kept their own private files. The payroll program had a file listing which department every employee was in. The scheduling program had its own, separate file saying the same thing. If an employee moved departments, someone had to remember to update both files by hand — and often didn't, so the two files quietly disagreed about where the same person worked. There was also no way to just "ask a question" about the data. Finding one employee meant a program reading through an entire file, one record at a time, from the beginning.

Charles Bachman was an engineer at General Electric — not a scientist, and notably the first Turing Award winner without a PhD. In 1964 he built something called Integrated Data Store (IDS) for GE's own computer, the GE 235. Instead of separate files per program, IDS kept one shared pool of records, and physically linked related records together with pointers, the way a scavenger hunt links clues: each one points you straight to the next. He called a single such relationship a "set" — one owner record (a department) and a ring of its members (that department's employees), wired together so finding "every employee here" meant following pointers, never scanning a file. By 1965, a lumber company, Weyerhaeuser, was running a production version of it.

Bachman's design became the heart of a 1969 industry standard from a group called CODASYL, and companies including Honeywell, Univac, and Cullinane built commercial databases on top of it that ran payroll, banking, and inventory systems through the 1970s and into the 1980s — years before most companies had ever heard of a "relational database." Bachman titled his 1973 Turing Award lecture "The Programmer as Navigator," because that's what it felt like to write one of these programs: instead of reading a tape start to finish like a passenger watching scenery go by, you steered yourself through a web of pre-wired relationships to the exact records you wanted, the way a ship's navigator charts a course rather than just drifting with the current.

---

## CS Graduate Level

### 1. The state of the art before IDS: files, redundancy, and no data independence

Pre-1964, "database" mostly meant application-specific files, each designed and maintained by whichever program used it. Two consequences followed directly from that design:

- **Redundancy and inconsistency.** The same real-world fact (an employee's department) lived in as many copies as there were programs that cared about it, and nothing enforced agreement between copies.
- **No data independence.** A program's logic was written against the physical layout of its file — field offsets, record ordering. Changing the file's layout meant rewriting every program that touched it, because there was no layer between "what the data means" and "where the bytes are."

Even once hierarchical systems appeared (IBM's IMS, 1966, two years *after* IDS — IMS is usually taught as IDS's hierarchical rival, even though it postdates it) the fix was only partial: a hierarchical model still forces every record to have exactly one parent. Real-world relationships are routinely many-to-many (an employee works on several projects; a project has several employees; a part is used in several products), and a strict tree cannot represent that without duplicating records.

### 2. What was technically new: the set as a physical, named relationship

IDS's core unit is the **set**: a named one-to-many relationship between an **owner** record type and a **member** record type, physically realized as a circular, doubly-linked ring of pointers — owner → first member → ... → last member → back to owner, and the reverse direction too. Two things follow from making this physical rather than computed:

- **Navigation is O(1) per hop.** Finding "the next member" or "this member's owner" is a single pointer dereference, regardless of how many records exist elsewhere in the database. Compare a file scan, which is O(n) in the size of the file being searched.
- **A record can belong to several independent sets at once**, because each set type gives it its own, separate pair of pointers. That's the formal distinction between the **network model** (CODASYL/IDS) and the **hierarchical model** (IMS): a hierarchy allows one owner per record, period; a network allows one owner *per set type*, and a schema can declare as many set types touching a record as it needs. This chapter's `WORKS_ON` record (`#8` in the worked example above) having both an `EMPLOYEE` owner and a `PROJECT` owner simultaneously is that distinction made concrete.
- **Data definition split from application logic.** IDS separated the **schema** (the full logical structure: every record type and set type in the database) from each program's **subschema** (the subset of that structure one application actually uses). That split is an early, concrete version of what came to be called *data independence* — a program written against a subschema doesn't need to know about parts of the schema it never touches, and in principle the physical storage underneath can change without every subschema-holder noticing.

### 3. The CODASYL DBTG standard (1969 preliminary, 1971 final report)

Bachman's IDS design was generalized into an industry standard by CODASYL's Data Base Task Group, with Bachman an active member. The standard formalized:

- **Record types and set types** as schema-level declarations (this chapter's `deftype`/`defset`).
- **Membership class**: `MANDATORY` (a member can never be disconnected from its set without immediately being reconnected to another owner of the same type — enforced in `implementation.py`'s `_disconnect`) vs. `OPTIONAL` (a member may be temporarily ownerless).
- **Set order and insertion mode**: `AUTOMATIC` (a record is wired into its owning set the instant it's `STORE`d) vs. `MANUAL` (the application must `CONNECT` it explicitly, possibly much later).
- **A navigational DML**: `FIND`, `STORE`, `MODIFY`, `ERASE`, `CONNECT`, `DISCONNECT` — this chapter's commands are close to literal translations of those verbs — plus **currency indicators**: the "current of run-unit," "current of record type," and "current of set," which is exactly what lets `FIND NEXT` work without the program repeating a record id every time. `implementation.py`'s `current_of_set` dict is doing precisely this job.

The standard became the basis for commercial systems that dominated enterprise computing through the 1970s: IDMS (Cullinane, later Computer Associates), IDS/2 (Honeywell), DMS 1100 (Univac), DBMS-10/20 (DEC). Network databases ran more production workloads than relational ones for roughly a decade and a half after Codd's 1970 paper.

### 4. The network model vs. the relational model — the actual argument, not a caricature

Codd's 1970 relational model and Bachman's network model are contemporaries answering the same problem differently, and the contrast is the clearest way to see what each one is trading away:

- **The network model's query plan is the schema.** Once a set type exists, walking it is O(1) per hop — but only along relationships the schema anticipated. Need to ask a question the schema didn't wire a set for? There is no equivalent of a relational join across two previously-unrelated record types; you either add a new set type (a schema change) or fall back to scanning. Query performance is baked into the physical design up front.
- **The relational model trades that speed for generality.** Tables have no built-in pointers between them; any two tables can be joined on any matching columns, at query time, because the relational algebra defines what a join *means* independent of physical storage. That's strictly more flexible for ad hoc questions, at the cost of the join having to actually be computed (and, critically, needing a query *optimizer* to decide how, and needing separate indexes for it to be fast at all) rather than being a pointer you already have in hand.
- **This is also Codd's actual, published critique of the network/CODASYL style**: it exposes physical structure (specific sets, specific navigation order) to the application programmer, so changing the schema's relationships risks breaking code that navigated the old ones — a weaker form of data independence than Codd wanted, even though IDS already had *some* data independence (the subschema layer above). Codd wanted the application to describe *what* it wants (`SELECT`), not *how* to walk there (`FIND FIRST ... FIND NEXT ... FIND OWNER ...`).

Both halves of that tradeoff are still alive today — see §6.

### 5. Bachman diagrams → entity-relationship diagrams

Bachman's own box-and-arrow notation for record types and sets (a box per record type, a labeled arrow per set type, pointing from owner to member) is the direct, acknowledged ancestor of Peter Chen's 1976 **entity-relationship (ER) diagram**, which replaced "owner/member" with the more general "entity/relationship" vocabulary and added cardinality notation. If you have ever drawn boxes connected by arrows to design a database schema, or looked at a foreign-key diagram in a modern ER modeling tool, you are looking at a direct descendant of a notation Bachman invented to describe `defset` statements.

### 6. What's still alive today

- **Foreign keys *are* a flattened, non-materialized version of a Bachman set.** A `department_id` column on an `employees` table encodes exactly the same fact a `DEPT_EMP` set encodes (which department owns which employees) — the difference is that the network model keeps a maintained, physical pointer chain for it, and SQL recomputes the relationship at query time via a join. An index on a foreign key column is, functionally, a way of buying back some of what a physical set ring gave you for free.
- **Graph databases are CODASYL's return, almost unchanged in spirit.** Systems like Neo4j explicitly reject "compute the join every time" in favor of "store the relationship as a traversable edge and walk it" — which is precisely Bachman's pitch from 1964. The marketing language is different ("property graph" instead of "owner-coupled set"), but `MATCH (e:Employee)-[:WORKS_ON]->(p:Project)` is a `FIND` traversal over a pre-wired relationship, the same primitive this chapter's `implementation.py` implements directly.
- **ORMs' lazy-loaded relationships are navigational DML with better syntax.** `employee.department` or `department.employees` in a modern ORM is, underneath, "find owner within this set" or "find first/next within this set" — the object-relational mapping layer exists largely to give programmers back the navigate-a-relationship ergonomics that SQL's join syntax took away, on top of a relational store.
- **Data independence, formalized.** Bachman's schema/subschema split was a direct input into the **ANSI/SPARC three-schema architecture** (1975): conceptual (the full logical schema), external (per-application views, i.e. subschemas), and internal (physical storage) — the layering every modern database system (views, ORMs, physical storage engines) still follows.

---

## Papers and Citations

| Paper | Venue | Year |
|---|---|---|
| [The Programmer as Navigator](https://doi.org/10.1145/355611.362534) *(Turing Award lecture)* | Communications of the ACM, Vol. 16, No. 11 | 1973 |
| Integrated Data Store | General Electric Computer Department, internal report | 1964 |
| [CODASYL Data Base Task Group Report](https://dl.acm.org/doi/10.1145/1500110.1500117) | ACM (New York) | 1971 |
| [Data Structure Diagrams](https://doi.org/10.1145/1017466.1017467) | ACM SIGMIS Database, Vol. 1, No. 2 | 1969 |
| [A General Model for Large Shared Data Banks](https://doi.org/10.1145/362384.362685) *(E. F. Codd — the relational model, same era, the model the chapter's §4 contrasts against)* | Communications of the ACM | 1970 |
| [The Entity-Relationship Model](https://doi.org/10.1145/320434.320440) *(Peter Chen — the diagram notation descended from Bachman's)* | ACM Transactions on Database Systems | 1976 |

---

*Previous: [Week 07 — Edsger W. Dijkstra (1972)](../07-edsger-dijkstra-1972/)*
