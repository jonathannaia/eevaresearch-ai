"""Planned Taiwan coverage: TWSE- and TPEx-listed company identities.

Step T3 of the Taiwan build plan (design/research/taiwan-coverage.md,
sections 8 and 9). Identities only. No source is enabled for any of
these companies: no OpenAPI client exists, nothing is scanned, ingested
or published, and no worker reads this module. Every entry is PLANNED.

WHY A MODULE OF ITS OWN. `issuer_registry.SEED_ISSUERS` is the scanned
universe and `DISCOVERY_STUBS` feeds news aliases, company discovery and
the agent tools. Adding these companies to either would start treating
them as covered (news tagged with them, Company pages, scans). Only the
Coverage page reads this module, to list Taiwan as a market whose
companies are all "Being added". A test pins that nothing else imports
it.

WHAT EACH ENTRY HOLDS.
- The key is the stock code. A company that moves between TPEx and
  TWSE keeps its code, so `issuer_id` ("tw:<code>") does not name the
  market; `market_history` does.
- `market_history` holds what the exchanges' own company-basics data
  confirms: the current market and its listing date (TWSE 上市日期,
  TPEx DateOfListing). An earlier market is not recorded unless an
  official source shows it; an empty past is "not known", not "none".
- `official_chinese_name`, `official_english_short_name` and
  `registered_country_as_filed` are copied from that data (the English
  short name with the exchanges' full-width padding trimmed). The
  exchanges publish no full English legal name, so none is given.
- `display_name` is ours: a reviewed English name for pages. It is not
  presented as the company's legal name.
- `sector` and `supply_chain_layers` are our classification, for admin
  views and future filtering.

Every code, market, name and listing date is checked against the saved
company-basics rows (tests/fixtures/taiwan/company_basics_20270102.json)
by tests/test_taiwan_issuers.py; a wrong market or name fails it.

The rationale for each company ("why it is on the list") is deliberately
not in this module: it is our unverified opinion, kept in the research
document and the T3 pull request for review, and never shown to
customers.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import Enum


class TaiwanMarket(str, Enum):
    TWSE = "TWSE"  # Taiwan Stock Exchange (上市)
    TPEX = "TPEx"  # Taipei Exchange (上櫃)


#: The only coverage state a Taiwan entry has until a source is live.
PLANNED = "Planned"

VERIFIED_AGAINST = {
    TaiwanMarket.TWSE: "TWSE OpenAPI company basics (t187ap03_L), saved 2027-01-02",
    TaiwanMarket.TPEX: "TPEx OpenAPI company basics (mopsfin_t187ap03_O), saved 2027-01-02",
}


@dataclass(frozen=True)
class MarketListing:
    market: TaiwanMarket
    listed_on: date  # the exchange's own listing date for this market


@dataclass(frozen=True)
class TaiwanIssuer:
    stock_code: str
    market_history: tuple[MarketListing, ...]
    official_chinese_name: str
    official_english_short_name: str
    display_name: str
    sector: str
    supply_chain_layers: tuple[str, ...]
    registered_country_as_filed: str | None = None  # e.g. "KY 開曼群島" for a -KY issuer
    #: The issuer_id of the same company in another registry, where it
    #: is already tracked through another source (TSMC via SEC EDGAR).
    same_company_as: str | None = None
    coverage_state: str = PLANNED

    @property
    def issuer_id(self) -> str:
        return f"tw:{self.stock_code}"

    @property
    def market(self) -> TaiwanMarket:
        return self.market_history[-1].market

    @property
    def verified_against(self) -> str:
        return VERIFIED_AGAINST[self.market]


def _entry(
    code: str,
    market: TaiwanMarket,
    listed_on: str,
    chinese_name: str,
    english_short_name: str,
    display_name: str,
    sector: str,
    layers: tuple[str, ...],
    *,
    registered: str | None = None,
    same_company_as: str | None = None,
) -> TaiwanIssuer:
    return TaiwanIssuer(
        stock_code=code,
        market_history=(MarketListing(market, date.fromisoformat(listed_on)),),
        official_chinese_name=chinese_name,
        official_english_short_name=english_short_name,
        display_name=display_name,
        sector=sector,
        supply_chain_layers=layers,
        registered_country_as_filed=registered,
        same_company_as=same_company_as,
    )


_TWSE = TaiwanMarket.TWSE
_TPEX = TaiwanMarket.TPEX
_KY = "KY 開曼群島"

#: The 40 companies of design/research/taiwan-coverage.md section 8, in
#: that section's order.
PLANNED_TAIWAN_ISSUERS: tuple[TaiwanIssuer, ...] = (
    _entry("2330", _TWSE, "1994-09-05", "台灣積體電路製造股份有限公司", "TSMC",
           "Taiwan Semiconductor Manufacturing (TSMC)", "Foundry", ("semiconductor-foundry", "advanced-packaging"),
           same_company_as="edgar:TSM"),
    _entry("2303", _TWSE, "1985-07-16", "聯華電子股份有限公司", "UMC",
           "United Microelectronics (UMC)", "Foundry", ("semiconductor-foundry",)),
    _entry("5347", _TPEX, "1998-03-25", "世界先進積體電路股份有限公司", "VIS",
           "Vanguard International Semiconductor (VIS)", "Foundry", ("semiconductor-foundry",)),
    _entry("3105", _TPEX, "2011-12-13", "穩懋半導體股份有限公司", "WIN",
           "WIN Semiconductors", "Foundry", ("semiconductor-foundry",)),
    _entry("6488", _TPEX, "2015-09-25", "環球晶圓股份有限公司", "GWC",
           "GlobalWafers", "Wafers", ("semiconductor-materials",)),
    _entry("6830", _TWSE, "2022-08-31", "汎銓科技股份有限公司", "MSS",
           "Msscorps", "Materials analysis", ("semiconductor-materials",)),
    _entry("3711", _TWSE, "2018-04-30", "日月光投資控股股份有限公司", "ASEH",
           "ASE Technology Holding", "Packaging & test", ("advanced-packaging",)),
    _entry("2449", _TWSE, "2001-05-09", "京元電子股份有限公司", "KYEC",
           "King Yuan Electronics (KYEC)", "Packaging & test", ("advanced-packaging",)),
    _entry("6239", _TWSE, "2004-11-08", "力成科技股份有限公司", "PTI",
           "Powertech Technology (PTI)", "Packaging & test", ("advanced-packaging",)),
    _entry("6515", _TWSE, "2021-01-20", "穎崴科技股份有限公司", "WinWay",
           "WinWay Technology", "Test interface", ("semiconductor-equipment",)),
    _entry("6223", _TPEX, "2003-01-06", "旺矽科技股份有限公司", "MPI",
           "MPI Corporation", "Test interface", ("semiconductor-equipment",)),
    _entry("2317", _TWSE, "1991-06-18", "鴻海精密工業股份有限公司", "HON HAI",
           "Hon Hai Precision Industry (Foxconn)", "Servers / ODM", ("compute-hardware",)),
    _entry("2382", _TWSE, "1999-01-08", "廣達電腦股份有限公司", "QCI",
           "Quanta Computer", "Servers / ODM", ("compute-hardware",)),
    _entry("3231", _TWSE, "2003-08-19", "緯創資通股份有限公司", "Wistron",
           "Wistron", "Servers / ODM", ("compute-hardware",)),
    _entry("6669", _TWSE, "2019-03-27", "緯穎科技服務股份有限公司", "Wiwynn",
           "Wiwynn", "Servers / ODM", ("compute-hardware",)),
    _entry("2356", _TWSE, "1996-11-13", "英業達股份有限公司", "INVENTEC",
           "Inventec", "Servers / ODM", ("compute-hardware",)),
    _entry("2376", _TWSE, "1998-09-24", "技嘉科技股份有限公司", "GIGABYTE",
           "Gigabyte Technology", "Servers", ("compute-hardware",)),
    _entry("3706", _TWSE, "2013-09-12", "神達控股股份有限公司", "MHC",
           "MiTAC Holdings", "Servers", ("compute-hardware",)),
    _entry("2308", _TWSE, "1988-12-19", "台達電子工業股份有限公司", "DELTA",
           "Delta Electronics", "Power & thermal", ("power-infrastructure", "thermal-management")),
    _entry("2301", _TWSE, "1995-11-17", "光寶科技股份有限公司", "LTC",
           "Lite-On Technology", "Power", ("power-infrastructure",)),
    _entry("3017", _TWSE, "2002-09-27", "奇鋐科技股份有限公司", "AVC",
           "Asia Vital Components (AVC)", "Thermal", ("thermal-management",)),
    _entry("3324", _TPEX, "2005-05-13", "雙鴻科技股份有限公司", "AURAS",
           "Auras Technology", "Thermal", ("thermal-management",)),
    _entry("3037", _TWSE, "2002-08-26", "欣興電子股份有限公司", "UNIMICRON",
           "Unimicron Technology", "Substrates / PCB", ("advanced-packaging",)),
    _entry("8046", _TWSE, "2006-04-07", "南亞電路板股份有限公司", "N.P.C",
           "Nan Ya Printed Circuit Board", "Substrates", ("advanced-packaging",)),
    _entry("3189", _TWSE, "2004-11-01", "景碩科技股份有限公司", "KINSUS",
           "Kinsus Interconnect Technology", "Substrates", ("advanced-packaging",)),
    _entry("2368", _TWSE, "1998-03-09", "金像電子(股)公司", "GCE",
           "Gold Circuit Electronics", "PCB", ("compute-hardware",)),
    _entry("2383", _TWSE, "1998-11-27", "台光電子材料股份有限公司", "EMC",
           "Elite Material (EMC)", "Materials", ("semiconductor-materials",)),
    _entry("6274", _TPEX, "2003-12-18", "台燿科技股份有限公司", "tuc",
           "Taiwan Union Technology (TUC)", "Materials", ("semiconductor-materials",)),
    _entry("2345", _TWSE, "1995-11-15", "智邦科技股份有限公司", "ACCTON",
           "Accton Technology", "Networking", ("interconnect",)),
    _entry("4979", _TPEX, "2011-12-12", "華星光通科技股份有限公司", "LuxNet",
           "LuxNet", "Optics", ("interconnect",)),
    _entry("3081", _TPEX, "2015-07-22", "聯亞光電工業股份有限公司", "LandMark",
           "LandMark Optoelectronics", "Optics", ("interconnect",)),
    _entry("3363", _TPEX, "2011-02-25", "上詮光纖通信股份有限公司", "FOCI",
           "FOCI Fiber Optic Communications", "Optics", ("interconnect",)),
    _entry("6451", _TWSE, "2015-01-26", "訊芯科技控股股份有限公司", "ShunSin",
           "ShunSin Technology Holdings", "Optics / SiP", ("interconnect", "advanced-packaging"), registered=_KY),
    _entry("2454", _TWSE, "2001-07-23", "聯發科技股份有限公司", "MediaTek",
           "MediaTek", "IC design", ("compute-hardware",)),
    _entry("3661", _TWSE, "2014-10-28", "世芯電子股份有限公司", "Alchip",
           "Alchip Technologies", "IC design", ("compute-hardware",), registered=_KY),
    _entry("3443", _TWSE, "2006-11-03", "創意電子股份有限公司", "GUC",
           "Global Unichip (GUC)", "IC design", ("compute-hardware",)),
    _entry("5274", _TPEX, "2013-04-30", "信驊科技股份有限公司", "ASPEED",
           "ASPEED Technology", "IC design", ("compute-hardware",)),
    _entry("3035", _TWSE, "2002-08-26", "智原科技股份有限公司", "Faraday",
           "Faraday Technology", "IC design", ("compute-hardware",)),
    _entry("3533", _TWSE, "2007-12-10", "嘉澤端子工業股份有限公司", "LOTES",
           "Lotes", "Connectors", ("interconnect",)),
    _entry("2059", _TWSE, "2008-06-25", "川湖科技股份有限公司", "king slide",
           "King Slide Works", "Mechanical", ("compute-hardware",)),
)


def get_planned_taiwan_issuers() -> tuple[TaiwanIssuer, ...]:
    return PLANNED_TAIWAN_ISSUERS
