# Live Shopping and Maps checks

Eleven public targets through the local dashboard and investigation API, January 2027. Each row uses the last observed run for that target. Development probes and retries are excluded from the rows but included in account usage. These selected cases measure availability, not accuracy on arbitrary URLs.

| Target | Input beyond URL | Analyst evidence or gap |
|---|---|---|
| Caffe Paradiso | Urbana IL | URL alone was inconclusive. Five written accounts for the Lincoln Avenue location despite unavailable storefront rules. |
| Powell’s City of Books | Portland OR | Five written accounts for Burnside. Storefront denied access. |
| Gregorys Coffee | 874 6th Ave New York | Five written accounts. One service complaint flagged for follow-up. Storefront restricted. |
| Bike Works Seattle | 3709 S Ferdinand St Seattle | City alone was ambiguous. Five website findings and five accounts after resolving the branch and fixing preview validation. |
| LEGO Wildflower Bouquet | None | Four Shopping quotes from URL hints. Merchant price inaccessible. |
| Amazon product URL | LEGO Wildflower Bouquet 10313 | Five quotes for the supplied hint. The ASIN, offer and seller were unverified. |
| King Arthur flour | King Arthur Unbleached All Purpose Flour 5 lb | One quote after excluding four-bag packs. Maps unavailable. |
| Allbirds men's Wool Runners | None | Eight search leads including different shoe versions. Size and variant unresolved. |
| Lodge skillet | Lodge L8SK3 skillet | No qualifying quote. A case of three was excluded. |
| Rinse | None | No unique branch. Redirected robots response was HTML. |
| Uncommon Goods | None | Storefront screenshot only. Checkout action withheld, Maps unavailable. |

All reports were partial. The four successful Maps matches used location hints. Twenty written accounts support triage, not an incident rate. Maps images are local transcripts of API results. The website specialist saves browser screenshots separately. A narrow sample or a missed complaint does not establish reliability.

No verified price comparison was possible in this sample. Shopping found leads even with a blocked storefront. Confirm seller, stock, size, condition and package quantity before using any amount. The two LEGO queries overlap.

The free SerpApi account recorded 24 searches across validation and development, leaving 226. No billing was enabled. Search counters can differ from calls, particularly on repeated queries. No review bodies, screenshots or raw provider responses are published.

## Repeat selected checks

Follow [provider setup](../../docs/provider-access.md) first. Live queries use quota and results can change.

```sh
.venv/bin/python -m investigation --url https://www.enjoyparadiso.com/ --location 'Urbana IL'
.venv/bin/python -m investigation --url https://bikeworks.org/ --location '3709 S Ferdinand St Seattle'
.venv/bin/python -m investigation --url https://www.lego.com/en-us/product/wildflower-bouquet-10313
```
