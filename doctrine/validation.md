# How Relief's rules perform

Relief marks a record unusual when one of six rules is met. This page reports how often the rules mark something, and
how often chance alone would. It also gives one case where a mark was wrong. Only counts are published here, because
IFRC's terms do not allow its records to be copied.

The word "unusual" does not stand for one level of rarity. Two of the rules compare a count with the chance of that
count, and the other four compare a figure with an earlier one. A mark from one rule cannot be
ranked against a mark from another.

## New emergencies under IFRC appeal (RL-IND-1)
The rule asks whether a country has at least two emergencies that drew their first IFRC appeal in the last 90 days, and
whether that many had less than a 1% chance at the country's rate over the ten years before.

We ran the rule at the end of all 47 quarters from March 2015 to September 2026. That gave 6,865 country-quarters.
The rule marked 21 of them. Chance alone would mark about 17.5 if each country's emergencies arrived at random at its own
average rate.

**The rule has not been shown to find more than chance would.** Its marks are rare, at 0.3% of country-quarters. A reader should treat a mark as a reason to look at the country's appeals and should not read it as
evidence of a change.

There are two limits to this test. It uses IFRC's records as they stand today, which can differ from what was visible at
the time. It also treats each country's average rate as exact, although some rest on only a few emergencies.

## Countries that are new in WHO's notices (RL-IND-2)
The rule marks a WHO notice that names a country WHO had not named in the two years before. Relief's archive holds
notices from November 2022. By 28 December 2026, 69 of them named a country and had two full years of notices before
them, and 19 of the 69 met the rule. That is 28%, so this mark is common. It says that a country is new in WHO's notices,
and it gives no measure of how serious the outbreak is.

## Reports on ReliefWeb (RL-IND-4)
The rule marks a country or a disaster with at least 10 reports in a week, when that many had less than a 1% chance at its
average over the 12 weeks before.

Until 30 December 2026, Relief worked out that chance with a Poisson model, which assumes that reports arrive
independently of each other. They arrive in bursts. We measured this on six archived weeks from November and December
2026 whose windows do not overlap. For countries that average at least five reports a week, the weekly counts varied
2.89 times as much as the model allows. The figure stays between 2.68 and 3.03 when any one week is left out.

Relief now uses a negative binomial model whose variance is 2.9 times its mean. The threshold is still 1%. These
are the marks each model gives for the six weeks.

- **Countries, old model:** 13 marks in 962 country-weeks, and about 1.4 expected by chance.
- **Countries, new model:** 5 marks in the same weeks, and about 3.8 expected by chance.
- **Disasters, old model:** 2 marks in 517 disaster-weeks, and about 0.3 expected by chance.
- **Disasters, new model:** 1 mark in the same weeks, and about 1.7 expected by chance.

The new model was fitted to the same six weeks, so this shows that it fits them and does not test it on new data. The
same spread is used for disasters. Their own spread came out higher, at 3.93, but it rests on only 32 busy
disaster-weeks. A disaster with no reports in the 12 weeks before still meets the rule at 10 reports, because it has no
average to compare with.

## The other three rules
We have not measured a rate of false marks for these rules.

- **People in need (RL-IND-3)** compares a country's UN-coordinated plan with its plan for the year before. A rise of
  25% or more is marked. Plans can change scope between years, so a rise can come from the plan's method.
- **Food prices (RL-IND-5)** compares a country's retail food prices in its latest month with the month before. A
  median rise of at least 10% is marked. The rule comes from HDX Signals. It does not allow for seasons or for a fall in
  the currency. A country whose median food costs 5 times the month before or more, or a fifth or less, is held back and not
  marked, because a move that large usually means a new unit or currency in the source file. Until 30 December 2026
  Relief marked Mauritania as severe on such a move, at +900%.
- **INFORM Severity (RL-IND-6)** compares a country's score with its highest score in the twelve months before. The
  score must be at least 6. The rule also comes from HDX Signals. A rise of 0.1 is enough to meet it.

## A correction: Kenya, December 2026
On 2 December 2026 Relief marked four IFRC appeals in Kenya as unusual under RL-IND-1. The rule then counted appeals. It
put the chance of four in 90 days at 0.67%.

Two of the four appeals were for the same floods: an allocation made ahead of the flooding, and the early action plan that
followed it. A review of Relief's published output found this. Counted as three emergencies, the chance was 3.8% on the
day, which is above the 1% threshold.

The rule has counted emergencies since 9 December 2026, and the four marks were lowered that day. They had been public for
seven days. IFRC's records have changed since. The same calculation for that day gave 3.5% on the records of 28 December 2026. The change is in
[pull request 45](https://github.com/metacog-osint/relief/pull/45), with tests that fail on the old code.

## How to repeat this
The figures are in [validation.json](validation.json). The script `tools/validate.py` in
[Relief's source code](https://github.com/metacog-osint/relief) writes that file. It reads IFRC's public records again
for the first rule, and Relief's own archives in `history/` for the other two.
