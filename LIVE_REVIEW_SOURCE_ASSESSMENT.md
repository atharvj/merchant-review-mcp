# Live review-source assessment — 2026-10-24

## Recommendation

Do not add Restaurantji or another live review hostname yet. No clearly authorized
live review page for **Caffe Paradiso, 801 S Lincoln Ave, Urbana, Illinois** was
established among the sources checked. This is a permission-evidence gap, not a
claim that all access is categorically prohibited.

Assumed experiment: one private educational browser visit, at most three PNG
screenshots, local storage, and transmission to ChatGPT Work for visual reading.
No bulk harvesting, public redistribution, sentiment scoring, or model training
is proposed. Permission should cover this specific use and any retention limits.
Published customer reviews are not independently authenticated by this project.

## Existing project remains functional

No Python server, tests, fixture, dependency, environment, or allowed-host setting
was modified. The existing server remains on port 8000. SDK versions inspected:
MCP 2.3.0, Playwright 1.64.1, Pillow 13.0.0.

All 26 regression test methods passed: risk/schema (1), PNG/metadata (8), review
capture (10), access/redirect checks (4), and scoped ngrok fixture checks (3).
The existing permitted Books to Scrape page/image capture also passed. Tests used
our controlled fixture and the already-permitted automation sandbox, not a live
third-party customer-review capture.

The default browser permit list still excludes Restaurantji. The ngrok warning
header still applies only to our exact authorized synthetic fixture URL.

## Source comparison and exact evidence URLs

| Source | Review availability and permission evidence | Technical feasibility and decision |
| --- | --- | --- |
| [Restaurantji target page](https://www.restaurantji.com/il/urbana/caffe-paradiso-/) | Lists the exact address, a review section, and published customer comments. [robots.txt](https://www.restaurantji.com/robots.txt) was fetched directly with HTTP 200. Its `User-agent: *` group specifies `Crawl-delay: 1`, blocks gallery paths and `*.json`, and does not disallow the candidate page. I found no affirmative permission for the proposed screenshot/storage/AI-sharing use in the linked [privacy policy](https://www.restaurantji.com/privacy-policy.php). No public terms link was found in the page/footer; guessed `/terms/` and `/terms-of-service/` returned 404. | Raw HTML was readable in the policy check; this does not prove Chromium feasibility. Its heading is **Caffe Paradiso Reviews**, which the current review-label pattern does **not** match. Images reference `cdn6.localdatacdn.com`; other resource hosts are not inventoried. The tool does not implement robots-based crawl-delay scheduling. **Hold pending written permission and a scoped technical experiment.** |
| [Tripadvisor target listing](https://www.tripadvisor.com/Restaurant_Review-g36806-d546888-Reviews-Cafe_Paradiso-Urbana_Champaign_Urbana_Illinois.html) | A listing for this address is indexed. The [current terms](https://tripadvisor.mediaroom.com/us-terms-of-use), Prohibited Activities (ii), (iii), and (x), restrict automated/AI collection without express written permission and prohibit bypassing access measures. | The direct page fetch did not succeed in this research environment; no Playwright test was attempted. **Not an authorized replacement under the present evidence.** |
| Yelp consumer website / [current terms](https://terms.yelp.com/tos/en_us/) | Section 7.B.10 restricts automated access/retrieval/copying except as Yelp expressly permits. Public review visibility is not sufficient evidence for this use. | No Yelp screenshot experiment was attempted. The official dataset pages returned access errors here, so their current dataset license/target coverage was not established. **Do not scrape or assume a dataset mirror grants permission.** |
| [Real Coffee Club indexed target page](https://realcoffeeclub.com/place/illinois/urbana/caffe-paradiso) | Search indexing shows review-like material, but no explicit access/reuse permission was established. A current request to `https://realcoffeeclub.com/robots.txt` redirected to `https://ebisu-commerce.com/`; the target page could not be freshly retrieved. | Cached material does not establish current availability, provenance, or authorization. **Rejected as an evidence-backed test source.** |
| [Google Business Profile reviews API](https://developers.google.com/my-business/reference/rest/v4/accounts.locations.reviews/list) | An official programmatic review route; [pricing](https://developers.google.com/my-business/content/pricing) says registered users are not charged. However, the [FAQ](https://developers.google.com/my-business/content/faq) requires API approval and access to the particular profile. [Policies](https://developers.google.com/my-business/content/policies) restrict use to authorized listing management/reporting, and restrict storage/aggregation. | **Conditional, not a public-review scraping route.** Owner authorization alone is not enough to approve an unrelated merchant-risk use. The intended use must fit Google's policies. It requires an API adapter/OAuth, not the existing Playwright tool unchanged. |
| [UCI Sentiment Labelled Sentences](https://archive.ics.uci.edu/dataset/331/sentiment%2Blabelled%2Bsentences) | The official repository distributes restaurant-review excerpts in `yelp_labelled.txt` and explicitly labels the dataset **CC BY 4.0**, with attribution required. It documents a programmatic download interface. This is a licensed data distribution, not permission to scrape Yelp. | **Free fallback for real review-text handling**, using the distributed data with its attribution. It does not identify Caffe Paradiso or preserve merchant identities, and its samples are sentiment-selected, so it cannot establish this merchant's reviews or reputation. Ignore the labels; no scoring is needed. |

### Restaurantji robots and page metadata

Current robots snapshot: [diagnostics/restaurantji-robots-2026-10-24.txt](diagnostics/restaurantji-robots-2026-10-24.txt).
SHA-256 of the HTTP response bytes:
`45930d02f266f1cec9fc521aa141e6798ffd02181ccf4bf7cdbbfb550ca746fa`.

The policy-research request to the candidate returned HTTP 200, no `X-Robots-Tag`,
and no robots/googlebot meta tag. These facts are neither an automation license
nor permission to copy reviews. Some named-bot groups separately disallow
`*/comments/`; those are not the rules for our browser. Do not impersonate a named
bot to obtain different treatment.

The all-reviews link and any JSON endpoints were not collected. No review text
was saved as a dataset and no customer-review screenshots were captured.

## Exact next steps

1. If this exact merchant is required, ask Restaurantji via its official
   [contact page](https://www.restaurantji.com/contact.php) for written permission.
   Proposed request to send yourself:

   > May we make one Playwright browser visit to
   > https://www.restaurantji.com/il/urbana/caffe-paradiso-/ for a private educational
   > MCP demonstration, save up to three screenshots of up to five visible reviews,
   > and send those images to ChatGPT Work for visual reading? We will not publish
   > the reviews, train a model, or bypass access controls. Please confirm permitted
   > paths/resource hosts, request pacing, attribution, storage/deletion limits, and
   > whether you can authorize this review-content use.

   No message has been sent. Merchant permission alone would not override the
   review platform's restrictions or grant all third-party review rights.
2. If permission is affirmative, first perform **one page-mode capture**, maximum
   one attached image, using only explicitly approved exact hosts. Inspect network
   failures, final URL, and the actual returned PNG before touching review locators.
   Respect the site's one-second directive and any written limits; the current
   tool has no automatic pacing, so any required pacing change must be scoped and
   tested before that visit. Never reuse the ngrok fixture header for this site.
3. Only after that preflight, make the smallest justified review-locator change
   for the observed heading/markup, add a local markup regression, and test one
   review viewport before raising the count to three. A 200 response or a review
   counter is not evidence that written reviews were captured.
4. If permission is unavailable and this exact merchant remains mandatory, use
   user-provided Caffe Paradiso review screenshots that the user is permitted to
   share for this purpose. Retain URL, capture date, address, and source attribution.
   This tests visual reading of supplied evidence, **not** automated website access.
5. If the assignment can instead demonstrate real review text without identifying
   this merchant, use UCI's licensed Yelp-derived excerpt file, retain the dataset
   citation/license, and render a few excerpts on our controlled test page. Label it
   as **licensed historical review excerpts, merchant unspecified**, not synthetic
   data and not Caffe Paradiso. Keep its sampling bias explicit; ignore labels.

The UCI license terms are at
https://creativecommons.org/licenses/by/4.0/legalcode. No dataset download,
fixture replacement, server restart, or live-host configuration has been performed
as part of this assessment.
