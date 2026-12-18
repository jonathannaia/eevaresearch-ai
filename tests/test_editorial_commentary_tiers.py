"""Editorial-lane tier rules for commentary and filler (2026-12-18), all
seen in production's High/Early list that day. Headline only, editorial
lane only:

1. Personal-investing and market-wrap columns are Background.
2. Market-research report releases are Background.
3. Opinion, analysis, explainers, hobby projects and routine product
   lifecycle notes are never High (capped at Watchlist, shown as Early),
   unless the headline also reports a concrete company action with an
   amount.

A filing (EDGAR/DART/EDINET) or an issuer release is never touched, at
ingestion or by the repair."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from scripts import repair_editorial_commentary_tiers as repair
from src.data_access.daily_news.materiality_classification import (
    cap_commentary,
    classify_editorial_story,
    classify_issuer_story,
    commentary_hit,
    market_column_hit,
    reports_concrete_action,
    research_report_hit,
)
from src.data_access.daily_news.source_registry import SourceCategory
from src.models.daily_news_models import NewsMaterialityTier, SourceClass

HIGH = NewsMaterialityTier.HIGH_SIGNAL
WATCH = NewsMaterialityTier.WATCHLIST
BACKGROUND = NewsMaterialityTier.BACKGROUND
NEWS = SourceCategory.INDEPENDENT_NEWS
NOW = datetime(2026, 12, 18, 18, 30, tzinfo=timezone.utc)


# --- Rule 1: personal-investing and market-wrap columns ---------------

@pytest.mark.parametrize("headline, kind", [
    ("Constellation Energy is more than an AI power play. Why I'm buying the stock", "personal_investing"),
    ("IBM\u2019s transformation is creating a compelling opportunity for investors. Why I\u2019m buying",
     "personal_investing"),
    ("This chip stock could grow revenue to $90 billion by 2031. I'm buying it on sale", "personal_investing"),
    ("Sandisk has fallen hard. Here's why I'm betting on a bounce", "personal_investing"),
    ("3 AI stocks to buy before the year ends", "personal_investing"),
    ("Jim Cramer sees more upside for Nvidia stock with Jensen Huang back as CEO", "personal_investing"),
    ("Stocks making the biggest moves premarket: Nike, Micron, Progress Software & more", "market_wrap"),
    ("Here are Friday's biggest analyst calls: Anthropic, Nvidia, Tesla, Meta, SpaceX & more", "market_wrap"),
    ("Our top 10 things to watch in the stock market Friday", "market_wrap"),
    ("Dow falls 500 points as another comeback attempt fails with Nvidia hitting new low: Live updates",
     "market_wrap"),
    ("Seoul shares end nearly flat after Micron warning", "market_wrap"),
])
def test_rule1_columns_are_background(headline, kind):
    assert market_column_hit(headline) == kind
    tier, reasons = classify_editorial_story(headline, "Nvidia, Micron and Broadcom shares.", NEWS)
    assert tier is BACKGROUND
    assert reasons == (f"market_column:{kind}",)


@pytest.mark.parametrize("headline", [
    "Sen. Kevin Cramer says Nvidia CEO Jensen Huang is \u2018too cozy\u2019 with China",
    "Hanmi Semiconductor Chairman Buys 10 Billion Won of Company Shares",
    "SK hynix doubles daily buyback orders as shares slide",
    "AMD Shares Slide 8% on China Export-Control and Financing Concerns",
    "Micron announces $25 billion HBM packaging facility in New York state",
])
def test_rule1_leaves_company_news_alone(headline):
    assert market_column_hit(headline) is None


# --- Rule 2: market-research report releases ---------------------------

@pytest.mark.parametrize("headline, kind", [
    ("AI Infrastructure Market worth $651.00 billion by 2032 - Exclusive Report by MarketsandMarkets\u2122",
     "vendor"),
    ("Data Center Cooling Market Size to Reach USD 54.4 Billion by 2034, Growing at 12.6% CAGR "
     "| Fortune Business Insights\u2122", "vendor"),
    ("Switchgear Market to Hit USD 163.7 Billion by 2034 as AI Data Centers Meet the SF6 Ban: "
     "Maximize Market Research", "vendor"),
    ("Edge AI Chips Market Size, Share & Trends Analysis Report, 2026-2033", "market_forecast"),
    ("Data Center Liquid Cooling Market to Approach $30 Billion by 2030 as AI Infrastructure Scales",
     "market_forecast"),
    ("Photonics market growing at 9.1% CAGR through 2031", "market_forecast"),
])
def test_rule2_research_reports_are_background(headline, kind):
    assert research_report_hit(headline) == kind
    tier, reasons = classify_editorial_story(headline, "The market will grow to $651 billion.", NEWS)
    assert tier is BACKGROUND
    assert reasons == (f"research_report:{kind}",)


@pytest.mark.parametrize("headline", [
    "Samsung Raises HBM Market Share To 35%, Closing Gap With SK hynix To 9 Percentage Points",
    "Gap between SK, Samsung in HBM market share narrows to single digits",
    "Korea\u2019s Top Three Power Equipment Makers\u2019 Backlog Tops 44 Trillion Won",
    "IBM Targets $5 Billion Quantum Computing Backlog by 2030",
])
def test_rule2_leaves_company_news_alone(headline):
    assert research_report_hit(headline) is None


# --- Rule 3: commentary is never High ------------------------------------

@pytest.mark.parametrize("headline, kind", [
    ("Nvidia should do the chip sector a favor and cut its guidance, Klay\u2019s Aadil Ebrahim says", "opinion"),
    ("Op-ed: Trump\u2019s Nvidia board intervention put a price on national security", "opinion_label"),
    ("Strix Halo and Gorgon Halo are still scoring new design wins, but extra RAM can\u2019t fix AMD\u2019s "
     "compute gap", "analysis_or_explainer"),
    ("From AI compute to AI factory: what it takes to put ASUS AI POD with NVIDIA Vera Rubin NVL72 into "
     "production", "analysis_or_explainer"),
    ("HBM4 explained: why Nvidia needs Samsung and SK hynix", "analysis_or_explainer"),
    ("[Focus] A $30B Backlog: How Power Equipment Is Reshaping Korea\u2019s Export Engine",
     "analysis_label"),
    ("Dev's open-source program lets Nvidia and AMD GPUs share VRAM directly in one PC", "hobby_project"),
    ("Windows Server 2016, Win 10 LTSC 2021 reach end of support next month, says Microsoft",
     "product_lifecycle"),
])
def test_rule3_commentary_is_capped_at_early(headline, kind):
    assert commentary_hit(headline) == kind
    tier, reasons = cap_commentary(HIGH, ("quantified_change:revenue",), headline)
    assert tier is WATCH
    assert reasons == (f"commentary_cap:{kind}:quantified_change:revenue", "quantified_change:revenue")


def test_rule3_through_the_classifier_never_reaches_high():
    headline = "Nvidia should do the chip sector a favor and cut its guidance, Klay\u2019s Aadil Ebrahim says"
    excerpt = "Nvidia reported revenue of $57 billion, up 62%, and guided to $65 billion next quarter."
    tier, reasons = classify_editorial_story(headline, excerpt, NEWS)
    assert tier is WATCH
    assert reasons[0].startswith("commentary_cap:opinion:")


def test_rule3_never_lowers_early_or_background():
    headline = "Dev's open-source program lets Nvidia and AMD GPUs share VRAM directly in one PC"
    assert cap_commentary(WATCH, ("x",), headline) == (WATCH, ("x",))
    assert cap_commentary(BACKGROUND, ("x",), headline) == (BACKGROUND, ("x",))


@pytest.mark.parametrize("headline", [
    # A concrete company action with an amount keeps the tier.
    "Explained: why Samsung signed a $16.5 billion foundry contract with Tesla",
    "Intel should never have done it, but it cut 15,000 jobs anyway, analyst says",
    "What it takes to build a fab: Micron commits $100 billion to New York megafab",
    "Microsoft raises capex guidance to $120 billion as end of support for Windows 10 nears",
])
def test_rule3_concrete_action_with_an_amount_keeps_its_tier(headline):
    assert reports_concrete_action(headline)
    assert commentary_hit(headline) is None
    assert cap_commentary(HIGH, ("quantified_change:capex",), headline) == (HIGH, ("quantified_change:capex",))


@pytest.mark.parametrize("headline", [
    # An action word with no amount, or an amount with no action, is not enough.
    "Nvidia should do the chip sector a favor and cut its guidance, Klay\u2019s Aadil Ebrahim says",
    "Strix Halo and Gorgon Halo are still scoring new design wins, but extra RAM can\u2019t fix AMD\u2019s "
    "compute gap",
    "[Focus] A $30B Backlog: How Power Equipment Is Reshaping Korea\u2019s Export Engine",
])
def test_rule3_needs_both_an_action_and_an_amount(headline):
    assert not reports_concrete_action(headline)


@pytest.mark.parametrize("headline", [
    "Micron announces $25 billion HBM packaging facility in New York state",
    "Samsung to increase Texas investment to $133bn, add three more chip fabs to Taylor campus",
    "Nvidia halts China shipments of AI chips that comply with U.S. export rules, sources say",
    "Qualcomm puts Alphawave jobs on the chopping block a year after $2.4B takeover",
    "Halts review of Solidigm IPO",
])
def test_rule3_leaves_reported_events_alone(headline):
    assert commentary_hit(headline) is None


# --- Labels: an outlet's analysis or opinion label gets no exception ----

@pytest.mark.parametrize("headline, kind", [
    ("[Focus] TSMC\u2019s $22.6B Texas Bet Sets Up 2nm Showdown Next Door to Samsung", "analysis_label"),
    ("[Analysis] Samsung commits $40 billion to Pyeongtaek line 5", "analysis_label"),
    ("[Insight] SK hynix signs $8 billion HBM supply deal with Nvidia", "analysis_label"),
    ("Analysis: Micron invests $25 billion in a New York packaging plant", "analysis_label"),
    ("Op-ed: Intel's $8.9 billion government stake was a mistake", "opinion_label"),
])
def test_labelled_analysis_is_early_even_with_an_amount(headline, kind):
    assert reports_concrete_action(headline)
    assert commentary_hit(headline) == kind
    assert cap_commentary(HIGH, ("quantified_change:capex",), headline)[0] is WATCH


# --- Rule 3a: third-party estimates ---------------------------------------

@pytest.mark.parametrize("headline", [
    "Samsung Earnings Forecast Cut as Commodity Memory Prices Set to Decline Earlier",
    "Samsung Raises HBM Market Share To 35%, Closing Gap With SK hynix To 9 Percentage Points",
    "Goldman Sachs Cuts Samsung, SK hynix Price Targets by Up to 43%",
    "Goldman cuts Samsung price target to $80 on memory glut",
    "Samsung Electronics, SK hynix to maintain strong earnings even if AI investment slows: KIS",
    "Analysts expect Nvidia revenue to top $70 billion next quarter",
    "Micron downgraded by Bernstein on expected DRAM chip pricing peak",
    "TrendForce says RAM pricing will stabilize in 2027",
])
def test_rule3a_third_party_estimates_are_early(headline):
    assert commentary_hit(headline) == "third_party_estimate"
    assert cap_commentary(HIGH, ("quantified_change:revenue",), headline)[0] is WATCH


@pytest.mark.parametrize("headline", [
    # A company's own guidance change keeps its tier.
    "Micron cuts its revenue forecast to $8.7 billion as memory prices fall",
    "Broadcom beats on earnings and issues strong guidance as AI chip sales soar 245%",
    "Samsung lowers 2027 capex guidance to 50 trillion won",
    # A company's own upgrade is not a rating change.
    "Intel upgrades bundle CPU coolers for 14th-Gen CPUs",
    "SK hynix upgrades Japan operations to advance custom AI memory",
    # A company's deal with an amount, beside an analyst view.
    "SK hynix signs $8 billion HBM deal with Nvidia; analysts expect more orders",
    "Goldman Sachs to cut 1,800 jobs in annual review",
])
def test_rule3a_company_guidance_and_actions_keep_their_tier(headline):
    assert commentary_hit(headline) is None
    assert cap_commentary(HIGH, ("quantified_change:revenue",), headline)[0] is HIGH


def test_rule3a_company_guidance_cut_keeps_high_through_the_classifier():
    headline = "Micron cuts its revenue forecast to $8.7 billion as memory prices fall"
    excerpt = "Micron Technology cut its fiscal second-quarter revenue forecast to $8.7 billion."
    tier, reasons = classify_editorial_story(headline, excerpt, NEWS)
    assert not any(r.startswith("commentary_cap:") for r in reasons)
    assert cap_commentary(HIGH, reasons, headline) == (HIGH, reasons)


# --- Rule 3b: patents -----------------------------------------------------

@pytest.mark.parametrize("headline", [
    "LS Electric Secures U.S. Patent for Solid-State Transformer, Advancing North American AI Power Push",
    "Solidion Technology Granted a New US Patent on a Silane-free Silicon Anode Technology",
    "Samsung files patent for rollable OLED hinge",
    "Hanmi Semiconductor patent granted for TC bonder",
])
def test_rule3b_patents_are_early(headline):
    assert commentary_hit(headline) == "patent"


@pytest.mark.parametrize("headline", [
    "Japan's Furukawa Electric Sues LG Chem Over DDF Patent Infringement",
    "Netlist wins $303 million patent verdict against Samsung",
    "Qualcomm signs patent license agreement with Huawei",
])
def test_rule3b_patent_suits_verdicts_and_licences_stay(headline):
    assert commentary_hit(headline) is None


# --- Rule 3c: statement-only headlines --------------------------------------

@pytest.mark.parametrize("headline", [
    "China can have our AI chip hand-me-downs when we've outgrown them, says Uncle Sam's bean counter",
    "Broadcom thinks AI labs can\u2019t afford to run GPUs, because custom chips are more efficient",
    "Lutnick says smuggled Nvidia chips went from Dell and Supermicro to China",
    "AI infrastructure spending could hit a ceiling next year, JPMorgan Chase M&A chief says",
])
def test_rule3c_statement_only_is_early(headline):
    assert commentary_hit(headline) == "statement_only"
    assert cap_commentary(HIGH, ("credible_editorial_reporting:confirmed",), headline)[0] is WATCH


@pytest.mark.parametrize("headline", [
    "Intel says it will cut 1,000 jobs",
    "Nvidia says it has halted shipments of H20 chips to China",
    "Nvidia halts China shipments of AI chips that comply with U.S. export rules, sources say",
    "Oracle said it immediately sold Microsoft\u2019s abandoned GPUs",
    "SK hynix drops $45 billion NAND factory plan in upstate New York, sources say",
])
def test_rule3c_a_statement_that_announces_an_action_keeps_its_tier(headline):
    assert commentary_hit(headline) is None
    assert cap_commentary(HIGH, ("quantified_change:headcount",), headline)[0] is HIGH


def test_rule3c_says_it_will_cut_jobs_keeps_high_through_the_classifier():
    headline = "Intel says it will cut 1,000 jobs"
    tier, reasons = classify_editorial_story(headline, "Intel Corporation said it will cut 1,000 jobs.", NEWS)
    assert not any(r.startswith("commentary_cap:") for r in reasons)


# --- Rule 3d: race / rivalry framing ------------------------------------

@pytest.mark.parametrize("headline", [
    "Micron-Apple Alliance Tests Korea\u2019s Memory Crown",
    "Samsung Electro-Mechanics and LG Innotek Wage Expansion Race in Large-Area AI Substrates",
    "Samsung, LG Ramp Up AI Chip Substrate Investments in Race for Market Leadership",
    "Samsung and SK hynix head for HBM4 showdown",
])
def test_rule3d_race_framing_is_early(headline):
    assert commentary_hit(headline) == "competition_framing"


@pytest.mark.parametrize("headline", [
    "Samsung triples Texas chip investment to $133b in 2nm race with TSMC",
    "Broadcom wins proxy battle at VMware annual meeting",
    "Qualcomm loses legal battle with Arm over Nuvia licences",
])
def test_rule3d_an_action_with_an_amount_or_a_legal_battle_stays(headline):
    assert commentary_hit(headline) is None


# --- Never a filing, never an issuer release -----------------------------

def test_a_filing_source_is_never_touched_at_ingestion():
    # A regulator/filing source on the editorial lane is a primary
    # disclosure: no rule applies, whatever its headline says.
    headline = "Market worth $651.00 billion by 2032 - Exclusive Report by MarketsandMarkets"
    tier, reasons = classify_editorial_story(headline, headline, SourceCategory.OFFICIAL_FILING)
    assert not any(r.startswith(("research_report:", "market_column:", "commentary_cap:")) for r in reasons)
    headline = "Windows Server 2016 reaches end of support, SEC charges Microsoft"
    tier, reasons = classify_editorial_story(headline, headline, SourceCategory.REGULATOR)
    assert not any(r.startswith("commentary_cap:") for r in reasons)


def test_an_issuer_release_is_never_touched():
    headline = "Why I'm buying: Data Center Market worth $651 billion by 2032, explained"
    _tier, reasons = classify_issuer_story(headline, headline, SourceClass.OFFICIAL_COMPANY)
    assert not any(r.startswith(("research_report:", "market_column:", "commentary_cap:")) for r in reasons)


# --- Repair --------------------------------------------------------------

def _row(**overrides) -> dict:
    base = dict(
        id="editorial-x", publisher="CNBC", headline="", source_feed_id="cnbc-top-news-rss",
        published_at="2026-12-14T15:00:00+00:00", materiality_tier="High Signal",
        materiality_reasons=json.dumps(["quantified_change:revenue"]),
        matched_companies_json=json.dumps(["NVIDIA"]), status="published",
    )
    base.update(overrides)
    return base


@pytest.mark.parametrize("headline, old, new, rule, first", [
    ("Constellation Energy is more than an AI power play. Why I'm buying the stock", "Watchlist", "Background", 1,
     "market_column:personal_investing"),
    ("AI Infrastructure Market worth $651.00 billion by 2032 - Exclusive Report by MarketsandMarkets\u2122",
     "Watchlist", "Background", 2, "research_report:vendor"),
    ("Nvidia should do the chip sector a favor and cut its guidance, Klay\u2019s Aadil Ebrahim says",
     "High Signal", "Watchlist", 3, "commentary_cap:opinion:quantified_change:revenue"),
    ("Windows Server 2016, Win 10 LTSC 2021 reach end of support next month, says Microsoft",
     "High Signal", "Watchlist", 3, "commentary_cap:product_lifecycle:quantified_change:revenue"),
])
def test_repair_moves_each_rule(headline, old, new, rule, first):
    item = repair.repair_for(_row(headline=headline, materiality_tier=old))
    assert item is not None
    assert (item.old_tier, item.new_tier, item.rule) == (old, new, rule)
    assert item.new_reasons == (first, "quantified_change:revenue")
    assert item.companies_json == json.dumps(["NVIDIA"])


def test_repair_keeps_a_concrete_action_with_an_amount():
    headline = "Samsung triples Texas chip investment to $133b in 2nm race with TSMC"
    assert repair.repair_for(_row(headline=headline)) is None


def test_repair_caps_a_labelled_analysis_piece_even_with_an_amount():
    headline = "[Focus] TSMC\u2019s $22.6B Texas Bet Sets Up 2nm Showdown Next Door to Samsung"
    item = repair.repair_for(_row(headline=headline))
    assert (item.old_tier, item.new_tier, item.rule) == ("High Signal", "Watchlist", 3)
    assert item.new_reasons[0] == "commentary_cap:analysis_label:quantified_change:revenue"


@pytest.mark.parametrize("overrides", [
    # A filing, by id or by feed: never touched.
    dict(id="filing:dart:20261214000123", source_feed_id="filing-opendart",
         headline="Market worth $651 billion by 2032 - Exclusive Report by MarketsandMarkets"),
    dict(id="filing:edgar:0001045810-26-000101", source_feed_id="filing-sec-edgar",
         headline="Windows Server 2016 reaches end of support, says Microsoft"),
    dict(id="editorial-y", source_feed_id="filing-edinet", headline="Why I'm buying the stock"),
    # A registered regulator source: a primary disclosure.
    dict(source_feed_id="sec-press-releases-rss", headline="Windows Server 2016 reaches end of support"),
    # A suppressed duplicate: not shown.
    dict(status="suppressed", headline="Why I'm buying the stock"),
    # Already Background; Early commentary stays Early.
    dict(materiality_tier="Background", headline="Why I'm buying the stock"),
    dict(materiality_tier="Watchlist",
         headline="Dev's open-source program lets Nvidia and AMD GPUs share VRAM directly in one PC"),
    # Reported news.
    dict(headline="Micron announces $25 billion HBM packaging facility in New York state"),
])
def test_repair_leaves_alone(overrides):
    assert repair.repair_for(_row(**overrides)) is None


def test_repair_selects_no_filing_rows():
    assert "id NOT LIKE 'filing:%%'" in repair._SELECT
    assert "source_feed_id NOT LIKE 'filing-%%'" in repair._SELECT
    assert "daily_news_stories" not in repair._SELECT


def test_repair_lists_an_untiered_row_and_never_writes_it():
    item = repair.repair_for(_row(headline="Why I'm buying the stock", materiality_tier=None))
    assert item is not None and item.old_tier is None and item.new_tier is None


def test_repair_window_is_thirty_days():
    old = _row(id="editorial-old", headline="Why I'm buying the stock", materiality_tier="Watchlist",
               published_at="2026-11-17T00:00:00+00:00")
    new = _row(id="editorial-new", headline="Why I'm buying the stock", materiality_tier="Watchlist",
               published_at="2026-11-20T00:00:00+00:00")
    assert [r.story_id for r in repair.plan([old, new], NOW)] == ["editorial-new"]


def test_repair_is_a_no_op_on_its_own_output():
    headline = "Nvidia should do the chip sector a favor and cut its guidance, Klay\u2019s Aadil Ebrahim says"
    first = repair.repair_for(_row(headline=headline))
    second = repair.repair_for(_row(
        headline=headline, materiality_tier=first.new_tier, materiality_reasons=json.dumps(list(first.new_reasons)),
    ))
    assert second is None


class _Result:
    def __init__(self, rowcount=1):
        self.rowcount = rowcount


class _FakeConnection:
    def __init__(self, update_rowcount=1):
        self.writes, self.committed, self.rolled_back, self._rowcount = [], False, False, update_rowcount

    def execute(self, sql, params=None):
        text = " ".join(sql.split())
        self.writes.append((text, params))
        return _Result(self._rowcount if text.startswith("UPDATE") else 1)

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True


def test_apply_writes_a_guarded_update_and_one_revision_row_each():
    item = repair.repair_for(_row(
        headline="Dev's open-source program lets Nvidia and AMD GPUs share VRAM directly in one PC",
    ))
    conn = _FakeConnection()
    assert repair.apply(conn, [item], "2026-12-18T19:00:00+00:00") == 1
    (update, update_params), (insert, insert_params) = conn.writes
    assert update.startswith("UPDATE editorial_stories SET materiality_tier = %s, materiality_reasons = %s")
    assert "materiality_tier IS NOT DISTINCT FROM %s AND materiality_reasons IS NOT DISTINCT FROM %s" in update
    assert update_params[0] == "Watchlist" and update_params[2:] == (
        "editorial-x", "High Signal", json.dumps(["quantified_change:revenue"]),
    )
    assert insert.startswith("INSERT INTO editorial_story_revisions")
    assert insert_params[2:] == (
        "High Signal", "Watchlist", json.dumps(["NVIDIA"]), json.dumps(["NVIDIA"]),
        repair.REPAIR_REASON, repair.REVISION_SOURCE, json.dumps(["quantified_change:revenue"]),
    )
    assert conn.committed


def test_apply_aborts_and_writes_nothing_when_a_row_changed():
    item = repair.repair_for(_row(headline="Why I'm buying the stock", materiality_tier="Watchlist"))
    conn = _FakeConnection(update_rowcount=0)
    with pytest.raises(RuntimeError, match="changed since it was read"):
        repair.apply(conn, [item], "2026-12-18T19:00:00+00:00")
    assert conn.rolled_back and not conn.committed


def test_main_refuses_without_a_database(monkeypatch, capsys):
    class _Settings:
        state_db_url = ""
    monkeypatch.setattr(repair, "get_settings", lambda: _Settings())
    assert repair.main([]) == 2
    assert "Refusing to run" in capsys.readouterr().err
