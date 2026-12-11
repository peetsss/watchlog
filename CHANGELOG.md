# Changelog

## [0.2.1](https://github.com/peetsss/watchlog/compare/v0.1.1...v0.2.1) (2026-12-11)


### Features

* **catalog:** sync new TMDB movies and series ([#7](https://github.com/peetsss/watchlog/issues/7)) ([b90922f](https://github.com/peetsss/watchlog/commit/b90922f4877fd9e50a95f59010ea72b6243cb24c))
* **frontend:** refresh the public front door and lobby ([#19](https://github.com/peetsss/watchlog/issues/19)) ([e78b8ee](https://github.com/peetsss/watchlog/commit/e78b8eeff4504f6876547b6d60b9ba655907c66b))
* **landing:** add public lobby-first landing page ([#15](https://github.com/peetsss/watchlog/issues/15)) ([25c2b55](https://github.com/peetsss/watchlog/commit/25c2b55860870e244f65bb32fa126e7321a55fbf))
* **recommendations:** add group taste pools to lobby creation ([#40](https://github.com/peetsss/watchlog/issues/40)) ([ddabe74](https://github.com/peetsss/watchlog/commit/ddabe74bc7b99a193eeef6d10394b8b39c780d44))
* **retrieval:** add dense retrieval infrastructure ([#38](https://github.com/peetsss/watchlog/issues/38)) ([1cbb82e](https://github.com/peetsss/watchlog/commit/1cbb82e7230c8848db64f595e580e793f2c5d7e1))
* **retrieval:** add lexical catalogue search ([#36](https://github.com/peetsss/watchlog/issues/36)) ([836d431](https://github.com/peetsss/watchlog/commit/836d43146b4b1336c0da49f491f12d024ea84403))
* **search:** wire local retrieval into the search API ([#39](https://github.com/peetsss/watchlog/issues/39)) ([19b4ffc](https://github.com/peetsss/watchlog/commit/19b4ffc25b5628a6316d6194200eb78a84656a6e))


### Bug Fixes

* **auth:** make explicit sign-out deterministic ([#13](https://github.com/peetsss/watchlog/issues/13)) ([a5d0cd5](https://github.com/peetsss/watchlog/commit/a5d0cd515696fcb97ed66b64974415780e72d0c1))
* point Filmweb fallback search at the all-results route ([#35](https://github.com/peetsss/watchlog/issues/35)) ([4d7701b](https://github.com/peetsss/watchlog/commit/4d7701ba6d175a9cec1182d9e33fc63c6a68bbd0))


### Documentation

* **embedding:** add the model benchmark evidence ([#37](https://github.com/peetsss/watchlog/issues/37)) ([2a5ba5d](https://github.com/peetsss/watchlog/commit/2a5ba5dcbb56eb71d03aadb72e58a39251b88149))
* lead the README with the landing page ([bace75c](https://github.com/peetsss/watchlog/commit/bace75c340fc4cd682cedd281c100da0034508e0))
* make architecture diagram-first and refresh screenshots ([#14](https://github.com/peetsss/watchlog/issues/14)) ([c72f26c](https://github.com/peetsss/watchlog/commit/c72f26cb85e941078dfc1e2e65b2e6dffecbb99a))

## [0.1.1](https://github.com/peetsss/watchlog/compare/v0.1.0...v0.1.1) (2026-11-19)


### Features

* **auth:** improve sign-up flow and moderate display names ([a74fa15](https://github.com/peetsss/watchlog/commit/a74fa154f8ee5e3248e70f418bb47be9094357c6))
* **frontend:** adopt Baloo 2 for display type ([6e39e28](https://github.com/peetsss/watchlog/commit/6e39e28169f062531b6fad6f495a30390e75ccb1))
* **frontend:** expose legal links on mobile ([b887d2b](https://github.com/peetsss/watchlog/commit/b887d2b37f5d175f03ac807883a3a0c9416ea798))
* **groups:** apply majority watch rule and expose shared group data ([bad6813](https://github.com/peetsss/watchlog/commit/bad6813a1fb25ae5dacc8e9abf3431776fdcf82b))
* **lobby:** surface group rooms and allow members to rejoin ([b9e5436](https://github.com/peetsss/watchlog/commit/b9e5436bdfd5eb1101d90626a42a9a71555aef5e))
* **search:** show richer results and movie details ([38b2089](https://github.com/peetsss/watchlog/commit/38b2089e545645b9048c8e31ac2846813b96313c))


### Bug Fixes

* **frontend:** surface rate-limit retry time ([2849d57](https://github.com/peetsss/watchlog/commit/2849d571319a4286f8f9b7d9bab32710b9561112))
* **lobby:** make the mobile waiting room usable and add pull-to-refresh ([189bff0](https://github.com/peetsss/watchlog/commit/189bff02fa1753649bca0720ee320028813e1232))


### Documentation

* spell out the manual release tag step ([7102eb9](https://github.com/peetsss/watchlog/commit/7102eb904cb45a669632a5463a1312ea152e24c4))
* update architecture and API contract ([b1f2ceb](https://github.com/peetsss/watchlog/commit/b1f2cebe81c1b986bd90ee6e87a24642e99f8705))
