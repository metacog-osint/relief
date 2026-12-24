# Page timing

Measured 24 Dec 2026 on https://relief.theintelligence.company/ in clean headless Chrome (Playwright, device scale
factor 2.5, 1280 x 900 viewport, a new browser context per load, five loads, network uncached).

| Measure | Result |
|---|---|
| Time until the page's tiles are drawn | 0.68 to 1.16 s (median 0.69 s) |
| First contentful paint | 0.37 to 0.54 s |
| DOMContentLoaded | 0.39 to 0.53 s |
| Bytes transferred | 158 to 211 KB |
| Console errors, failed requests (status 400 or above) | none in five loads |

The page loads `data/feed.geojson` (about 1.4 MB uncompressed, 496 items) after the first paint; the tiles appear once
it is read.
