# OSM newcomer cohorts before and after generative AI

Code and aggregate results for the exploratory OpenStreetMap analysis in
*The Commons That Feed AI: Platform Disintermediation, Scarcity of Care and Systemic Risk*
(Section 7.4).

The analysis uses only the public OSM changeset dump. It measures, for each monthly
cohort of first-time contributors:

- **activation**: the month of a user's first changeset;
- **retention**: the share of the cohort with at least one changeset in the window
  [d, d+30), [d, d+90) or [d, d+180) days after the first one, where d is the
  first-changeset date (only cohorts whose window is fully observed);
- **entry pathway**: inferred from the editor and hashtags of the first changeset.

It then fits an interrupted time series with month-of-year dummies and a break at
December 2022 (first full month after ChatGPT's public release), plus a placebo
break at December 2018 fitted on 2015-01 to 2020-02 only.

## Entry pathways

| pathway | rule (first changeset) |
|---|---|
| `organized` | comment or hashtags mention HOT, Missing Maps, Tasking Manager or #mapathon |
| `web_id` | created with iD (and not organized) |
| `rapid` | created with Rapid/RapiD (AI-assisted web editor) |
| `mobile` | StreetComplete (incl. SCEE), Every Door, Organic Maps, CoMaps, OsmAnd, Vespucci, Go Map!!, MapComplete |
| `mapsme` | MAPS.ME, kept separate because it inflates 2016-2019 |
| `corporate` | any changeset from a corporate editing host or hashtag, or a username in `corporate_users.txt` |
| `josm` | JOSM |
| `other` | everything else |

Bots (`bot=yes`) are excluded. Corporate accounts are flagged and excluded from the
"community" series.

`corporate_users.txt` lists 1,955 usernames from the team lists that companies
publish under the OSM Organised Editing Guidelines (51 company pages in the OSM wiki
category *Organised Editing Teams*, plus the GitHub team lists of Apple, Mapbox, Lyft,
Microsoft and Expedia). Humanitarian, academic, government and community teams are
not included. Amazon, TomTom, Meta and Uber publish no usable list; Amazon and TomTom
are partly caught through hosts and hashtags. The approach follows Anderson, Sarkar
and Palen (2019), *Corporate editors in the evolving landscape of OpenStreetMap*,
ISPRS IJGI 8(5): 232.

## Reproduce

Requires Python 3.10+, about 6 GB for the dump and a few hours for the parse.

```bash
bash run.sh            # runs in the background; follow with: tail -f run.log
```

or step by step:

```bash
pip install -r requirements.txt
wget https://planet.openstreetmap.org/planet/changesets-latest.osm.bz2
python osm_newcomer_cohorts.py parse changesets-latest.osm.bz2 users.parquet
python osm_newcomer_cohorts.py analyse users.parquet results/ \
    --start 2015-01 --break 2022-12 --dump-date YYYY-MM-DD
```

The results in `results/` come from the dump of 3 December 2026.

## Results (`results/`)

- `new_contributors_by_month.csv`: new contributors per month, total and by pathway.
- `retention_by_month.csv`: 30/90/180-day retention per cohort, total and by pathway.
- `its_summary.txt`: level and slope change at the break for the total and each
  pathway (HAC confidence intervals), the same model on 90-day retention, and the
  placebo.
- `top_first_editors_by_year.csv`: most frequent first-changeset editors per year and
  pathway.
- `osm_newcomers.png`: new contributors by pathway and retention.

## Data protection

The intermediate file `users.parquet` holds one row per OSM account, including the
pseudonymous username. It is used only to classify accounts and is **not**
distributed. All published results are aggregates; no individual contributor is
reported.

## Limits

Only accounts that edited at least once are visible, not sign-ups without edits.
The pathway is inferred from the first changeset. The design is descriptive: a
change after December 2022 is compatible with an effect of AI-mediated access but
does not isolate it from new editor releases, the end of pandemic-era mapathons,
single-campaign apps or corporate editing. The placebo break also shows a large
shift, which is why the paper treats these results as exploratory.

## Licences

- Code: MIT (see `LICENSE`).
- `corporate_users.txt`: compiled from the OpenStreetMap Wiki (CC BY-SA 2.0) and the
  linked GitHub wiki pages.
- `results/`: derived from OpenStreetMap data, © OpenStreetMap contributors, ODbL 1.0.
