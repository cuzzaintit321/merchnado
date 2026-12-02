# Social setup
Bluesky adapter is implemented but not live-tested. Create a dedicated MerchNado account and an app password. Store BSKY_HANDLE and BSKY_APP_PASSWORD in GitHub Actions secrets when configuring a publishing workflow. Never use your primary password.
The adapter defaults to dry-run; --publish sends a real post. Only use it after reviewing the exact artwork and caption. No automatic posting workflow is enabled yet.
Pinterest, Tumblr, Instagram, Facebook and Threads require separate authorized integrations. Do not reuse another brand's credentials.
Research observations can be imported into research/observations.csv from authorized sources. Observation counts are not sales estimates. No marketplace scraping is enabled.
