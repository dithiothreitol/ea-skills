# NOTICE — bundled typefaces

Three typefaces are bundled here as `woff2` subsets (`latin` and `latin-ext`; the
Polish diacritics live in `latin-ext`). They were taken from the `next/font` build
cache of the ArchXS site, which fetches them from Google Fonts, so they are the
upstream releases unmodified apart from subsetting.

| Family | Copyright | Licence | Copy | Upstream |
|---|---|---|---|---|
| Fraunces | Copyright 2018 The Fraunces Project Authors | SIL Open Font License 1.1 | [`OFL-Fraunces.txt`](OFL-Fraunces.txt) | <https://github.com/undercasetype/Fraunces> |
| Inter | Copyright 2020 The Inter Project Authors | SIL Open Font License 1.1 | [`OFL-Inter.txt`](OFL-Inter.txt) | <https://github.com/rsms/inter> |
| IBM Plex Mono | Copyright © 2017 IBM Corp. with Reserved Font Name "Plex" | SIL Open Font License 1.1 | [`OFL-IBM-Plex-Mono.txt`](OFL-IBM-Plex-Mono.txt) | <https://github.com/IBM/plex> |

OFL 1.1 permits bundling and redistribution, including inside a commercial or
differently licensed work. It is **not** covered by this repository's MIT licence;
see [`NOTICE.md`](../../../NOTICE.md) at the root. The full SIL OFL 1.1 licence texts
accompany the bundled font files in the `OFL-*.txt` files listed above.

Nothing in `easkills/` reads these files. They exist only so that
[`render.mjs`](../render.mjs) produces the same slides offline as online.
