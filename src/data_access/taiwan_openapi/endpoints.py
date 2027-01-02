"""The six TWSE/TPEx OpenAPI endpoints and the keys each one sends.

Keys are per market, exactly as the exchanges sent them on 2027-01-02
(design/research/taiwan-coverage.md, sections 2.1, 2.2 and 5;
tests/fixtures/taiwan/openapi_responses_20270102.json):

- TWSE's keys are Chinese, and its material-information subject key is
  "主旨 " with a trailing space.
- TPEx's material-information and company-basics keys mix English
  ("Date", "SecuritiesCompanyCode", "CompanyName") with Chinese, and its
  subject key is "主旨" with no trailing space.
- Both markets' revenue tables use the same Chinese keys, which are T2's
  (src/data_access/taiwan/monthly_revenue.py).

`required` keys are the ones we read: if any is missing, the endpoint is
unavailable. `observed` keys are everything else the payload carried
that day. They are never read (company basics also carry people's names
and contact details), and are listed only so that a key nobody has seen
before shows up as "unexpected" next to a missing one: that is how a
rename looks.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from src.data_access.taiwan import monthly_revenue as revenue_fields


class Market(str, Enum):
    TWSE = "TWSE"
    TPEX = "TPEx"


class EndpointKind(str, Enum):
    MATERIAL_INFORMATION = "material_information"
    MONTHLY_REVENUE = "monthly_revenue"
    COMPANY_BASICS = "company_basics"


@dataclass(frozen=True)
class MaterialInformationKeys:
    table_date: str
    filed_date: str
    filed_time: str
    code: str
    company_name: str
    subject: str
    clause: str
    fact_date: str
    description: str


@dataclass(frozen=True)
class CompanyBasicsKeys:
    table_date: str
    code: str
    company_name: str
    short_name: str
    english_short_name: str
    registered_country: str
    industry: str
    incorporated: str
    listed: str


@dataclass(frozen=True)
class MonthlyRevenueKeys:
    table_date: str = revenue_fields.FIELD_TABLE_DATE
    period: str = revenue_fields.FIELD_PERIOD
    code: str = revenue_fields.FIELD_CODE
    company_name: str = revenue_fields.FIELD_NAME
    industry: str = revenue_fields.FIELD_INDUSTRY
    current_month: str = revenue_fields.FIELD_CURRENT_MONTH
    previous_month: str = revenue_fields.FIELD_PREVIOUS_MONTH
    same_month_last_year: str = revenue_fields.FIELD_SAME_MONTH_LAST_YEAR
    month_on_month_percent: str = revenue_fields.FIELD_MOM_PERCENT
    year_on_year_percent: str = revenue_fields.FIELD_YOY_PERCENT
    cumulative: str = revenue_fields.FIELD_CUMULATIVE
    cumulative_last_year: str = revenue_fields.FIELD_CUMULATIVE_LAST_YEAR
    cumulative_percent: str = revenue_fields.FIELD_CUMULATIVE_PERCENT
    note: str = revenue_fields.FIELD_NOTE


Keys = MaterialInformationKeys | CompanyBasicsKeys | MonthlyRevenueKeys


@dataclass(frozen=True)
class Endpoint:
    key: str
    market: Market
    kind: EndpointKind
    url: str
    keys: Keys
    #: Keys the payload also carried on 2027-01-02, never read.
    observed_unread: frozenset[str] = frozenset()

    @property
    def required(self) -> tuple[str, ...]:
        return tuple(vars(self.keys).values())

    @property
    def known(self) -> frozenset[str]:
        return frozenset(self.required) | self.observed_unread


TWSE_MATERIAL_INFORMATION = Endpoint(
    key="twse_material_information",
    market=Market.TWSE,
    kind=EndpointKind.MATERIAL_INFORMATION,
    url="https://openapi.twse.com.tw/v1/opendata/t187ap04_L",
    keys=MaterialInformationKeys(
        table_date="出表日期", filed_date="發言日期", filed_time="發言時間", code="公司代號",
        company_name="公司名稱", subject="主旨 ", clause="符合條款", fact_date="事實發生日", description="說明",
    ),
)

TWSE_MONTHLY_REVENUE = Endpoint(
    key="twse_monthly_revenue",
    market=Market.TWSE,
    kind=EndpointKind.MONTHLY_REVENUE,
    url="https://openapi.twse.com.tw/v1/opendata/t187ap05_L",
    keys=MonthlyRevenueKeys(),
)

TWSE_COMPANY_BASICS = Endpoint(
    key="twse_company_basics",
    market=Market.TWSE,
    kind=EndpointKind.COMPANY_BASICS,
    url="https://openapi.twse.com.tw/v1/opendata/t187ap03_L",
    keys=CompanyBasicsKeys(
        table_date="出表日期", code="公司代號", company_name="公司名稱", short_name="公司簡稱",
        english_short_name="英文簡稱", registered_country="外國企業註冊地國", industry="產業別",
        incorporated="成立日期", listed="上市日期",
    ),
    observed_unread=frozenset({
        "住址", "營利事業統一編號", "董事長", "總經理", "發言人", "發言人職稱", "代理發言人", "總機電話",
        "普通股每股面額", "實收資本額", "私募股數", "特別股", "編制財務報表類型", "股票過戶機構", "過戶電話",
        "過戶地址", "簽證會計師事務所", "簽證會計師1", "簽證會計師2", "英文通訊地址", "傳真機號碼",
        "電子郵件信箱", "網址", "已發行普通股數或TDR原股發行股數",
    }),
)

TPEX_MATERIAL_INFORMATION = Endpoint(
    key="tpex_material_information",
    market=Market.TPEX,
    kind=EndpointKind.MATERIAL_INFORMATION,
    url="https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap04_O",
    keys=MaterialInformationKeys(
        table_date="Date", filed_date="發言日期", filed_time="發言時間", code="SecuritiesCompanyCode",
        company_name="CompanyName", subject="主旨", clause="符合條款", fact_date="事實發生日", description="說明",
    ),
)

TPEX_MONTHLY_REVENUE = Endpoint(
    key="tpex_monthly_revenue",
    market=Market.TPEX,
    kind=EndpointKind.MONTHLY_REVENUE,
    url="https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O",
    keys=MonthlyRevenueKeys(),
)

TPEX_COMPANY_BASICS = Endpoint(
    key="tpex_company_basics",
    market=Market.TPEX,
    kind=EndpointKind.COMPANY_BASICS,
    url="https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O",
    keys=CompanyBasicsKeys(
        table_date="Date", code="SecuritiesCompanyCode", company_name="CompanyName",
        short_name="CompanyAbbreviation", english_short_name="Symbol", registered_country="Registration",
        industry="SecuritiesIndustryCode", incorporated="DateOfIncorporation", listed="DateOfListing",
    ),
    observed_unread=frozenset({
        "Address", "UnifiedBusinessNo.", "Chairman", "GeneralManager", "Spokesman", "TitleOfSpokesman",
        "DeputySpokesperson", "Telephone", "ParValueOfCommonStock", "Paidin.Capital.NTDollars",
        "PrivateStock.shares", "PreferredStock.shares", "PreparationOfFinancialReportType", "StockTransferAgent",
        "StockTransferAgentTelephone", "StockTransferAgentAddress", "AccountingFirm",
        "CPA.CharteredPublicAccountant.First", "CPA.CharteredPublicAccountant.Second", "Fax", "EmailAddress",
        "WebAddress", "IssueShares",
    }),
)

ENDPOINTS: tuple[Endpoint, ...] = (
    TWSE_MATERIAL_INFORMATION,
    TWSE_MONTHLY_REVENUE,
    TWSE_COMPANY_BASICS,
    TPEX_MATERIAL_INFORMATION,
    TPEX_MONTHLY_REVENUE,
    TPEX_COMPANY_BASICS,
)

ENDPOINTS_BY_KEY = {e.key: e for e in ENDPOINTS}
