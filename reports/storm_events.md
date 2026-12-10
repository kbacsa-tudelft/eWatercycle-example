# Storm surge events 2018–2023 (candidates for Phase 5 storm runs)

Source: Rijkswaterstaat storm surge reports (*stormvloedrapporten*, SR96–SR101, in Dutch),
index: https://open.rijkswaterstaat.nl/open-overheid/onderzoeksrapporten/%40257220/stormvloedrapporten-kust-benedenrivieren/.
Times in the reports are MET (UTC+1). The reports tabulate Zeeland data for Vlissingen and
Roompot Buiten only. The peak level and time at both gauges for all six events match our
master `/stations` data exactly (checked 2026-12-02); the other gauges below are from the master.

"Scheve opzet" = observed minus astronomical high water. Frequencies: times per 100 years.

| Report | Event | Vlissingen peak (m NAP, MET) | Roompot Buiten peak | Surge (scheve opzet) Vlissingen / Roompot | Oosterscheldekering (OSK) | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| [SR96](https://open.rijkswaterstaat.nl/publish/pages/182150/stormvloedrapport_96_van_3_en_4_januari_2018.pdf) | 3–4 Jan 2018, westerly storm + spring tide | 3.60, 3 Jan 14:30 | 3.00, 14:00 | 0.90 / 0.91 m | Closure started 3 Jan 11:55 | All Dutch barriers closed (a first); alarm level for the Schelde sector |
| [SR97](https://open.rijkswaterstaat.nl/publish/pages/182151/stormvloedrapport_97_van_8_en_9_januari_2019.pdf) | 8–9 Jan 2019, NW storm + spring tide | 3.26, 8 Jan 15:40 | 2.83, 15:30 | 0.99 / 1.11 m | **Not closed** | Only event without an OSK closure |
| [SR98](https://open.rijkswaterstaat.nl/publish/pages/182215/stormvloedrapport_98_van_9_tot_12_februari_2020.pdf) | Ciara, 9–12 Feb 2020 (six storm tides) | 3.59, 10 Feb 14:40 | 3.11, 14:10 | 0.96 / 1.12 m | Closed 10 Feb, shortly after 12:00 | Highest Vlissingen level of the set |
| [SR99](https://open.rijkswaterstaat.nl/publish/pages/182216/stormvloedrapport_99_van_29_tm_31_januari_2022.pdf) | Malik and Corrie, 29–31 Jan 2022 | 3.57, 31 Jan 13:40 | 3.24, 13:20 | 1.27 / 1.52 m (Roompot: 13 per 100 yr) | Closed 31 Jan 10:25 | Report: closure raised Roompot ~0.15 m (pile-up against the barrier) |
| [SR100](https://open.rijkswaterstaat.nl/publish/pages/182214/stormvloedrapport_100_van_18_tm_21_februari_2022.pdf) | Eunice and Franklin, 18–21 Feb 2022 | 3.54, 21 Feb 05:00 | 3.11, 05:20 | 1.19 / 1.40 m | Closed for the morning high water of 21 Feb (no time given) | |
| [SR101](https://open.rws.nl/publish/pages/195559/stormvloedrapport_101_van_21_en_22_december_2023_storm_pia_.pdf) | Pia, 21–22 Dec 2023 (neap tide) | 3.48, 21 Dec 21:50 | 3.27, 21:00 | 1.66 / 1.85 m (Vlissingen: 6 per 100 yr) | Closed (no time given) | Largest Zeeland surge of the set; all Dutch barriers closed |

Not covered by a full report: Dennis (16–17 Feb 2020, short bulletin only) and Ciarán
(2 Nov 2023, no report or bulletin). No full reports for 2021.

Peak water level at the other gauges (master, m NAP):

| Event | Terneuzen | Hansweert | Bath | Cadzand | Westkapelle | Brouwershavense Gat | Stavenisse |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Jan 2018 | 3.96 | 4.17 | 4.64 | 3.41 | 3.24 | 2.56 | 2.36 |
| Ciara 2020 | 3.86 | 4.09 | 4.42 | 3.36 | 3.26 | 2.65 | 2.93 |
| Corrie 2022 | 3.91 | 4.15 | 4.46 | 3.34 | 3.27 | 3.00 | 2.66 |
| Pia 2023 | 3.79 | 3.99 | 4.23 | 3.30 | 3.21 | 2.93 | 2.13 |

Stavenisse lies inside the Oosterschelde: its low peaks show the barrier closures.

## Recommendation (owner to confirm, spec section 8)

1. **Pia, 21–22 Dec 2023**: the largest surge, surge-dominated at neap tide.
2. **Corrie, 29 Jan–1 Feb 2022**: the rarest Roompot surge, with a documented OSK closure time.
3. **Ciara, 9–12 Feb 2020**: several days of storm tides around spring tide, the highest Vlissingen level.

**Model limitation:** the SFINCS case has no Oosterscheldekering, so for events with a closure
(all except January 2019) the model's Oosterschelde gauges (Stavenisse, and partly Roompot)
cannot be compared with observations. The Western Scheldt and coastal gauges are unaffected.
**January 2019 (SR97)** is the only event without a closure; it is a fair test of the whole
model, at a lower surge.
