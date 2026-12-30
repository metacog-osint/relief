# Method: Relief, relief-0.14

## What it measures
Seven publishers' own records, read each run from their public APIs, HDX and ECDC's listing page (three of them with a key):

- **IFRC appeals** (IFRC GO). Every Emergency Appeal and DREF allocation the IFRC marks Active, plus any appeal
  that started in the last 90 days: hazard, country, amounts requested and funded (Swiss francs, as IFRC states
  them), people targeted, start and end dates, and a link to the IFRC emergency page.

  **Regional and global appeals.** IFRC codes a country's appeal with a three-letter prefix, the country's
  two-letter code and a number (MDRKE075). An appeal whose code has no country in it (MDRS1001, MGR65002,
  MDRTIGRAY) is a regional or global appeal. GO still records one country for it, often where the appeal is run
  from (the Ukraine and impacted countries appeal, MGR65002, is recorded under Hungary, home of IFRC's Europe
  Regional Office), so that country is shown as "recorded under" and never as the place the appeal serves. The
  item is placed in the countries GO's emergency record lists (read each run from GO's emergency record, one
  read per regional appeal), with the office GO names. When one of those reads fails, the other appeals are still
  published from this run: that appeal keeps the countries last read for its emergency, or, with none read
  before, is published with no country and says the emergency record could not be read. GO files a few regional
  appeals under a region ("Africa Region") and not under a country; those are published with that region named.

  **Country from the code.** GO's country field is now and then wrong or empty on a country appeal: MDRMG024,
  "Madagascar - Floods sEAP", is recorded under Mauritius, and a few appeals sit under GO's placeholder "IFRC",
  which has no country code. The country part of the appeal's code then places it: always when GO gives no
  country, and when GO gives another country only if IFRC's own name for the appeal names the code's country and
  not GO's (a national society working abroad keeps GO's country). The item says so and keeps GO's country as
  `appeal.recorded_country`, with `appeal.country_from_code`.

  **Anticipatory allocations.** Some allocations are made ahead of a forecast or expected hazard: Early Action
  Protocols (EAP, sEAP), "imminent" DREFs, readiness and preparedness allocations. Relief reads this from GO's
  appeal type and IFRC's name for the appeal and marks the item `appeal.anticipatory`. It is Relief's reading of
  the name, not a field IFRC publishes.
- **WHO outbreak notices** (Disease Outbreak News). Every notice WHO published in the last 365 days: the disease
  and place read from WHO's title, the countries and WHO regions named, the date and a link.
- **ECDC outbreaks** (public health events). ECDC's listing of the outbreaks it follows through epidemic
  intelligence, type Outbreaks, active and not, newest first, read page by page back to a year before. Each entry is
  one update of an event, under an event id that stays the same across updates; Relief groups them and publishes one
  item per event updated in the last 365 days: ECDC's latest title, the disease and place read from it, the
  countries named, ECDC's status (ECDC marks active events; others show none), the latest and first update dates
  read and the number of updates, and a link to the latest update. ECDC has served some readers its default view
  for the same address (active events of every type, 25 a page); Relief then keeps the Outbreaks entries itself, the
  read covers active events only, and the snapshot records that the filter did not hold (`filter_applied`). After
  such a short read, Relief keeps the events of its last full read, adds the newer updates, and drops an event only
  when its latest update is more than 365 days old. The page and the feed's health record say what the list covers.
- **UN-coordinated plans** (OCHA's Financial Tracking Service, through the HDX Humanitarian API). Each plan or
  appeal for each country this year (response plans, flash appeals, regional plans): what it requires and the
  funding reported against it, in US dollars, with last year's plan of the same type for that country. FTS's "Not
  specified" rows (money outside any plan) are counted, not published. FTS states what some regional plans require
  once, for the whole region, and only the funding for each country in them. Such a country has no plan item for that
  plan, because its funded share cannot be computed. The page names it with the funding reported, hatches it on the
  map when it has no other plan, and says that the total required leaves the regional amounts out
  (`extra.hapi.without_amount`). A plan belongs to the year its period starts in. On the country's own plan (its response plan,
  else a flash appeal, never a regional plan), the intersectoral people in need and targeted from OCHA's
  Humanitarian Programme Cycle, against last year's plan. Most plans run to 31 December and FTS lists the next
  year's one at a time, so a plan stays for 90 days after its period ends, or until FTS lists the plan that
  follows it with a required amount. A country's new response plan follows any plan of its own from the year before,
  a flash appeal included. A flash, regional or other plan follows only one with the same name (the year aside) or
  the same code, because one country can have plans for several crises. A plan that stays is marked `plan.carried`,
  keeps its own year, and is compared with the plan for the year before it. `plan.successor_listed` says that FTS
  lists the plan that follows without an amount.
- **ReliefWeb disasters** (ReliefWeb API). Every disaster ReliefWeb marks ongoing or alert: type, countries, GLIDE
  number, status, event date and a link, with the number of reports ReliefWeb posted on it in the last 7 days and
  its average per week over the 12 weeks before. The same count for each country as a report's main country is
  on the page; a country is a feed item only when its count meets RL-IND-4.
- **WFP food prices** (HDX HAPI, WFP market monitoring). Retail prices WFP marks actual, market by market, from the
  first day of the month four months back. One item per country: the median month-on-month change of its foods'
  prices in its own latest pair of consecutive months (see How unusual below). The market prices themselves are not
  published.
- **INFORM Severity** (ACAPS for INFORM, on HDX). The monthly workbooks of the INFORM Severity Index, the latest
  thirteen months, sheet "INFORM Severity - country": one item per country, its score on the index's 1 to 10 scale
  in the latest month, its category (Very Low to Very High), ACAPS's three-month trend and reliability, the crisis
  that stands for the country, and its scores in the twelve months before. The workbooks are read again only when
  HDX's list of them changes.

Each item is the publisher's report (kind observation, status reported, source grade A2); a ReliefWeb country count
is Relief's own count of ReliefWeb's posts (status assessed), and a food-price item is Relief's own median of WFP's
prices (status assessed). An INFORM Severity item is ACAPS's own score (status reported). Nothing here is a judgment, a probability or a warning. An item is tier anomaly when it
meets one of RL-IND-1 to RL-IND-6 below: unusual for that place against its own past, still a measurement.

## How unusual for this place
- **Appeals.** For each country, the number of emergencies that drew their first IFRC appeal in the last 90 days,
  against that country's own average per 90 days over the ten years before the window (`place_context`). One
  emergency often draws several appeals (a DREF allocation, then an Emergency Appeal; an "imminent" allocation,
  then an Early Action Protocol), and GO ties them to one emergency record, so an emergency counts once, at the
  start of its first appeal in that country; an appeal GO ties to no emergency counts as its own. An emergency whose
  first appeal is older than the ten years does not count, even when a later appeal falls inside them. The plain
  number of appeals is published beside it, with how many of the window's emergencies have only anticipatory
  allocations so far. The window's own emergencies never count toward the baseline, and regional and global
  appeals count toward no country's. They have no `place_context`, so RL-IND-1 does not apply to them. The
  Poisson tail probability of at least that many is published with it. **RL-IND-1** (set 16 Nov 2026; counted in
  emergencies since relief-0.5): an appeal that started in the last 90 days is tier anomaly when its country has
  at least 2 such emergencies in those 90 days and the tail probability is below 0.01. Older appeals in the same
  country stay routine: the count is about what started recently. Anticipatory allocations were rare in the
  early years of the ten-year baseline, so a country where they have grown can look busier than its past for
  that reason alone; the count of them is shown so a reader can allow for it.
- **Outbreak notices.** For each country a notice names, how many earlier WHO notices named it in the two years
  before (`prior_notices_730_days`). **RL-IND-2** (set 16 Nov 2026): a notice naming a country with no WHO
  notice in the two years before is tier anomaly. It is left unset when WHO's read does not reach back the whole
  two years before the notice.
- **Plans.** For each country's own plan, the intersectoral people in need against last year's plan. HPC states the
  national total as category "total" (2025) or "" (2026); "total" is used where both exist, because in the 2025
  data "" is not always the total (Myanmar 2025: 1,957,173 against 19,902,649). **RL-IND-3** (set 18 Nov 2026): a
  plan whose people in need is at least 25% above last year's plan for that country is tier anomaly. Plans change
  scope between years (the 2026 cycle narrowed many), so only rises are marked. A new year's plan listed before its people in need
  are published shows the year before's figure with that year, and RL-IND-3 is not judged on it.
- **ReliefWeb reports.** For each current disaster and each country, the reports posted in the last 7 days against
  the mean per week over the 12 weeks before, with the tail probability of at least that many. **RL-IND-4** (set 18
  Nov 2026): at least 10 reports in 7 days and a tail probability below 0.01 is tier anomaly. Reports arrive in
  bursts, so since relief-0.14 the tail is that of a negative binomial count whose variance is 2.9 times its mean
  (`reports.spread`). The figure is pooled over the busier countries in six archived weeks, because 12 weekly counts
  are too few to measure it for one country. A new disaster with no reports
  before has a mean of 0, so 10 reports in its first week meet it.
- **Food prices.** A series is one food in one unit and currency (WFP's commodity code, unit and currency), Retail.
  For each series priced in both of two consecutive months, the national price is the median across the markets
  priced in both months, so a market that joins or leaves does not move it, and the change is this month's national
  price over last month's, minus one. WFP's national-average rows are left out, including those WFP names as
  a market ("Ankara (national average)"), so a country for which WFP has only a national average has no item (Turkey
  and Egypt in Dec 2026). `food_prices.markets` is the most markets behind any one of the country's series. A country's change is the median of
  its series' changes, from at least 3 series, in its own latest pair of months: WFP's figures arrive at different
  times country by country (in Dec 2026, 11 countries had November figures and 25 had October as their latest).
  **RL-IND-5** (set 23 Dec 2026, HDX Signals' rule for WFP market prices): a change from 10% to 25% is level high,
  over 25% level severe; both are tier anomaly, and the item's `food_prices.level` says which.
  A country whose median food costs 5 times the month before or more, or a fifth or less, is held back: the item
  stays, `food_prices.held` gives the ratio, and there is no change, no level and no mark. A move that large in at least half of
  the foods at once is more likely a new unit or currency in the file than a change in prices. In WFP's figures from
  August 2025 to November 2026 (691 country-months), the median food cost 0.69 to 1.28 times the month before in every
  case but one: Mauritania in November 2026, where 13 of 14 foods cost 9 to 12 times as much. The test applies to every country and
  never to a single food, because one food can move that far for real: in those months 20 single-food changes
  reached 5 times or a fifth, and 7 of them were outside Mauritania. Prices are in local
  currency, as WFP reports them, so a fall in the currency shows as a rise in prices. A month is WFP's reference
  month; some countries' months run from the 15th to the 14th (Sudan's November is 15 Nov to 14 Dec). An item's
  `event_start` is the start of its latest month, with no `event_end`: the prices stand until WFP's next month.
- **INFORM Severity.** **RL-IND-6** (set 23 Dec 2026, HDX Signals' rule for INFORM Severity as its code has it since
  August 2026): a country's score in the latest month is at least 6 and higher than its highest score in the twelve
  months before. Only months on the same scale count: the index ran from 1 to 5 until December 2025 and from 1 to 10
  from January 2026, and each workbook states its scale. HDX Signals needs all twelve months; Relief needs at least 6
  of them scored, because December 2026 has only eleven months on the new scale. HDX Signals' second level (the
  highest in three years) is not computed: Relief reads one year. An item's `event_start` is the start of the
  index's month, with no `event_end`.

How often these rules mark something, and how often chance alone would, is on a separate page:
[How Relief's rules perform](validation.html).

## What it cannot show
- An IFRC appeal shows where the Red Cross and Red Crescent asked for money. Crises the ICRC leads (most armed
  conflicts), or the UN or a government leads, may have no IFRC appeal. No appeal does not mean no need.
- A DREF allocation is normally funded in full when approved, so its funded share says little. An Emergency
  Appeal's funded share is the measure of response.
- IFRC keeps many appeals Active long after their end date (205 of 366 on 16 Nov 2026; the oldest started in
  2012). The feed, the totals and the funding chart count **current** appeals only (Active, end date not
  passed, or started in the last 90 days). The page lists the others too, marked "passed", behind a filter.
- FTS counts the funding reported to it against a plan. Money given outside the plan, or not reported, is not
  counted, so a low funded share can understate what reached a response (RL-ASM-5).
- The map shades a country by the funding reported against every current plan FTS lists for it, summed, over
  what those plans require; a regional plan counts in each country it gives an amount for. A hatched country is only in
  plans that state no required amount for it alone. A country with neither shade nor hatching has no current
  UN-coordinated plan, which is not the same as no need. Its dots mark the countries WHO's notices named
  in the last 12 months; a notice that names no single country is not on the map.
- A count of ReliefWeb reports measures reporting attention by ReliefWeb's content partners, not need or severity
  (RL-ASM-6). Reports with no single main country (ReliefWeb's "World") are counted apart.
- A WHO notice dates WHO's publication, often weeks after the member state notified WHO. The notice text is not
  kept, under WHO's terms, so the notification date is on WHO's page only.
- An ECDC entry is ECDC's own listing of an event it follows, often relaying a report first made by a national
  authority or WHO, so it dates ECDC's update, not the event's onset. ECDC's listing has no indicator in Relief yet:
  every ECDC item is routine. When the read does not reach an event's first update (ECDC has followed some since
  2020), the item has no `event_start` and its summary says so.
- **WHO and ECDC side by side** (since relief-0.9). A WHO notice and an ECDC event name each other, in the summary
  and in `notice.ecdc_events` or `ecdc_event.who_notices`, when they share a disease and a country and the WHO
  notice's date falls within 90 days of the ECDC event's first to latest update read. The disease is read from both
  titles by a fixed list of disease words (`feed.DISEASE_KEYS`: "MERS" and "Middle East respiratory" are one
  disease; an influenza subtype such as A(H5N1) is its own, and A(H5) alone does not match it). The sentence uses
  only fields Relief already keeps (titles, countries, dates, ECDC's status and update count): it says that both
  publishers name the same disease in the same country at about the same time, not that they report one event.

- An INFORM Severity score is ACAPS's composite of 31 indicators of a crisis's impact, the conditions of the
  people affected and its complexity. It ranks how severe crises are against each other; it is not a count of
  people in need, and ACAPS says it should not drive operational decisions about one crisis. A rise of 0.1 meets
  RL-IND-6 when the score is already at its year's high.

## Terms
- IFRC GO: non-commercial use such as research; maps, charts and analyses allowed; the data bank is not copied or
  redistributed. The ten-year read is used for counts and links only; only active and recent appeals are published.
  The repository's history keeps, for each appeal read, its id, a hash of the record and IFRC's link, and counts per
  country and start year; the records themselves are kept in a private archive, not here.
- WHO: extracts for research with acknowledgement, not for commercial use; substantial portions need written
  permission. Only the title, date, place and link are published. The check fails the build if any notice body
  field reaches the site.
- ECDC: its intellectual property notice (read 23 Dec 2026) licenses ECDC's own web content under CC BY 4.0, with
  credit to ECDC, a note of changes and a link to the licence; third-party content is excluded. Relief keeps the
  title, status, dates, event id and link of each entry, groups the entries by event and reads the place from the
  title; the summary under each entry is never kept, and `check` fails the build if ECDC's listing markup reaches the
  site.
- HDX HAPI: HAPI's terms set no data licence of their own; each HDX dataset's licence governs. The funding (OCHA FTS)
  and needs (OCHA HPC) datasets are CC BY-IGO 3.0. Each dataset's licence is read from HDX's catalogue every run, and
  a row is published only when it is an open licence; if the catalogue cannot be read, the licence recorded on 18
  Nov 2026 is used and the snapshot says so. The app identifier is sent as a header and never recorded.
- WFP food prices via HDX HAPI: dataset global-wfp-food-prices, CC BY-IGO 3.0, read from HDX's catalogue every run
  (the licence recorded on 23 Dec 2026 is used if the catalogue cannot be read). Credit: WFP, via HDX HAPI. Relief
  publishes its own national medians and monthly changes, with the three largest rises named, not the market prices.
- INFORM Severity on HDX: dataset inform-global-crisis-severity-index, CC BY 4.0 (read from HDX's catalogue every
  run; the workbook's own notice: "Reuse is authorised, provided the source is acknowledged"). Credit: INFORM
  Severity Index; ACAPS collects and analyses the data, and the European Commission's Joint Research Centre is
  responsible for the methodology. Relief publishes each country's score, category, trend, reliability, drivers
  and crisis name as ACAPS gives them, and adds its highest score in the year before.
- ReliefWeb: personal, non-commercial use, with no right to redistribute, compile or create derivative works. Only
  counts, ids (ReliefWeb id, GLIDE), types, countries, status, dates and links are published, with titles Relief
  writes from them; never ReliefWeb's disaster names or descriptions, or any report's text. The appname is added to
  the request only and never recorded; ReliefWeb echoes it in its replies, so the raw copies (never cached or
  published) hold it and the test fixtures drop those fields.
- Not read: IPC food-security phases (HDX lists them as public domain, while IPC's own terms give CC BY-NC-SA 3.0
  IGO and forbid any military use: not read while the terms conflict), IOM DTM displacement (no redistribution) and ACLED
  conflict events (ACLED's own terms). The check fails the build on any IPC or DTM field.

## Gaps and no-data
A lane that fails keeps its last good items, marked as such, and the feed's `health` block says the source is
failing. It never reads as "nothing new".

## Human review
None in this slice. The title parser's misses are counted every run (`coverage_fraction` 0 on the item).

## Event ladder
Each IFRC appeal or DREF allocation (`RL-IFRC-*`) and each WHO notice (`RL-WHO-*`) carries the kit's event ladder
member `corroboration` ([event ladder](https://github.com/metacog-osint/tic-doctrine/blob/main/docs/event-ladder.md),
kit 0.6.13): state `verified`, basis `official`, one origin, with the issuer's source id (`ifrc-go-appeals` or
`who-don`). The IFRC speaks within its own remit about an appeal or allocation it launched, and WHO about a notice it
publishes. `first_reported_at` and `verified_at` are the issuer's own date, to the day: the appeal's start date or the
notice's publication date (midnight UTC, never after the feed's time). Verified means the issuer reported it; it says
nothing about the size of the need or the outbreak.

Outside the ladder, with no member: HAPI plans and needs (`RL-HAPI-*`), ReliefWeb's counts (`RL-RWC-*`), WFP food
prices (`RL-FP-*`) and INFORM Severity scores (`RL-SEV-*`), which are measurements, ECDC's outbreak entries
(`RL-ECDC-*`), which often relay another authority's report and whose origins Relief does not read, and ReliefWeb's disaster records (`RL-RW-*`), which index other publishers' reports (an aggregator is
not an origin) and whose origins Relief does not read. `check` recomputes the member from each item's own fields.

## Next lanes (planned)
IPC phases (not read while IPC's terms conflict with HDX's listing; also needs an API token); needs by first-level region from HAPI for a
map; UNHCR refugee figures and the INFORM Risk index (both open licences, in HAPI). IOM DTM is link-only (its terms
forbid redistribution).

## Change log
- relief-0.15 (30 Dec 2026): a country's food price change is held back when its median food costs 5 times the month
  before or more, or a fifth or less (`food_prices.held`). It applies to Mauritania, which was marked severe at +900%
  before. The thresholds of RL-IND-5 are unchanged.
- relief-0.14 (30 Dec 2026): RL-IND-4's chance allows for reports arriving in bursts (negative binomial, variance 2.9
  times the mean), where it was a Poisson tail that made high counts look rarer than they are. The thresholds are
  unchanged. On six archived weeks, marked countries fall from 13 to 5 and marked disasters from 2 to 1. The page
  [How Relief's rules perform](validation.html) gives the test, and the first figures on how often the rules mark
  something.
- relief-0.13 (30 Dec 2026): a short read of ECDC's listing no longer replaces the full list, so events stop
  appearing to end and return. From 23 to 30 Dec 2026 the history log recorded such swings, between about 10 and 54
  events, as ended and new events; those entries are left as they were written. WHO's yearly report on its own
  surveillance work is no longer listed as an outbreak notice. No threshold changed.
- relief-0.12 (30 Dec 2026): countries whose only UN plan states its requirement for a whole region are shown as in a
  plan (before, the map said they had none). WFP's national averages that carry a market's name are left out. An
  emergency that began before the ten-year window no longer counts as new in it when it draws a later appeal. A regional
  appeal that GO files under a region is published. No threshold changed.
- relief-0.11 (29 Dec 2026): a plan from the year before gives way only to the plan that follows it: a country's new
  response plan replaces its flash appeal too, and a regional or flash plan is matched by name or code
  (`plan.successor_listed` marks one whose follower has no amount yet).
- relief-0.10 (28 Dec 2026): a UN-coordinated plan stays for 90 days after its period ends, or until FTS lists the
  country's plan of the same kind for the new year (`plan.carried`). Before, every plan would have left on 1 January.
- relief-0.9 (23 Dec 2026): WHO notices and ECDC events name each other on a shared disease and country (see WHO
  and ECDC side by side); a WHO title whose place follows a bare hyphen ("Nipah virus infection-India") is now read,
  where before it had no country, so RL-IND-2 can now judge those notices.
- relief-0.8 (23 Dec 2026): ECDC outbreak lane (`RL-ECDC-*`, one item per event from ECDC's public health events
  listing), no indicator.
- relief-0.7 (23 Dec 2026): INFORM Severity lane (`RL-SEV-*`, one item per country) and RL-IND-6 (a score of at
  least 6 above the country's highest in the year before, HDX Signals' rule).
- relief-0.6 (23 Dec 2026): WFP food-price lane through HDX HAPI (`RL-FP-*`, one item per country) and RL-IND-5
  (median month-on-month rise of at least 10% high, over 25% severe, HDX Signals' rule).
- relief-0.5 (9 Dec 2026): RL-IND-1 counts emergencies, not appeals: two appeals for one GO emergency count
  once, in the window and in the baseline (Kenya's four appeals in 90 days were three emergencies, which is not
  below the 1% threshold; the thresholds are unchanged). `place_context` gains `emergencies_last_90_days`,
  `emergencies_in_baseline` and `anticipatory_last_90_days`, and its mean and tail probability are of
  emergencies; the appeal counts stay. Anticipatory allocations are marked (`appeal.anticipatory`). An appeal
  whose GO country is empty, or contradicted by its code and name, is placed by its code
  (`appeal.country_from_code`, `appeal.recorded_country`).
- Kit 0.6.13 (27 Nov 2026, method unchanged): IFRC and WHO items carry the event ladder's `corroboration` member
  (verified, basis official); see Event ladder above.
- relief-0.4 (26 Nov 2026): regional and global IFRC appeals (code with no country in it) are flagged
  (`appeal.regional`), placed in their GO emergency's countries instead of the country GO records them under
  (kept as `appeal.recorded_country`, with `appeal.office`), and left out of every country's appeal baseline.
  The history index marks their new lines `regional`; earlier lines are unchanged.
- relief-0.3 (18 Nov 2026): HDX HAPI lane (OCHA FTS plans and funding, OCHA HPC people in need) and ReliefWeb lane
  (current disasters, report counts); RL-IND-3 (people in need at least 25% above last year's plan) and RL-IND-4
  (at least 10 ReliefWeb reports in 7 days, p < 0.01 at the own 12-week mean).
- relief-0.2 (16 Nov 2026): thresholds for RL-IND-1 (p < 0.01, at least 2 appeals) and RL-IND-2 (first WHO
  notice for a country in two years); items that meet one are tier anomaly with a `baseline_ref`.
- relief-0.1 (16 Nov 2026): first slice, IFRC appeals and WHO Disease Outbreak News.
