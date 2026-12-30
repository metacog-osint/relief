# Relief

**[relief.theintelligence.company](https://relief.theintelligence.company/)**

[![A map of the countries with UN-coordinated plans, shaded by how much is funded, with dots where WHO reported outbreaks](site_src/og-card.png)](https://relief.theintelligence.company/)

Part of The Intelligence Company's suite of public monitoring programs. It reads seven publishers' own records:

- **IFRC appeals** (IFRC GO): Emergency Appeals and DREF allocations, with how much is funded and how unusual
  each country's count of emergencies newly under appeal is against its own ten-year record.
- **WHO Disease Outbreak News**: the notices WHO published in the last 12 months, with the disease and place read
  from WHO's title and a link to the notice.
- **ECDC outbreaks**: the outbreaks the European Centre for Disease Prevention and Control lists among its public
  health events, one per event updated in the last 12 months, with ECDC's status, update count and a link.
- **UN-coordinated plans** (OCHA FTS and OCHA's Humanitarian Programme Cycle, through the HDX Humanitarian API):
  each plan's requirements and reported funding for each country this year, and the people in need it counts,
  against last year's plan.
- **ReliefWeb**: the disasters ReliefWeb currently tracks, and how many reports it posted on each disaster and
  each country in the last 7 days against the 12 weeks before.
- **WFP food prices** (WFP market monitoring, through the HDX Humanitarian API): for each country, the median
  month-on-month change in retail food prices in its latest month, marked high from 10% and severe over 25%.
  A jump of 5 times or more, or a fall to a fifth, is held back as a likely change of unit or currency in the file.
- **INFORM Severity** (ACAPS for INFORM, on HDX): each country's monthly INFORM Severity Index score, marked when
  it is at least 6 and higher than any score the country had in the twelve months before.

Measurements and publishers' records only: no probability, no warning. An IFRC appeal shows where the IFRC asked
for money, not every place in need. Method: [`doctrine/method.md`](doctrine/method.md). How often the rules mark
something, against chance: [How Relief's rules perform](https://relief.theintelligence.company/doctrine/validation.html)
(`python tools/validate.py` recomputes it). Feed: `tic-feed/2`
GeoJSON at `data/feed.geojson`.

```bash
python tools/relief.py collect && python tools/relief.py build && python tools/relief.py check
python -m unittest discover -s tests
```

The tests run offline on cut-down recorded replies, and a feed linter checks every item before the site is published.

Python 3.12, standard library only. Three lanes need a key in the environment: `HDX_HAPI_APP_IDENTIFIER` (the two HDX HAPI lanes)
and `RELIEFWEB_APPNAME` (ReliefWeb's pre-approved appname). Without one, that lane fails and the others run.

Sources and terms: IFRC GO (non-commercial use with credit; the data bank is not redistributed), WHO (extracts
for research with acknowledgement; no notice text is kept), OCHA FTS and HPC via HDX HAPI (CC BY-IGO 3.0, each
dataset's licence read every run), WFP food prices via HDX HAPI (CC BY-IGO 3.0; credit WFP; national medians
and changes only, not the market prices), INFORM Severity via HDX (CC BY 4.0; credit INFORM and ACAPS), ECDC (CC BY
4.0; credit ECDC; titles, status, dates and links only) and ReliefWeb (no redistribution: counts, ids, dates and links only). IPC
food-security figures are not read while IPC's terms are under review. The feed's own text is CC BY 4.0; the code's licence is below.

## Licence

Copyright © 2026 Thomas Brummer, The Intelligence Company. Relief's code is licensed under the GNU Affero General Public License
v3.0 (`LICENSE`). Third-party and shared files keep their own licences, and data keeps its sources'
terms; both are listed in `NOTICE`.

## AI assistance

The Intelligence Company builds and maintains this repository with AI coding agents (Anthropic's Claude Code).
Automated tests run on each pull request.
