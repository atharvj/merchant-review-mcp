# Authorized ingestion test assets

`synthetic-reviews.png` is an unchanged viewport screenshot of this project's
`fixtures/reviews.html`, captured through our own authorized ngrok fixture during
the 2026-10-24 end-to-end test. It has a prominent SYNTHETIC TEST CONTENT banner.
The merchant, customer names, and written reviews are fictional test data created
for this project. It is not evidence about Caffe Paradiso or another real merchant.

The ingestion tests also generate small neutral PNG/JPEG validation cards locally.
Those cards contain no customer reviews. They are labeled authorized validation
samples in their test metadata. No third-party review screenshots are downloaded
or imported by the tests.
