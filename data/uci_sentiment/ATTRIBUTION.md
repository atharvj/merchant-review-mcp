# Dataset attribution and provenance

Kotzias, D. (2015). **Sentiment Labelled Sentences** [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C57604.

Creator: **Dimitrios Kotzias**. Repository donation date: May 29, 2015.

Dataset: https://archive.ics.uci.edu/dataset/331/sentiment%2Blabelled%2Bsentences

License: **Creative Commons Attribution 4.0 International (CC BY 4.0)**:
https://creativecommons.org/licenses/by/4.0/
Legal code: https://creativecommons.org/licenses/by/4.0/legalcode.en

The official UCI dataset page explicitly lists CC BY 4.0. This was checked on October 24, 2026; an unchanged response is retained as `uci-dataset-page.html`, with its SHA-256 in `provenance.json`. The license permits sharing and adaptation with attribution, a license link and an indication of changes. No endorsement by the creator, UCI, Yelp or Creative Commons is implied. The repository license is the basis for this historical dataset experiment; it is not permission to collect current Yelp pages. CC BY provides no warranties and other rights may still apply.

Associated paper (requested by the upstream README): **Dimitrios Kotzias, Misha Denil, Nando de Freitas, Padhraic Smyth (2015). From Group to Individual Labels Using Deep Features. KDD 2015.**

The upstream README, retained unchanged in `upstream-readme.txt`, identifies Yelp Dataset Challenge as the restaurant-review source. UCI describes the Yelp portion as 1,000 positive/negative review sentences selected from larger reviews. This project uses only `yelp_labelled.txt`; it does not use the IMDb or Amazon portions. These are historical excerpts supplied by UCI, not independently verified original reviews. They contain no reliable restaurant identities, reviewer names, review dates or star ratings. Never attribute them to Caffe Paradiso or to one merchant.

Official download (HTTP 200, October 24, 2026):
https://archive.ics.uci.edu/static/public/331/sentiment%2Blabelled%2Bsentences.zip

Pinned SHA-256 digests:

| File | Bytes | SHA-256 |
| --- | ---: | --- |
| Official ZIP | 84188 | `afc26626d710899948693e1a61405dce197f57ffa719fa1130d346b4cc095343` |
| `yelp_labelled.txt` | 61320 | `c76468b7b5c6e56a0804d728345c5f84aa2142ddb214420f61cc9cfd4c00d2ea` |
| `upstream-readme.txt` | 1070 | `736c26aa54e3614459e50314ece0698051f0923d108ed53938dcb1aa0483bfd4` |

Changes: source sentences and README are unchanged. We select 30 sentences without using their sentiment labels, add stable IDs tied to the original one-based line numbers, split them across six HTML pages, and add formatting and this attribution. Individual ground-truth labels are removed from the browser fixtures and stored separately for local scoring. The subset/layout are not original Yelp page screenshots.

Reproduce download and derived files: `../../.venv/bin/python ../../prepare_sentiment_fixture.py --download` from this directory, or use the project-root command in `SENTIMENT_EVALUATION.md`. A changed upstream checksum stops preparation rather than silently changing the benchmark.
