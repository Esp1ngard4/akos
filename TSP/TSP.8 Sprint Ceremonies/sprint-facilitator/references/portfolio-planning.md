# Planning a portfolio

Read this when a ceremony covers a portfolio: more than one project, planned in
one sitting. The portfolio, its members and their marks are the Project
Register's (`project-portfolio-manager`, *Portfolios*); the commitment for each
project planned here is the ordinary planning in `SKILL.md`, unchanged. This
file adds what only the portfolio can see: the projects that plan themselves
or are watched, the one availability each person has across all of them, and
the goals counted once.

`<sr>` below is `scripts/sprint_record.py`, `<pf>` is
`project-portfolio-manager`'s `scripts/portfolio.py`, and `<name>` stands for
the portfolio's name.

## The three marks

| Mark | The portfolio commits | Its record | Its team |
|---|---|---|---|
| planned here | its work, in the portfolio's record | the portfolio's | can read the portfolio |
| plans itself | nothing | its own, in `<PrjMgm>/Sprints/` | plans it, here (case C) or in its own sitting |
| watched | nothing | its team's, read where it can be | plans it elsewhere |

A member from another install, or one handed over, is always watched.

## Before the commitment

1. **Check the portfolio:** `python <pf> check <name> --sprint <this sprint>`. Each error is settled before planning: a project planned here in two portfolios, someone on a planned project's team without access (give access, or mark it `plans itself`), a calendar that disagrees, a mark changed without a reason, a handed-over project still planned here. A member not read is said out loud with its reason; its hours are unknown, never guessed.
2. **Read the others.** For each member that plans itself or is watched, read its record for this sprint: its hours by person, its goals, and any key deliverable a planned-here project depends on. A project that hasn't planned yet is named, and its share is left unknown.
3. **Set each person's availability**: one figure per person for the sprint, across every project, in *Capacity by person* (or the capacity line, for one person). The hours other records commit to that person come out of it first.
4. **Rank every member, watched ones included:** `python <sr> rank --portfolio <name> --sprint <this sprint>`. They compete for the same hours and attention. The scores are the portfolio review's (`prj.py review`); the user decides the order. The rank then:
   - sets the planned-here projects' shares, written in *Capacity by project*;
   - is checked against the hours the others take. A member raised by `rank` (ranks below a planned-here one but takes more hours) is a conversation with its team, or a decision about the involvement, recorded as a Decision in the RAID of the project that made it. Never an edit to their WBS.
5. **Choose the goals** at the levels the portfolio keeps (`Goal levels`): the portfolio's, each project's, or both. A goal of a project that plans itself is raised by reference (`Raised from P.12 S27.Q1.2 G1`), and nothing in this record serves it.

## The commitment

Each project planned here goes through planning's steps in `SKILL.md`, unchanged, into the portfolio's record: `python <sr> plan - "<label>" --portfolio <name>`.

**Case C: a project that plans itself, planned in this sitting.** That part of the sitting is the project's own: its record, its format, its tools.

```bash
python <sr> plan-member - "<label>" --portfolio <name> --member P.12
```

It writes the project's record in its own `Sprints/`, with the project's own copy of this tool when it has one and its location is trusted (otherwise refused, and its team writes it), and adds the record to the portfolio's *Records pointed to*. Fill it as its team would; its WBS rows are written through its own tools, and the portfolio's copy refuses to write them (`wbs-manager`). **A write its own tools can't make here is held, not made:**

```bash
python <sr> hold - "<label>" --portfolio <name> --member P.12 --write "wbs.py set ... --status Done"
```

It goes in the portfolio's record under *Noticed*, routed to the project's own tools; mark it *Landed* once they have made it. Then return to the portfolio's record.

## After the commitment

- **People:** `python <sr> goals --portfolio <name>` raises anyone allocated over their availability; time not allocated is said, not spread.
- **Goals counted once:** no committed item serves a raised goal.
- **Dependencies across projects:** a planned-here row waiting on another member's deliverable names it in its notes, and the dependency is in the RAID of the project that waits.

## The other ceremonies

- **Grooming** walks the planned-here members; the others groom their own.
- **The close-out** decides each record on its own: the portfolio's, and each record pointed to, by its own team or through its own tools.
- **The retro** is held per record. Anything it notices about a watched project goes to that project's RAID or to its manager, never into its registers from here.
- **The pre-check** reads the watched members and those that plan themselves too: their records, and the deliverables planned-here work depends on.
- **The portfolio review** (`prj.py review`) ranks every member of every portfolio, handed-over projects and other installs' projects included, each scored on what it is worth to you (a reference from another install carries its own urgency and importance).
