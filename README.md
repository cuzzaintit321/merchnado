![MerchNado](merchnado-cover.png)

# MerchNado

[![Automated checks](https://github.com/cuzzaintit321/merchnado/actions/workflows/app-test.yml/badge.svg)](https://github.com/cuzzaintit321/merchnado/actions/workflows/app-test.yml)
Research. Create. Approve. Repeat.

GitHub-first private merchandise studio. Open studio.html locally for the interactive prototype.

## Engineering overview

A human-approved merchandise design workflow that separates research, paid image generation, artwork validation and publication. The public source includes manual generation and studio components; roadmap items and social integrations must not be represented as live production capabilities.

**Source map**

- [`studio.html`](studio.html) — Interactive prototype.
- [`automation.py`](automation.py) — Generation workflow.
- [`research.py`](research.py) — Research tooling.
- [`APP.md`](APP.md) — Application setup.
- [`SOCIALS.md`](SOCIALS.md) — Social integration notes.
- [`test_app.py`](test_app.py) — Application tests.

## Generation
Configure OPENAI_API_KEY in repository Actions secrets. Enable Actions and issue creation. Run Generate design manually with an original design brief. Each run creates one paid image, checks alpha transparency, exports a 5000 x 5500 PNG canvas and opens a review issue. The artwork is not automatically published. The source resolution is smaller than the export canvas; inspect print quality before use.

## Roadmap
- Permitted marketplace trend research and original concept planning.
- Artifact-linked approvals and revision history.
- Social adapters with explicit approval and duplicate prevention.
- Product publishing and analytics.

No social accounts are connected. Never commit API credentials. No scheduled paid generation is enabled by default.

## Commercial Licensing

Original proprietary material is reserved to Jason Paul Edwards. Commercial use, redistribution, resale and white-label licensing require prior written authorization and agreed licensing fees, except where existing licenses, applicable law or GitHub terms permit otherwise. Third-party materials retain their respective licenses.

For pricing and licensing inquiries, visit [jasonpauledwards.com](https://jasonpauledwards.com/). See [LICENSE](LICENSE) for applicable terms.
