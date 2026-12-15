#!/usr/bin/env python3
"""
OSM newcomer cohorts: activation and retention before/after generative AI.

Implements the Mechanism A indicators of "The Commons That Feed AI" (Section 7.1)
for OpenStreetMap, using only the public changeset dump:

  activation  = first changeset of a user (month of first contribution)
  retention   = share of a monthly cohort with any changeset >= 30 / 90 / 180 days
                after their first one (computed only for cohorts whose window is
                fully observed)
  pathway     = entry channel inferred from the FIRST changeset:
                  organized  : comment/hashtags mention HOT, Missing Maps, Tasking Manager, #mapathon
                  web_id     : created_by iD (and not organized)
                  mobile     : StreetComplete (incl. SCEE), Every Door, Organic Maps, CoMaps, OsmAnd, Vespucci, Go Map!!, MapComplete
                  mapsme     : MAPS.ME (kept separate: it inflates 2016-2019)
                  rapid      : Rapid / RapiD (AI-assisted web editor: Meta road predictions, ML building footprints)
                  corporate  : (set in analyse) any changeset from a corporate editing host, or username
                               listed in corporate_users.txt (published Organised Editing team lists)
                  josm       : JOSM
                  other

It then fits a segmented (interrupted) time-series model on the monthly number
of new contributors, with month-of-year dummies and a break at a chosen date
(default 2022-12, first full month after ChatGPT's public release).

Usage
-----
  # 1. download the changeset dump (about 5-6 GB, bz2), e.g.:
  #    https://planet.openstreetmap.org/planet/changesets-latest.osm.bz2
  # 2. pass 1: parse the dump into a compact per-user table (takes a few hours)
  python osm_newcomer_cohorts.py parse changesets-latest.osm.bz2 users.parquet
  # 3. pass 2: cohorts, retention, ITS model, figures
  python osm_newcomer_cohorts.py analyse users.parquet out/ --start 2015-01 --break 2022-12

Requirements: pip install osmium pandas pyarrow statsmodels matplotlib

Caveats (state them in the paper)
---------------------------------
- Only contributing accounts are visible; registrations without edits are not.
- Bots and imports are not filtered beyond excluding users whose first changeset
  has bot=yes; organized/corporate editing is only partly captured by hashtags.
- Pathway is inferred from the first changeset only.
- The design is descriptive: a break in 2022-12 is consistent with, not proof of,
  an AI effect (other changes: editor releases, pandemic-era mapathons, etc.).
"""
import argparse
import os
import re
import sys
from datetime import datetime, timezone

ORGANIZED = re.compile(r"hotosm|missingmaps|missing maps|tasking ?manager|tasks\.hotosm|#mapathon|#maproulette|#youthmappers", re.I)
MAPSME = re.compile(r"maps\.me", re.I)
# hosts of corporate editing tools (e.g. map-correction-rapid.corp.amazon.com); counted on ANY changeset
CORP_HOST = re.compile(r"\bcorp\.|amazon|\bapple\b|kaart|\bgrab|lyft|tomtom|telenav|stackbox|\bbolt\b|\bola\b|digitalegg|mapup", re.I)
# hashtags declared on corporate Organised Editing pages (OSM wiki, Dec 2026); counted on ANY changeset
CORP_TAG = re.compile(r"#(amap|adt|blx|kontur|ola|digilu|madlanmapping|mapycom|mapycz|mapy|ozongeo|reperfectit|stackbox|tt_mapfeedback|tt_events|komoot|swiggy)(?![\w-])", re.I)


def is_corp(tags) -> bool:
    if CORP_HOST.search(tags.get("host", "")):
        return True
    return bool(CORP_TAG.search(f'{tags.get("hashtags", "")} {tags.get("comment", "")}'))


MOBILE = re.compile(r"streetcomplete|scee|every ?door|organic ?maps|comaps|osmand|vespucci|go ?map!!|osmgo|mapcomplete", re.I)


def classify(created_by: str, comment: str, hashtags: str) -> str:
    text = f"{comment} {hashtags}"
    if ORGANIZED.search(text):
        return "organized"
    cb = created_by or ""
    if cb.lower().startswith("id ") or cb.lower() == "id" or cb.lower().startswith("id/"):
        return "web_id"
    if cb.lower().startswith("rapid"):
        return "rapid"
    if MAPSME.search(cb):
        return "mapsme"
    if MOBILE.search(cb):
        return "mobile"
    if "josm" in cb.lower():
        return "josm"
    return "other"


# --------------------------------------------------------------------------- parse
def parse(dump_path: str, out_path: str) -> None:
    import osmium
    import pandas as pd

    # uid -> [first_ts, last_ts, n_changesets, n_changes, pathway, first_is_bot, first_created_by, r30, r90, r180,
    #         user, first_host, first_hashtags, n_corp_cs (changesets with corporate host or hashtag)]
    # r<d> = at least one changeset between d and d+90 days after the first one (fixed window, so
    # cohorts are comparable regardless of how long they have been observed).
    # The dump is ordered by changeset id, i.e. roughly chronologically, so the first changeset
    # seen for a user is (almost always) their first.
    users = {}
    D = 86400
    WIN = ((30, 7), (90, 8), (180, 9))

    class H(osmium.SimpleHandler):
        def __init__(self):
            super().__init__()
            self.n = 0

        def changeset(self, c):
            self.n += 1
            if self.n % 5_000_000 == 0:
                print(f"  {self.n:,} changesets, {len(users):,} users", file=sys.stderr)
            if c.uid == 0:  # anonymous (pre-2009) changesets
                return
            uid = c.uid
            ts = int(c.created_at.timestamp())
            nch = c.num_changes
            u = users.get(uid)
            if u is None:
                tags = c.tags
                cb = tags.get("created_by", "")
                host = tags.get("host", "")
                users[uid] = [ts, ts, 1, nch,
                              classify(cb, tags.get("comment", ""), tags.get("hashtags", "")),
                              tags.get("bot", "") == "yes", cb[:40], False, False, False,
                              c.user, host[:80], tags.get("hashtags", "")[:120],
                              1 if is_corp(tags) else 0]
            else:
                if is_corp(c.tags):
                    u[13] += 1
                host = c.tags.get("host", "")
                delta = ts - u[0]
                for d, k in WIN:
                    if d * D <= delta < (d + 90) * D:
                        u[k] = True
                if ts < u[0]:
                    tags = c.tags
                    u[0] = ts
                    cb = tags.get("created_by", "")
                    u[4] = classify(cb, tags.get("comment", ""), tags.get("hashtags", ""))
                    u[5] = tags.get("bot", "") == "yes"
                    u[6] = cb[:40]
                    u[11] = host[:80]
                    u[12] = tags.get("hashtags", "")[:120]
                if ts > u[1]:
                    u[1] = ts
                u[2] += 1
                u[3] += nch

    print(f"Parsing {dump_path} ...", file=sys.stderr)
    H().apply_file(dump_path)
    df = pd.DataFrame.from_dict(users, orient="index",
                                columns=["first_ts", "last_ts", "n_changesets", "n_changes", "pathway", "first_is_bot",
                                         "first_created_by", "r30", "r90", "r180",
                                         "user", "first_host", "first_hashtags", "n_corp_cs"])
    df.index.name = "uid"
    df.to_parquet(out_path) if out_path.endswith(".parquet") else df.to_csv(out_path)
    print(f"Wrote {len(df):,} users to {out_path}", file=sys.stderr)


# --------------------------------------------------------------------------- analyse
def analyse(users_path: str, out_dir: str, start: str, brk: str, dump_date: str | None) -> None:
    import numpy as np
    import pandas as pd
    import statsmodels.formula.api as smf
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    os.makedirs(out_dir, exist_ok=True)
    df = pd.read_parquet(users_path) if users_path.endswith(".parquet") else pd.read_csv(users_path, index_col=0)
    df = df[~df["first_is_bot"].astype(bool)]
    # Rapid as its own pathway even for tables parsed before it existed
    if "first_created_by" in df.columns:
        df.loc[df["first_created_by"].fillna("").str.lower().str.startswith("rapid") & (df["pathway"] == "other"), "pathway"] = "rapid"
    # Corporate (paid) editors: any changeset from a corporate editing host, or a username on the
    # published team lists (corporate_users.txt next to this script, one OSM username per line).
    corp = pd.Series(False, index=df.index)
    for c in ("n_corp_cs", "n_corp_host"):
        if c in df.columns:
            corp |= df[c].fillna(0) > 0
    lst = os.path.join(os.path.dirname(os.path.abspath(__file__)), "corporate_users.txt")
    if "user" in df.columns and os.path.exists(lst):
        names = {l.strip().lower() for l in open(lst, encoding="utf-8") if l.strip() and not l.startswith("#")}
        corp |= df["user"].fillna("").str.lower().isin(names)
        print(f"corporate_users.txt: {len(names):,} names", file=sys.stderr)
    df.loc[corp, "pathway"] = "corporate"
    print(f"corporate editors flagged: {int(corp.sum()):,}", file=sys.stderr)
    df["first"] = pd.to_datetime(df["first_ts"], unit="s", utc=True)
    df["last"] = pd.to_datetime(df["last_ts"], unit="s", utc=True)
    end = pd.Timestamp(dump_date, tz="UTC") if dump_date else df["last"].max()
    df["cohort"] = df["first"].dt.tz_localize(None).dt.to_period("M")
    fixed = "r90" in df.columns
    span = (df["last"] - df["first"]).dt.days
    for d in (30, 90, 180):
        # fixed window [d, d+90) if available; otherwise legacy "any activity after d days"
        df[f"ret{d}"] = df[f"r{d}"].astype(bool) if fixed else span >= d

    start_p, last_full = pd.Period(start, "M"), (end - pd.Timedelta(days=1)).tz_localize(None).to_period("M") - 1
    df = df[(df["cohort"] >= start_p) & (df["cohort"] <= last_full)]

    # monthly cohorts by pathway
    cnt = df.groupby(["cohort", "pathway"]).size().unstack(fill_value=0)
    cnt["total"] = cnt.sum(axis=1)
    cnt.to_csv(os.path.join(out_dir, "new_contributors_by_month.csv"))
    if "first_created_by" in df.columns:
        ed = (df.assign(year=df["cohort"].dt.year, editor=df["first_created_by"].str.replace(r"[\s/]?[\d.]+.*$", "", regex=True))
                .groupby(["year", "pathway", "editor"]).size().rename("n").reset_index()
                .sort_values(["year", "pathway", "n"], ascending=[True, True, False])
                .groupby(["year", "pathway"]).head(8))
        ed.to_csv(os.path.join(out_dir, "top_first_editors_by_year.csv"), index=False)

    # retention (only cohorts whose full window is observed)
    rows = []
    for d in (30, 90, 180):
        # keep whole cohorts only: the last day of the cohort month plus the window must be observed
        cohort_end = df["cohort"].dt.end_time.dt.tz_localize("UTC")
        ok = df[cohort_end + pd.Timedelta(days=d + (90 if fixed else 0)) <= end]
        r = ok.groupby("cohort")[f"ret{d}"].mean().rename(f"ret{d}")
        rp = ok.groupby(["cohort", "pathway"])[f"ret{d}"].mean().unstack().add_prefix(f"ret{d}_")
        rows += [r, rp]
    ret = pd.concat(rows, axis=1)
    ret.to_csv(os.path.join(out_dir, "retention_by_month.csv"))

    # interrupted time series on log(new contributors)
    s = cnt["total"].to_frame("n")
    s["t"] = np.arange(len(s))
    s["month"] = s.index.month
    bp = pd.Period(brk, "M")
    s["post"] = (s.index >= bp).astype(int)
    s["t_post"] = np.where(s["post"] == 1, s["t"] - s.loc[s.index >= bp, "t"].min(), 0)
    s["log_n"] = np.log(s["n"])
    # pandemic-era mapathon surge (Mar 2020 - Dec 2021) as a control, so the pre-break
    # level is not inflated by an exceptional period
    covid_idx = (s.index >= pd.Period("2020-03", "M")) & (s.index <= pd.Period("2021-12", "M"))
    s["covid"] = covid_idx.astype(int)
    models = {}
    lines = []
    for name, y in [("total_new_contributors", "log_n")] + \
                   [(f"pathway_{p}", None) for p in ["web_id", "rapid", "mobile", "mapsme", "organized", "corporate", "josm", "other"] if p in cnt]:
        dat = s.copy()
        if y is None:
            p = name.replace("pathway_", "")
            dat["y"] = np.log(cnt[p].clip(lower=1))
            y = "y"
        m = smf.ols(f"{y} ~ t + post + t_post + covid + C(month)", data=dat).fit(cov_type="HAC", cov_kwds={"maxlags": 12})
        models[name] = m
        lines.append(f"== {name} (log scale; break {brk}) ==")
        for k in ("t", "post", "t_post"):
            lines.append(f"  {k:7s} coef={m.params[k]: .4f}  95% CI [{m.conf_int().loc[k,0]: .4f}, {m.conf_int().loc[k,1]: .4f}]  p={m.pvalues[k]:.3f}")
        lines.append(f"  -> level change at break: {100*(np.exp(m.params['post'])-1):+.1f}%; "
                     f"slope change: {100*(np.exp(12*m.params['t_post'])-1):+.1f}% per year\n")
    # retention ITS (90 days)
    if "ret90" in ret:
        rr = ret["ret90"].dropna().to_frame("r").join(s[["t", "month", "post", "t_post", "covid"]], how="inner")
        m = smf.ols("r ~ t + post + t_post + covid + C(month)", data=rr).fit(cov_type="HAC", cov_kwds={"maxlags": 12})
        lines.append(f"== 90-day retention share (break {brk}) ==")
        for k in ("t", "post", "t_post"):
            lines.append(f"  {k:7s} coef={m.params[k]: .4f}  95% CI [{m.conf_int().loc[k,0]: .4f}, {m.conf_int().loc[k,1]: .4f}]  p={m.pvalues[k]:.3f}")
    # placebo: fake break at 2018-12, fitted on 2015-01..2020-02 only (no pandemic, no GenAI)
    pl = s[s.index <= pd.Period("2020-02", "M")].copy()
    if len(pl) > 36 and pd.Period("2018-12", "M") in pl.index:
        pb = pd.Period("2018-12", "M")
        pl["post"] = (pl.index >= pb).astype(int)
        pl["t_post"] = np.where(pl["post"] == 1, pl["t"] - pl.loc[pl.index >= pb, "t"].min(), 0)
        m = smf.ols("log_n ~ t + post + t_post + C(month)", data=pl).fit(cov_type="HAC", cov_kwds={"maxlags": 12})
        lines.append("== placebo: total new contributors, fake break 2018-12 (data 2015-01..2020-02) ==")
        lines.append(f"  post    coef={m.params['post']: .4f}  p={m.pvalues['post']:.3f}  -> level change {100*(np.exp(m.params['post'])-1):+.1f}%")
    summary = "\n".join(lines)
    with open(os.path.join(out_dir, "its_summary.txt"), "w") as f:
        f.write(f"Users analysed: {len(df):,}; cohorts {start_p}..{last_full}; data end {end.date()}\n\n{summary}\n")
    print(summary)

    # figures
    fig, ax = plt.subplots(2, 1, figsize=(9, 7), sharex=True)
    x = cnt.index.to_timestamp()
    for p in [c for c in ["web_id", "rapid", "mobile", "mapsme", "organized", "corporate", "josm", "other"] if c in cnt]:
        ax[0].plot(x, cnt[p], label=p, lw=1.2)
    ax[0].plot(x, cnt["total"], color="black", lw=2, label="total")
    ax[0].axvline(bp.to_timestamp(), color="grey", ls="--", lw=1)
    ax[0].set_ylabel("New contributors per month")
    ax[0].legend(ncol=3, fontsize=8, frameon=False)
    for d in (30, 90, 180):
        if f"ret{d}" in ret:
            ax[1].plot(ret.index.to_timestamp(), 100 * ret[f"ret{d}"], label=f"{d} days")
    ax[1].axvline(bp.to_timestamp(), color="grey", ls="--", lw=1)
    ax[1].set_ylabel("Cohort still active after (%)")
    ax[1].legend(fontsize=8, frameon=False)
    for a in ax:
        a.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(os.path.join(out_dir, "osm_newcomers.png"), dpi=200)
    print(f"Outputs written to {out_dir}", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p1 = sub.add_parser("parse"); p1.add_argument("dump"); p1.add_argument("out")
    p2 = sub.add_parser("analyse"); p2.add_argument("users"); p2.add_argument("out_dir")
    p2.add_argument("--start", default="2015-01"); p2.add_argument("--break", dest="brk", default="2022-12")
    p2.add_argument("--dump-date", default=None, help="YYYY-MM-DD of the dump (default: latest changeset)")
    a = ap.parse_args()
    if a.cmd == "parse":
        parse(a.dump, a.out)
    else:
        analyse(a.users, a.out_dir, a.start, a.brk, a.dump_date)


if __name__ == "__main__":
    main()
