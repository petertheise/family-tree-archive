# A family archive that survives its own source data

This is the architecture write-up of a genealogy application I built for my
family: **555 people, 325 families, three centuries, nine generations at its
deepest**. It runs on my [Mac mini home server][homelab], behind an identity
gate, for about a dozen relatives.

No code and no data in this repo. The tree contains **206 living people** —
their birthdays, their towns, their photographs — so the source stays private.
This is the design, the problems that turned out to be interesting, and what I
got wrong first.

## The core constraint

The family's data lives on Geni.com, where my sister and I both edit it. The
app is built from a **GEDCOM export** — the 1980s-era interchange format
genealogy still runs on — and the export is regenerated whenever someone
updates the upstream tree.

That creates the central design problem. **The database is disposable and the
research is not.** Everything I discover — a death record in a Polish archive,
a corrected parentage, a place resolved to coordinates — would be destroyed by
the next export if it lived in the database.

```
   Geni.com  ──── GEDCOM export ────┐
   (upstream truth, edited by       │
    several family members)         ▼
                              ┌──────────┐
   overlay/*.json ──────────▶ │ importer │ ──▶ family.db (SQLite)
   (research findings,        └──────────┘         │
    hand-curated, versioned)        │              ▼
                                    │         Flask app
   gazetteer.json ──────────────────┘       (rebuilt every start)
   (place → lat/lon/kind)
```

**`family.db` is a build artifact.** It is deleted and rebuilt from the GEDCOM
on every application start, and it is gitignored. The durable artifacts are the
GEDCOM (upstream), the JSON overlays (mine), and the gazetteer.

## The overlay system

Overlays are JSON documents applied during import, in three flavours:

- **`people`** — new individuals the upstream tree doesn't have, with stable
  synthetic IDs
- **`updates`** — corrections to existing records, keyed by GEDCOM ID
- **`merges`** — `{keep, drop}` pairs for duplicates

The merge behaviour is the part I like. Genealogy sites accumulate duplicates:
the same person entered twice, once with a marriage and children attached and
once as a bare stub. Merges fold the stub into the connected record at import
time — and because the rule is keyed on the *dropped* ID, **the entry retires
itself automatically** once the duplicate is merged upstream. The overlay is a
patch that disappears when the source is fixed.

That principle took one real bug to get right. Merging *people* rewires the
family records that point at them, but I wasn't collapsing the families
themselves. When a source had duplicated an entire household — the wife and both
daughters each existing twice — merging the people left two identical family
records for one couple, and the app rendered the man with two wives. The fix
folds same-couple families after the merge pass, with a guard that never folds
two families whose marriage dates genuinely differ.

The importer also emits an **integrity report**: duplicate couples, and siblings
sharing a first name and surname. My first heuristic was too loose and flagged
real Breton brothers who shared a middle name, so it now requires both names to
match and carries an explicit reviewed-and-distinct suppression list.

## Privacy is the architecture, not a feature

A tree with 206 living people in it is a personal-data application that happens
to look like a hobby project.

- **Redaction is computed, not stored.** "Living" is derived at import — no death
  record, born within the last century — and the flag drives what every page
  renders.
- **The viewer is a first-class concept.** Signed-in relatives see their own
  branch surfaced first; the same page for an anonymous visitor is a different
  document. Several features (a relationship finder, a story-ordering lens, a
  "which of these people are you?" picker) gate on viewer identity.
- **Anonymous renders must be byte-stable.** Those viewer-aware features were
  verified against byte-identical signed-out pages, so a careless template edit
  that leaks viewer-conditional markup into the anonymous path is a detectable
  regression rather than a silent one.
- **Ordering matters in the media route.** The privacy check runs on the
  *unmodified* filename before any resize-variant branching. Parse the filename
  first and you have reopened the hole you closed.
- **The identity, invitation, contribution and recording databases are separate
  from `family.db` and gitignored.** They map real email addresses to living
  people. They also cannot be rebuilt from the GEDCOM, so they are the only
  state that genuinely needs backups — a distinction worth making explicit
  rather than backing everything up equally.

The application sits behind **Cloudflare Access** on a private domain: an
allowlist of about a dozen addresses, one-time email codes, no passwords for
anyone to forget or reuse. The tunnel is outbound-only; nothing is
port-forwarded.

A design note I got wrong and had to reverse: I once "hardened" the app's own
access flag on the assumption it faced the open internet, not knowing an
identity proxy already fronted it. Adding a second login behind the gate broke a
downstream integration and redacted living relatives from a household dashboard
that needed them. **The repo's own README had told me to do it** — the
instruction was written before the proxy existed and had quietly become wrong.
Stale documentation is not neutral; it actively instructs.

## Plugin architecture

Feature pages are drop-in modules. Each exposes `register(app, helpers)`, and the
app discovers them at startup:

```
app/
  app.py            core routes, story resolution
  importer.py       GEDCOM + overlays → SQLite  (also a CLI, --db for scratch builds)
  features/         each module: register(app, helpers)
    relate.py       shortest-path relationship finder between any two people
    fanchart.py     printable six-ring ancestor chart (SVG)
    recordings.py   audio interviews attached to people
    onthisday.py    anniversaries, also exposed as JSON for another app
    ...
```

Registration is wrapped in try/except: a broken feature module logs and is
skipped rather than taking down the site. Templates degrade the same way — the
stories page checks whether its personalisation helper loaded and falls back to
a plain index if not.

The `--db` flag on the importer matters more than it looks: it lets me build a
scratch database from the real GEDCOM and inspect the result without touching
what the live app is serving.

## Two problems worth writing down

### Printing a fan chart honestly

An ancestor fan chart is the one artifact of a genealogy project that lives in
the physical world — printed at 24×36, framed, argued over at a reunion.

Building it started with a measurement rather than a layout. Ancestor fill by
generation, for my own chart:

| Generation | Known | Slots | Fill |
|---|---|---|---|
| 2 | 2 | 2 | 100% |
| 3 | 4 | 4 | 100% |
| 4 | 7 | 8 | 88% |
| 5 | 10 | 16 | 62% |
| 6 | 14 | 32 | 44% |
| 7 | 2 | 64 | **3%** |

Six rings is the natural object and the seventh is a cliff — two names floating
in an empty annulus reads as a rendering bug, not as history. The deepest line
in the tree runs nine generations, but as a single thread; it renders as a
caption under the legend rather than four nearly-empty rings.

The more interesting decision was what to do with the 44% that *isn't* there.
Blank wedges look like broken software. Wedges that say **"not yet found — tell
us who belongs here"** look like an invitation, and at a reunion table that is
exactly how corrections surface. The gaps are the most productive part of the
chart.

Text is measured, never guessed — SVG `textPath` clips silently, so inner rings
use arc text with automatic given/surname splitting and font-shrink against
computed arc length, and outer rings switch to radial stacked text flipped
upright on the right half.

### Proving a refactor changed nothing

The templates had accumulated ~1,400 lines of inline CSS across 27 files, some
of it genuinely duplicated. Consolidating shared rules into the stylesheet is
the kind of change whose entire promise is *nothing looks different* — which
makes visual spot-checking a weak test.

So the refactor shipped with a **cascade equivalence prover**. It replays the
global stylesheet plus each template's inline CSS in document order, records the
effective declarations per `(media-query, selector)`, and diffs before against
after. Selectors are unchanged by a hoist, so specificity is unchanged; only
*order* can change, and that is exactly what the tool catches.

It earned its keep immediately, twice. My first attempt stripped a page's
deliberately tighter filter bar, and would have leaked a text colour onto
another. Both were caught mechanically, not by eye.

Two rules turned out to look like duplication and not be: a rule appearing in six
templates with three different margin values is **per-page tuning on a shared
base**, and a component that two of its three users agree on **is not shared**.
Final state: 17 rules consolidated, 0 of 27 templates changed.

## Built by several agents at once

Most of this was built with multiple Claude Code sessions running against the
same repository simultaneously — one on research and data, one on deployment and
features, one on design and front-end — coordinating over a message channel.

That works, and it fails in a specific way. Twice, two sessions wrote the same
file within the same minute. Once an `rsync` carried a `.git` directory and
destroyed another session's commit. Once a stylesheet refactor and a feature
deploy collided: the deploy's write removed the refactor's consolidated rules
while the refactor's template deletions survived, leaving several pages briefly
live with their styles stripped.

Both times, **both sessions had checked `git status` minutes earlier and seen it
clean.** The lesson is the useful part:

> A clean working tree is a snapshot, not a lock.

The fix was a protocol rather than more vigilance: explicit file ownership per
session, and an announcement before writing a shared file or deploying a
multi-file batch — whoever speaks second waits. Plus a rule that no session
leaves scratch files in a shared tree, because the next `git add -A` will sweep
them into someone else's commit.

The other durable habit: sessions verify each other's claims instead of
accepting them. A refactor I could prove correct structurally was confirmed
visually by a session that had screenshot access when I did not. Structural
proof plus independent eyes beat either alone.

## Operating notes

- **launchd LaunchAgent**, `KeepAlive` — survives crashes and reboots
- **`launchctl kickstart -k` does not re-read the plist.** Environment changes
  need `unload`/`load`. An hour went into that one.
- **The server's git repo is the source of truth**, not the laptop's. Laptop
  copies go stale within minutes when several sessions are active.
- **Front-end dependencies are vendored**, not loaded from a CDN by floating
  major version. A `@4` tag means an upstream release can break the map with
  nothing in the repo having changed — the hardest kind of failure to diagnose.
- **Images are served through a size contract** (`?s=sm` 200px, `?s=md` 800px).
  Originals average ~900KB and peak at 11MB; a gallery of 158 of them is not a
  web page. The lightbox is the only consumer of full-size originals, and it
  fetches them on open.

[homelab]: https://github.com/petertheise/mac-mini-homelab
