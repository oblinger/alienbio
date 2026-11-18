---
description: "the published mkdocs tree: architecture, the user guide, class pages and the generated API reference"
---

| -[ABIO Docs](ABIO%20Docs.md)- | : doc — the published mkdocs tree: architecture, the user guide, class pages and the generated API reference<br>→ [ABIO](ABIO.md) → [ABIO Docs](ABIO%20Docs.md)                                                                                                                                                                                                                                                                                       |
| ----------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Architecture                  | [Overview](ABIO%20Architecture/ABIO%20Architecture%20Docs.md),  [biology](ABIO%20Architecture/ABIO%20biology.md),  [infra](ABIO%20Architecture/ABIO%20infra.md),  [Suite Construction](ABIO%20Architecture/ABIO%20Suite%20Construction.md),  [Suite Runtime](ABIO%20Architecture/ABIO%20Suite%20Runtime.md),  [Scenario Generator PRD](ABIO%20Architecture/ABIO%20PRD%20Docs.md),                                                                     |
| Guide                         | [Overview](ABIO%20Guides/ABIO%20Alienbio%20User%20Guide.md),  [Expr Spec](ABIO%20Guides/ABIO%20Expr%20Spec.md),  [Expr Python API](ABIO%20Guides/ABIO%20Expr%20Python%20API.md),  [Testing](ABIO%20Guides/ABIO%20Testing%20Guide.md),                                                                                                                                                                                                                 |
| Reference                     | [API Reference](ABIO%20Ref/ABIO%20API/ABIO%20API.md),  [Protocols](ABIO%20Ref/ABIO%20Protocols.md),  [Modules](ABIO%20Ref/ABIO%20Modules.md),  [Commands](ABIO%20Ref/ABIO%20Commands.md),  [Vocabulary](ABIO%20Ref/ABIO%20Alien%20Vocabulary.md),  [Naming](ABIO%20Ref/ABIO%20Naming%20Conventions.md),  [Data](ABIO%20Ref/ABIO%20Data.md),  [Factory Pegboard](ABIO%20Ref/ABIO%20Factory%20Pegboard%20API.md),  [Notes](ABIO%20Ref/ABIO%20Notes.md), |
| Demos                         | [Gallery](ABIO%20Demos/ABIO%20Demo%20Gallery.md),                                                                                                                                                                                                                                                                                                                                                                                                     |
| .                             |                                                                                                                                                                                                                                                                                                                                                                                                                                                       |

# ABIO Docs — Documentation
The published documentation tree for Alien Biology: architecture and design, the usage guide, and the generated module reference.

## Architecture & design

- **[[ABIO Architecture Docs|Architecture]]** — the system's design and operation, and the index this tree hangs from.
- **[[ABIO biology|biology]]** — molecules, reactions, chemistry, compartments, and the simulators over them.
- **[[ABIO infra|infra]]** — entity base classes, serialization, data management, configuration.
- **[[ABIO Suite Construction|Suite Construction]]** — how a suite spec becomes a battery of auto-graded tasks over verified worlds.
- **[[ABIO Suite Runtime|Suite Runtime]]** — the layer that runs an agent against those tasks: turn loop, brief, record, sweep.
- **[[ABIO PRD Docs|Scenario Generator PRD]]** — the world-generation layer Suite Construction sits on.

This tree is mirrored with the `alienbio` repository `docs/` (same paths on both sides).

## Guide
- **[[ABIO Alienbio User Guide|Overview]]** — usage tutorials.
- **[[ABIO Expr Spec]]** — the Expr language by example.
- **[[ABIO Expr Python API]]** — the Python-side surface.

## Reference
- **[API Reference](ABIO%20Ref/ABIO%20API/ABIO%20API.md)** — generated Python reference (bio, infra, protocols, spec_lang, cli, suite, expr).
- **[[ABIO Protocols]]** — alphabetical index of classes · **[[ABIO Modules]]** — of modules · **[[ABIO Commands]]** — CLI and Python commands.
- **[[ABIO Alien Vocabulary|Alien Vocabulary]]** · **[[ABIO Naming Conventions|Naming]]** · **[[ABIO Data|Data]]** · **[[ABIO Factory Pegboard API|Factory Pegboard]]** · **[[ABIO Notes|Notes]]**.
