"""利润中心表格上报核心引擎。

流程（每个利润中心一份简表，兼容任意 2–12 月上报）：
    1. 规则表（rules.py）按项目名给出逐地基准公式，按月份坐标渲染 /
       平移出本月列；模板只需保留历史数值，不再需要上月列外链公式
    2. 引擎自行注入「上月 + 本月」两个 externalLink 部件，并从对应的
       源报表写全缓存值（此前模板里残缺的上月外链缓存正是 #REF! 的根因）
    3. Python 侧独立累加，做当月 / 累计双口径对平校验
    4. 若上传了财务手工版，逐格复现比对（外链索引按文件名归一化）
    5. 打包公式版结果 ZIP

设计约束（见 docs/design/2026-11-10-利润中心表格上报.md）：
    * 基准公式固化在规则表，绝不依赖模板上月列是否含公式（模板可为纯数值）
    * 只写本月列 / 本月行，历史列零改动
    * 外链按文件名语义匹配，绝不按索引序或本机路径读盘
    * openpyxl save 后 sheet 内公式缓存会丢，校验值一律 Python 侧独立算
    * 公式格直接赋值让 openpyxl 设 data_type='f'；外部文本强制 's'
"""
from __future__ import annotations

import io
import math
import re
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import PurePosixPath
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape as xml_escape

import openpyxl
import xlrd
from openpyxl.utils import column_index_from_string, get_column_letter
from openpyxl.utils.cell import coordinate_from_string

from .config import (
    INCOME_COL_STEP, INCOME_SHEET, PROFIT_CHAIN_STEP,
    REGIONS, REGION_BY_KEY, RegionSpec,
    chain_col, main_sheet, mgmt_accum_col, mgmt_sheet, month_col,
)
from .config import parse_month as _config_parse_month
from .formula import (
    ShiftRule, external_refs, is_formula, normalize_links, normalized_name,
)
from .recalc import fill_formula_caches, parse_link_caches
from .rules import BASE_MONTH, PALU_PRIOR_ROWS, RULES, expense_rules

# 规则表模式：False 时回退到旧的「读模板上月列公式 + P001 平移」实现，
# 仅供 A/B 对照与回归使用；正式运行恒为 True。
RULES_MODE = True

MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
LINK_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.spreadsheetml.externalLink+xml"
)


class ProfitCenterError(Exception):
    """可直接回给前端 400 的业务错误。"""


# --------------------------------------------------------------------------
# 输入分类
# --------------------------------------------------------------------------


@dataclass
class Inputs:
    templates: dict[str, bytes] = field(default_factory=dict)
    references: dict[str, bytes] = field(default_factory=dict)
    reports: dict[tuple[str, str], bytes] = field(default_factory=dict)
    report_names: dict[tuple[str, str], str] = field(default_factory=dict)
    indonesia: bytes | None = None
    warnings: list[str] = field(default_factory=list)


def parse_month(month: str) -> tuple[int, int, str, str]:
    """错误统一为 ProfitCenterError 的月份解析。"""
    try:
        return _config_parse_month(month)
    except ValueError as exc:
        raise ProfitCenterError(str(exc)) from exc


def classify(files: list[tuple[str, bytes]], month: str,
             templates: dict[str, bytes] | None = None) -> Inputs:
    """按文件名语义归类，绝不依赖外链索引顺序或本机路径。

    templates：模板管理里保存的 4 份简表模板（key -> bytes）。
    传入时每月上传的文件只做数据源；模板同名文件视为误传，忽略并提示。
    不传时保持旧行为（模板可随批次上传），供引擎级调用与测试使用。
    """
    _, _, period, prev_period = parse_month(month)
    inputs = Inputs()
    inputs.templates.update(templates or {})
    template_names = {r.template: r.key for r in REGIONS}
    label_to_key = {r.label: r.key for r in REGIONS}

    for raw_name, data in files:
        name = PurePosixPath(str(raw_name).replace("\\", "/")).name
        lower = name.lower()
        if not data:
            continue

        if name in template_names:
            if template_names[name] in inputs.templates:
                inputs.warnings.append(
                    f"模板 {name} 已由模板管理统一维护，本次忽略"
                )
            else:
                inputs.templates[template_names[name]] = data
            continue

        if lower.startswith("办事处简表") and lower.endswith((".xlsx", ".xlsm")):
            matched = next((k for label, k in label_to_key.items() if label in name), None)
            if not matched:
                inputs.warnings.append(f"办事处简表未识别到地区，已忽略：{name}")
            elif matched in inputs.references:
                inputs.warnings.append(f"财务手工版重复上传，仅取第一份：{name}")
            else:
                inputs.references[matched] = data
            continue

        if "物流印尼" in name:
            if not lower.endswith((".xlsx", ".xlsm")):
                inputs.warnings.append(f"印尼汇总表需为 .xlsx 格式，已忽略：{name}")
            elif period not in name:
                inputs.warnings.append(
                    f"印尼汇总表文件名应包含 {period}（上报 {month} 当月），已忽略：{name}"
                )
            elif inputs.indonesia is not None:
                inputs.warnings.append(f"印尼汇总表重复上传，仅取第一份：{name}")
            else:
                inputs.indonesia = data
            continue

        matched_spec = next((s for s in REGIONS if s.report_stem in name), None)
        if matched_spec:
            token = next((t for t in (period, prev_period) if t in name), None)
            if token is None:
                inputs.warnings.append(
                    f"{matched_spec.label} 源报表文件名应包含 {prev_period} 或 {period}"
                    f"（上报 {month}），已忽略：{name}"
                )
            elif (matched_spec.key, token) in inputs.reports:
                inputs.warnings.append(f"源报表重复上传，仅取第一份：{name}")
            else:
                inputs.reports[(matched_spec.key, token)] = data
            continue

        if "外包服务成本" in name and lower.endswith(".xlsx"):
            inputs.warnings.append(
                f"外包成本表无需上传（模板外链缓存已含其数值），已忽略：{name}"
            )
            continue

        if lower.startswith("办事处简表"):
            inputs.warnings.append(f"办事处简表文件名异常，已忽略：{name}")
            continue

        inputs.warnings.append(f"无法识别的文件，已忽略：{name}")

    return _require_inputs(inputs, prev_period, period)


def assign_slots(files: list[tuple[str, bytes]], slots: list[str], month: str,
                 templates: dict[str, bytes] | None = None) -> Inputs:
    """Multipart file and slot lists are paired in order, including identical names."""
    _, _, period, prev_period = parse_month(month)
    if len(files) != len(slots) or len(set(slots)) != len(slots):
        raise ProfitCenterError("每份文件须对应一个独立的上传位置")
    inputs = Inputs()
    inputs.templates.update(templates or {})
    reports = {f"{r.key}:{p}": (r.key, p)
               for r in REGIONS for p in (prev_period, period)}
    references = {f"reference:{r.key}": r.key for r in REGIONS}
    for slot, (name, data) in zip(slots, files):
        if not data:
            raise ProfitCenterError(f"{name} 为空文件")
        if slot in reports:
            if not name.lower().endswith(".xls"):
                raise ProfitCenterError(f"源报表需为 .xls 格式：{name}")
            inputs.reports[reports[slot]] = data
            inputs.report_names[reports[slot]] = name
        elif slot == "indonesia" or slot in references:
            if not name.lower().endswith((".xlsx", ".xlsm")):
                raise ProfitCenterError(f"汇总表和比对版需为 .xlsx 或 .xlsm 格式：{name}")
            if slot == "indonesia":
                inputs.indonesia = data
            else:
                inputs.references[references[slot]] = data
        else:
            raise ProfitCenterError("上传位置或月份不正确，请重新选择文件")
    return _require_inputs(inputs, prev_period, period)


def _require_inputs(inputs: Inputs, prev_period: str, period: str) -> Inputs:
    missing_templates = [r.label for r in REGIONS if r.key not in inputs.templates]
    if missing_templates:
        raise ProfitCenterError(
            "缺少简表模板：" + "、".join(missing_templates)
            + "。模板在「模板管理」一次上传即可，无需每月重复上传。"
        )
    missing_reports = [
        f"{r.label} {p}" for r in REGIONS for p in (prev_period, period)
        if (r.key, p) not in inputs.reports
    ]
    if missing_reports:
        raise ProfitCenterError("缺少源报表：" + "、".join(missing_reports))
    if inputs.indonesia is None:
        raise ProfitCenterError(f"缺少印尼汇总表 {period}")
    if not inputs.references:
        inputs.warnings.append("未上传财务手工版，跳过逐格复现比对")
    else:
        inputs.warnings.append(
            f"已识别 {len(inputs.references)} 份财务手工版，作为复现比对基准"
        )
    return inputs


# --------------------------------------------------------------------------
# 源报表读取（xlrd / openpyxl）
# --------------------------------------------------------------------------


def _xls_book(data: bytes):
    try:
        return xlrd.open_workbook(file_contents=data)
    except Exception as exc:  # pragma: no cover - 真实损坏文件
        raise ProfitCenterError(f"源报表无法读取（需 BIFF8 .XLS）：{exc}") from exc


def xls_value(book, sheet_name: str, coord: str, default=None):
    """取源报表单元格的数值。

    财务报表里空格子常写成 ``-`` / ``—`` 这类占位文本。原样当数值写进
    外链缓存会让引用它的公式在 WPS 里算出 ``#VALUE!``，所以这里统一
    把非数值文本视作空值。
    """
    try:
        sh = book.sheet_by_name(sheet_name)
    except Exception:
        return default
    col_letter, row = coordinate_from_string(coord)
    col = column_index_from_string(col_letter) - 1
    if row - 1 >= sh.nrows or col >= sh.ncols:
        return default
    value = sh.cell_value(row - 1, col)
    if isinstance(value, str):
        text = value.strip().replace(",", "")
        if not text or text in {"-", "--", "—", "–", "/"}:
            return default
        try:
            return float(text)
        except ValueError:
            return default
    if isinstance(value, bool):
        return default
    return value


def _num(value, default=0.0) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return float(default)


def _label_column(book, sheet_name: str, label: str,
                  last: bool = False) -> int | None:
    """Locate a column (0-based) by its header label in the first few rows.

    Used for the "prior-year cumulative" column, whose position varies by
    region and month (batam/jakarta shift right monthly, semarang/palu stay
    fixed), so a hardcoded coordinate would break on any month != August.

    ``last=True`` returns the right-most match: 管理费用表 has two columns
    labelled 上年同期累计, the first of which is a stale empty placeholder
    that does not move with the month.
    """
    try:
        sh = book.sheet_by_name(sheet_name)
    except Exception:
        return None
    hit = None
    for row in range(min(sh.nrows, 5)):
        for col in range(sh.ncols):
            if str(sh.cell_value(row, col)).strip() == label:
                if not last:
                    return col
                hit = col
    return hit


def detect_income_shift(cur: xlrd.book.Book, prev: xlrd.book.Book, mon: int) -> int:
    """从源报表第 4 行探测「本年 m 月实际」列，算出月份列偏移（通常 9）。"""
    try:
        sh_cur, sh_prev = cur.sheet_by_name("收入成本表"), prev.sheet_by_name("收入成本表")

        def find(sh, label):
            for col in range(min(sh.ncols, 140)):
                if str(sh.cell_value(3, col)).strip() == label:
                    return col
            return None

        cur_col = find(sh_cur, f"本年{mon}月实际")
        prev_col = find(sh_prev, f"本年{mon - 1}月实际") if mon > 1 else None
        if cur_col is not None and prev_col is not None:
            return cur_col - prev_col
    except Exception:
        pass
    return INCOME_COL_STEP


def indonesia_values(data: bytes) -> dict[str, float]:
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    out: dict[str, float] = {}
    try:
        pl = wb["损益表-考核"] if "损益表-考核" in wb.sheetnames else None
        mg = wb["管理费用表-考核"] if "管理费用表-考核" in wb.sheetnames else None
        if pl is None or mg is None:
            raise ProfitCenterError("印尼汇总表缺少「损益表-考核」或「管理费用表-考核」")

        def grab(ws, coord, key):
            out[key] = _num(ws[coord].value)

        for coord, key in (
            ("C60", "net_cur_month"), ("D60", "net_cur_accum"),
            ("F60", "net_2025_accum"), ("C4", "revenue_month"),
            ("C20", "cost_month"), ("D4", "revenue_accum"),
            ("D20", "cost_accum"), ("C32", "outsourcing_month"),
            ("D32", "outsourcing_accum"),
            # 2025 同期累计基准：毛利 = 上年同期累计收入(F4) − 成本(F20)，
            # 管理费用 = 管理费用表「上年同期累计」合计(G5)。SOP V2.1 §03/§05。
            ("F4", "revenue_2025_accum"), ("F20", "cost_2025_accum"),
        ):
            grab(pl, coord, key)
        grab(mg, "D5", "mgmt_month")
        grab(mg, "E5", "mgmt_accum")
        grab(mg, "G5", "mgmt_2025_accum")
        out["net_delta_accum"] = out["net_cur_accum"] - out["net_2025_accum"]
        out["gross_month"] = out["revenue_month"] - out["cost_month"]
        out["gross_accum"] = out["revenue_accum"] - out["cost_accum"]
        out["gross_2025_accum"] = (
            out["revenue_2025_accum"] - out["cost_2025_accum"]
        )
    finally:
        wb.close()
    return out


# --------------------------------------------------------------------------
# 外链部件：解析 / 注入
# --------------------------------------------------------------------------


def validate_inputs(inputs: Inputs) -> dict[tuple[str, str], xlrd.book.Book]:
    """内容级预检：每份数据源能打开、必备工作表齐全，报错指向具体文件。

    返回已读取的源报表，供这一批的取数和校验共用。
    """
    report_books = {}
    for key, token in sorted(inputs.reports):
        spec = REGION_BY_KEY[key]
        label = f"{spec.label}-{token} {inputs.report_names.get((key, token), '源报表')}"
        try:
            book = _xls_book(inputs.reports[(key, token)])
        except ProfitCenterError as exc:
            raise ProfitCenterError(f"{label} 无法读取（需 BIFF8 .XLS）：{exc}") from exc
        missing = [
            s for s in (spec.profit_sheet, spec.mgmt_sheet, INCOME_SHEET)
            if s not in book.sheet_names()
        ]
        if missing:
            raise ProfitCenterError(f"{label} 缺少工作表：{'、'.join(missing)}")
        report_books[key, token] = book
    try:
        wb = openpyxl.load_workbook(
            io.BytesIO(inputs.indonesia or b""), read_only=True, data_only=True
        )
    except Exception as exc:  # noqa: BLE001 - 统一转成业务错误
        raise ProfitCenterError(f"印尼汇总表无法读取（需 .xlsx）：{exc}") from exc
    try:
        missing = [
            s for s in ("损益表-考核", "管理费用表-考核") if s not in wb.sheetnames
        ]
    finally:
        wb.close()
    if missing:
        raise ProfitCenterError("印尼汇总表缺少工作表：" + "、".join(missing))
    return report_books


def _zip_parts(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as zin:
        return {info.filename: zin.read(info.filename) for info in zin.infolist()}


def external_link_map(parts: dict[str, bytes]) -> dict[int, str]:
    """公式里的 [n] -> 归一化外链文件名（按 workbook.xml externalReferences 顺序）。"""
    try:
        wb_xml = parts["xl/workbook.xml"].decode("utf-8")
        rels_xml = parts["xl/_rels/workbook.xml.rels"].decode("utf-8")
    except KeyError:
        return {}
    rid_target: dict[str, str] = {}
    # Relationship 属性顺序不保证，逐个 tag 解析 Id / Target，避免按序正则漏配
    for tag in re.findall(r"<Relationship\b[^>]*/>", rels_xml):
        rid = re.search(r'\bId="([^"]+)"', tag)
        target = re.search(r'\bTarget="([^"]+)"', tag)
        if rid and target:
            rid_target[rid.group(1)] = target.group(1)
    block = re.search(r"<externalReferences>(.*?)</externalReferences>", wb_xml, re.S)
    if not block:
        return {}
    out: dict[int, str] = {}
    for index, rid in enumerate(re.findall(r'<externalReference[^>]*r:id="([^"]+)"', block.group(1)), 1):
        target = rid_target.get(rid, "")
        part = target.lstrip("/")
        if not part.startswith("xl/"):
            part = "xl/" + part
        rel_part = part.replace("externalLinks/", "externalLinks/_rels/") + ".rels"
        rel_data = parts.get(rel_part)
        filename = target
        if rel_data:
            found = re.search(
                r'<Relationship\s[^>]*Target="([^"]+)"[^>]*TargetMode="External"',
                rel_data.decode("utf-8"),
            ) or re.search(r'<Relationship\s[^>]*Target="([^"]+)"', rel_data.decode("utf-8"))
            if found:
                filename = found.group(1)
        out[index] = normalized_name(filename)
    return out


def _link_indices(link_map: dict[int, str], prev_period: str,
                  period: str) -> tuple[int, frozenset[int]]:
    prev_link = next((i for i, name in link_map.items() if prev_period in name), None)
    if prev_link is None:
        raise ProfitCenterError(
            f"模板外链里找不到指向 {prev_period} 的报表，无法按 P001 平移"
        )
    legacy = frozenset(
        i for i, name in link_map.items()
        if re.search(r"20\d{2}(0[1-9]|1[0-2])", name)
        and prev_period not in name and period not in name
    )
    return prev_link, legacy


def _xml_number(value) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return "0"
        if value.is_integer():
            return str(int(value))
        return repr(value)
    return "0"


def build_external_link_xml(sheet_names: list[str],
                            cache: dict[str, dict[str, object]]) -> bytes:
    """构造 externalLink 部件，含被引用单元格的缓存值，避免打开时 #REF。"""
    names = "".join(
        f'<sheetName val="{xml_escape(str(n))}"/>' for n in sheet_names
    )
    datasets = []
    for sheet_id, sheet_name in enumerate(sheet_names):
        cells = cache.get(sheet_name) or {}
        if not cells:
            continue
        rows: dict[int, list[str]] = {}
        for coord, value in cells.items():
            col_letter, row = coordinate_from_string(coord)
            # 外链缓存只能是数值：文本（如财务表里的「 - 」占位符）会被
            # WPS 当成字符串参与运算，直接爆 #VALUE!，一律按 0 处理。
            if isinstance(value, str):
                text = value.strip().replace(",", "")
                try:
                    value = float(text) if text else 0.0
                except ValueError:
                    value = 0.0
            cell_xml = f'<cell r="{coord}"><v>{_xml_number(value)}</v></cell>'
            rows.setdefault(row, []).append(cell_xml)
        row_xml = "".join(
            f'<row r="{r}">' + "".join(sorted(
                rows[r], key=lambda s: column_index_from_string(
                    re.search(r'r="([A-Z]+)', s).group(1)))) + "</row>"
            for r in sorted(rows)
        )
        datasets.append(f'<sheetData sheetId="{sheet_id}">{row_xml}</sheetData>')
    # sheetDataSet 是可选部件；没有缓存单元格时必须整个省略，
    # 否则 openpyxl 解析空的 <sheetDataSet/> 会抛 "Value must be a sequence"。
    dataset_xml = f"<sheetDataSet>{''.join(datasets)}</sheetDataSet>" if datasets else ""
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<externalLink xmlns="{MAIN_NS}">'
        f'<externalBook xmlns:r="{REL_NS}" r:id="rId1">'
        f"<sheetNames>{names}</sheetNames>"
        f"{dataset_xml}"
        "</externalBook></externalLink>"
    )
    return xml.encode("utf-8")


def inject_external_link(workbook_bytes: bytes, target_name: str,
                         sheet_names: list[str],
                         cache: dict[str, dict[str, object]],
                         expected_index: int) -> bytes:
    """在 openpyxl save 之后追加一个 externalLink 部件（纯 ZIP/XML 后处理）。"""
    parts = _zip_parts(workbook_bytes)

    existing = [
        int(m.group(1)) for name in parts
        if (m := re.fullmatch(r"xl/externalLinks/externalLink(\d+)\.xml", name))
    ]
    part_no = max(existing, default=0) + 1
    part_path = f"xl/externalLinks/externalLink{part_no}.xml"
    rel_path = f"xl/externalLinks/_rels/externalLink{part_no}.xml.rels"

    rels = parts.get("xl/_rels/workbook.xml.rels", b"").decode("utf-8")
    used_rids = [int(x) for x in re.findall(r'Id="rId(\d+)"', rels)]
    new_rid = f"rId{max(used_rids, default=0) + 1}"
    rels = rels.replace(
        "</Relationships>",
        f'<Relationship Id="{new_rid}" Type="{REL_NS}/externalLink" '
        f'Target="externalLinks/externalLink{part_no}.xml"/></Relationships>',
    )
    parts["xl/_rels/workbook.xml.rels"] = rels.encode("utf-8")

    wb_xml = parts.get("xl/workbook.xml", b"").decode("utf-8")
    ref_tag = f'<externalReference r:id="{new_rid}"/>'
    if "<externalReferences>" in wb_xml:
        wb_xml = wb_xml.replace("</externalReferences>", ref_tag + "</externalReferences>", 1)
        count = len(re.findall(r"<externalReference\b", wb_xml))
    else:
        anchor = "<calcPr"
        block = f"<externalReferences>{ref_tag}</externalReferences>"
        wb_xml = wb_xml.replace(anchor, block + anchor, 1) if anchor in wb_xml else \
            wb_xml.replace("</workbook>", block + "</workbook>", 1)
        count = 1
    if count != expected_index:
        raise ProfitCenterError(
            f"外链索引不一致：公式用 [{expected_index}]，部件登记后为 [{count}]"
        )
    # 结果文件的公式缓存已被 openpyxl 清空，必须让 Excel/WPS 打开时靠
    # 外链缓存重算；模板自身可以关闭重算（避免预览 #REF!），不能沿用。
    if re.search(r'fullCalcOnLoad="[^"]*"', wb_xml):
        wb_xml = re.sub(r'fullCalcOnLoad="[^"]*"',
                        'fullCalcOnLoad="1"', wb_xml, count=1)
    elif "fullCalcOnLoad" not in wb_xml:
        wb_xml = re.sub(r"<calcPr\b", '<calcPr fullCalcOnLoad="1"', wb_xml, count=1)
    parts["xl/workbook.xml"] = wb_xml.encode("utf-8")

    ct = parts.get("[Content_Types].xml", b"").decode("utf-8")
    override = (f'<Override PartName="/{part_path}" ContentType="{LINK_CONTENT_TYPE}"/>')
    if f'PartName="/{part_path}"' not in ct:
        ct = ct.replace("</Types>", override + "</Types>", 1)
    parts["[Content_Types].xml"] = ct.encode("utf-8")

    parts[part_path] = build_external_link_xml(sheet_names, cache)
    parts[rel_path] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{PKG_REL_NS}">'
        f'<Relationship Id="rId1" Type="{REL_NS}/externalLinkPath" '
        f'Target="{xml_escape(target_name)}" TargetMode="External"/>'
        "</Relationships>"
    ).encode("utf-8")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in parts.items():
            zout.writestr(name, data)
    return buf.getvalue()


def harden_workbook_links(data: bytes) -> bytes:
    """结果文件禁止「打开时更新外链」，强制走我们写好的缓存。

    ``updateLinks="never"`` 让 Excel/WPS 不再弹「是否更新链接」。财务电脑上
    并没有这些 `.XLS` 源报表（路径本来也是别人机器的绝对路径），一旦点了
    「更新」，程序会把取不到的引用改成 0，整片数据看起来就是「没有了」。
    ``saveExternalLinkValues="1"`` 保留缓存值，`fullCalcOnLoad` 仍然打开
    —— 重算只用缓存，不去碰外部文件。
    """
    parts = _zip_parts(data)
    wb_xml = parts.get("xl/workbook.xml", b"").decode("utf-8")
    before = wb_xml
    if re.search(r"<workbookPr\b[^>]*/>", wb_xml):
        tag = re.search(r"<workbookPr\b[^>]*/>", wb_xml).group(0)
        new = tag
        for attr, value in (("updateLinks", "never"), ("saveExternalLinkValues", "1")):
            if re.search(rf'\b{attr}="[^"]*"', new):
                new = re.sub(rf'\b{attr}="[^"]*"', f'{attr}="{value}"', new, count=1)
            else:
                new = new.replace("<workbookPr", f'<workbookPr {attr}="{value}"', 1)
        wb_xml = wb_xml.replace(tag, new, 1)
    else:
        wb_xml = re.sub(
            r"<workbook\b[^>]*>",
            lambda m: m.group(0) + '<workbookPr updateLinks="never" saveExternalLinkValues="1"/>',
            wb_xml, count=1,
        )
    if wb_xml == before:
        return data
    parts["xl/workbook.xml"] = wb_xml.encode("utf-8")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, blob in parts.items():
            zout.writestr(name, blob)
    return buf.getvalue()


def collect_link_cache(wb, link_index: int, book) -> dict[str, dict[str, object]]:
    """扫描所有公式，取 [link_index] 引用的单元格在源报表里的值。"""
    cache: dict[str, dict[str, object]] = {}
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if not is_formula(cell.value):
                    continue
                for idx, sheet, coord in external_refs(cell.value):
                    if idx != link_index:
                        continue
                    value = xls_value(book, sheet, coord)
                    if value is not None:
                        cache.setdefault(sheet, {})[coord] = value
    return cache


def ensure_link_cells(data: bytes, wb, template: bytes,
                      books: dict[int, object] | None = None) -> bytes:
    """保证结果文件里每个被公式引用的外链单元格都有**正确的**缓存值。

    财务原件自带的 externalLink 部件普遍残缺（某个月只有 2–16 格），而
    结果文件会强制重算，缺一格 WPS 就按 0 参与运算。这里按下面的顺序
    重建每个外链部件：

    1. 有该月份源报表（``books[idx]``）→ 直接从源报表取真实数值；
    2. 否则取模板里「单值外链引用公式」的 <v> 缓存；
    3. 再取不到才补 0。

    重写整个部件（而不是往里插 XML），既保证没有重复的 ``sheetData``
    （``sheetId`` 重复会让 WPS/Excel 只读第一个空块，等于全部缓存丢失），
    也保证不会写出 ``t="str"`` 的文本缓存。
    """
    from collections import defaultdict

    parts = _zip_parts(data)
    existing = parse_link_caches(parts)
    # OOXML 的 f 不含等号。只恢复直接引用或可复现同一舍入结果的单项引用。
    single = re.compile(r"\[(\d+)\]([^!]+)!\$?([A-Z]+)\$?(\d+)")
    inferred = {}
    for name, blob in _zip_parts(template).items():
        if not re.fullmatch(r"xl/worksheets/sheet\d+\.xml", name):
            continue
        cells = list(ET.fromstring(blob).iter(f"{{{MAIN_NS}}}c"))
        saved = {c.get("r"): _to_number_or_none(c.findtext(f"{{{MAIN_NS}}}v")) for c in cells}
        for cell in cells:
            formula = (cell.findtext(f"{{{MAIN_NS}}}f") or "").lstrip("=")
            cached = _to_number_or_none(cell.findtext(f"{{{MAIN_NS}}}v"))
            if cached is None:
                continue
            rounded = re.fullmatch(r"ROUND\((.+),0\)", formula, re.I)
            # 历史“其他费用 = 外链总额 - 本表小计”，两个已存数值可还原总额。
            difference = re.fullmatch(r"(.+)-([A-Z]+[0-9]+)", formula)
            if difference and saved.get(difference[2]) is not None:
                cached += saved[difference[2]]
                formula = difference[1]
            hit = single.fullmatch(rounded[1] if rounded else formula)
            if hit:
                idx, sheet, col, row = hit.groups()
                key = int(idx), sheet.strip("'"), col + row
                if rounded:
                    inferred.setdefault(key, cached)
                else:
                    inferred[key] = cached

    refs: dict[int, set[tuple[str, str]]] = defaultdict(set)
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if is_formula(cell.value):
                    for idx, sheet, coord in external_refs(cell.value):
                        refs[int(idx)].add((sheet, coord))

    books = books or {}
    changed = False
    for idx, wanted in sorted(refs.items()):
        name = f"xl/externalLinks/externalLink{idx}.xml"
        if name not in parts:
            continue
        root = ET.fromstring(parts[name])
        names = [item.get("val") for item in root.iter(f"{{{MAIN_NS}}}sheetName")]
        if not names:
            continue
        cache = defaultdict(dict, existing.get(idx, {}))
        book = books.get(idx)
        missing = sorted(
            (sheet, coord) for sheet, coord in wanted
            if sheet in names and coord not in cache.get(sheet, {})
        )
        if not missing:
            continue
        for sheet, coord in missing:
            value = xls_value(book, sheet, coord) if book is not None else None
            if value is None:
                value = inferred.get((idx, sheet, coord))
            try:
                cache[sheet][coord] = float(value) if value is not None else 0.0
            except (TypeError, ValueError):
                cache[sheet][coord] = 0.0

        parts[name] = build_external_link_xml(names, cache)
        changed = True

    if not changed:
        return data
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, blob in parts.items():
            zout.writestr(name, blob)
    return buf.getvalue()


# --------------------------------------------------------------------------
# 逐格平移填充
# --------------------------------------------------------------------------


@dataclass
class RegionResult:
    key: str
    label: str
    data: bytes
    provenance: list[dict] = field(default_factory=list)
    diffs: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    exec_salary: float | None = None


def _set_formula(ws, coord: str, value, provenance: list[dict],
                 spec: RegionSpec, category: str, source: str = ""):
    """统一写入口：公式格交给 openpyxl 自动设 data_type='f'。"""
    ws[coord] = value
    provenance.append({
        "利润中心": spec.label, "工作表": ws.title, "单元格": coord,
        "类别": category, "写入值": str(value) if value is not None else "",
        "来源": source,
    })


def _to_number_or_none(value):
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------
# 规则表渲染（按项目名固化，模板不再需要提供上月列公式）
# --------------------------------------------------------------------------

def outbook_index(link_map: dict[int, str]) -> int | None:
    """外包成本表在模板外链表里的索引；模板没有该部件时返回 None。"""
    for idx, name in link_map.items():
        if "外包服务成本" in name:
            return idx
    return None


def render_rule(formula: str, cur_link: int, prev_link: int,
                out_link: int | None,
                mc: str = "T", pc: str = "R", columns: bool = True) -> str | None:
    """把规则表里的语义外链标记换成结果文件中真实的外链索引。

    ``mc`` / ``pc`` 分别是本月、上月源报表里「上年同期累计」列的真实列字母，
    由调用方按表头标签定位后传入。源报表每月会插入新列，同一语义列会右移
    （巴淡 202610 在 V、202609 在 U、202608 在 R），写死字母必然在某个月取错列。

    ``columns=False`` 保留 ``[@MC]`` / ``[@PC]`` 标记原样，供「先换外链、再平移、
    最后定列」的两段式渲染使用。
    """
    text = formula.replace("[@MONTH]", f"[{cur_link}]")
    text = text.replace("[@PREVMONTH]", f"[{prev_link}]")
    if "[@OUTBOOK]" in text:
        if out_link is None:
            return None
        text = text.replace("[@OUTBOOK]", f"[{out_link}]")
    if columns:
        text = text.replace("[@MC]", f"${mc}$")
        text = text.replace("[@PC]", f"${pc}$")
    return text


def rule_formula(spec: RegionSpec, block: str, key, cur_link: int,
                 prev_link: int, out_link: int | None,
                 mc: str = "T", pc: str = "R",
                 shift: ShiftRule | None = None) -> str | None:
    """取某地某区块某项目的基准公式；规则表没有该格时返回 None（保持模板原值）。

    ``shift`` 在语义标记替换**之前**执行平移：规则文字里的同表引用
    （如 2025 管理费用表的 ``=J12+J13``）仍是基准月坐标，必须随月份右移；
    而 ``[@MC]`` / ``[@PC]`` 已经被渲染成真实列字母，不能再平移。之前的实现
    把整条公式的列平移置零，导致 10 月的 K14 写成 ``=J12+J13``（取到 9 月列）。
    """
    entry = RULES.get(spec.key)
    if not entry:
        return None
    rules = entry.get(block)
    if not isinstance(rules, dict):
        return None
    formula = rules.get(key)
    if formula is None:
        return None
    if shift is not None and is_formula(formula):
        # 先换外链标记（[n]Data!$J$28 才会被识别成外部引用，只移行不移列），
        # 再整体平移同表引用，最后才把 [@MC]/[@PC] 定成真实列字母。
        formula = render_rule(formula, cur_link, prev_link, out_link, columns=False)
        if formula is None:
            return None
        formula = shift.apply(formula)
    return render_rule(formula, cur_link, prev_link, out_link, mc, pc)


def _render_override(template: str, cur_col: str, prev_col: str,
                     cur_link: int, prev_link: int, **extra) -> str:
    """渲染 config.pl_overrides 里的公式模板（支持运行时坐标占位）。

    帕鲁的 2025 管理费用合计行必须指向本簿旧表 '25年管理费用'，列位随月份
    变化，写死列字母会在下个月失效，故用 {pl_col} 之类占位由引擎在运行时填。
    """
    if "{" not in template:
        return template
    values = {"cur": cur_link, "prev": prev_link,
              "cur_col": cur_col, "prev_col": prev_col, **extra}
    try:
        return template.format(**values)
    except (KeyError, IndexError):
        return template


def _limit_totals(sheet, last_row, cur_col, prov, spec):
    """累计列只计到上报月，保留后续月份的原始预填值。"""
    for row in range(2, last_row + 1):
        cell = sheet[f"N{row}"]
        if re.fullmatch(rf"=SUM\(\(?B{row}:[B-M]{row}\)?\)", str(cell.value), re.I):
            formula = f"=SUM(B{row}:{cur_col}{row})"
            if cell.value != formula:
                _set_formula(sheet, cell.coordinate, formula, prov, spec, "累计截至上报月")


def _repair_palu_links(ws, prior, pl_cur, prov, spec):
    # 仅修复误指向空壳表的历史合计，保留人工数值和其他有效引用。
    for row in range(pl_cur - 1, spec.pl_row - 8, -1):
        col = month_col(row - spec.pl_row + 8)
        cell = ws[f"F{row}"]
        if (cell.value == f"='2025年管理费用'!{col}14"
                and "2025年管理费用" in ws.parent.sheetnames
                and ws.parent["2025年管理费用"][f"{col}14"].value is None
                and prior[f"{col}14"].value is not None):
            _set_formula(ws, cell.coordinate, f"='{prior.title}'!{col}14",
                         prov, spec, "修复历史管理费用合计引用")


def prior_salary_formula(accum: float, mon: int) -> str:
    """用上年同期累计减去原模板中上年 1 至上月的工资，不改历史。"""
    if not math.isfinite(accum):
        raise ProfitCenterError("上年同期累计工资必须是有效金额")
    return f"={_xml_number(accum)}-SUM(B11:{month_col(mon - 1)}11)"


def run_region(spec: RegionSpec, inputs: Inputs, year: int, mon: int,
               period: str, prev_period: str,
               exec_salary: float | None, target_name: str,
               book: xlrd.book.Book, prev_book: xlrd.book.Book, *,
               prev_salary_accum: float | None = None) -> RegionResult:
    template = inputs.templates[spec.key]
    wb = openpyxl.load_workbook(io.BytesIO(template), data_only=False, keep_links=True)
    snap = openpyxl.load_workbook(io.BytesIO(template), data_only=True)
    result = RegionResult(key=spec.key, label=spec.label, data=b"", exec_salary=exec_salary)
    prov = result.provenance

    sheet_name = main_sheet(year)
    if sheet_name not in wb.sheetnames:
        raise ProfitCenterError(
            f"模板缺少「{sheet_name}」工作表：请确认模板年份与上报月份 {year}-{mon:02d} 一致"
        )
    ws = wb[sheet_name]
    ssnap = snap[sheet_name]
    prev_col, cur_col = month_col(mon - 1) if mon > 1 else "A", month_col(mon)
    if mon == 1:
        raise ProfitCenterError(
            "1 月简表的上月（去年 12 月）列不在同年模板内，暂不支持自动平移；"
            "请改用 2–12 月上报"
        )

    parts = _zip_parts(template)
    link_map = external_link_map(parts)
    income_shift = detect_income_shift(book, prev_book, mon)
    out_link = outbook_index(link_map)

    if RULES_MODE:
        # 上月 / 本月两个外链部件都由引擎注入，模板是否含同名部件都不影响。
        # 规则表基准固定在 9 月，故所有坐标一次性平移 (mon - 9) 步。
        prev_link = len(link_map) + 1
        cur_link = len(link_map) + 2
        delta = mon - BASE_MONTH
        # 管理费用表「上年同期累计」列逐月右移，且每月插入的列数不等
        # （巴淡 202608=R、202609=U、202610=V），只能按表头标签定位。
        mc_idx = _label_column(book, spec.mgmt_sheet, "上年同期累计", last=True)
        pc_idx = _label_column(prev_book, spec.mgmt_sheet, "上年同期累计", last=True)
        mgmt_mc = get_column_letter(mc_idx + 1) if mc_idx is not None else "T"
        mgmt_pc = get_column_letter(pc_idx + 1) if pc_idx is not None else "R"
        base = dict(
            link_prev=None, link_cur=None, link_legacy=frozenset(),
            income_sheet="收入成本表",
            profit_sheets=(spec.profit_sheet,),
            mgmt_sheets=(spec.mgmt_sheet,),
        )
    else:  # 旧路径：读模板上月列公式 + P001 平移，仅用于 A/B 对照
        prev_link, legacy = _link_indices(link_map, prev_period, period)
        cur_link = len(link_map) + 1
        delta = 1
        mgmt_mc, mgmt_pc = "T", "R"
        base = dict(
            link_prev=prev_link, link_cur=cur_link, link_legacy=legacy,
            income_sheet="收入成本表",
            profit_sheets=(spec.profit_sheet,),
            mgmt_sheets=(spec.mgmt_sheet,),
        )
    rule_upper = ShiftRule(col_shift=delta, **base)
    rule_pl = ShiftRule(
        col_shift=delta, income_col_shift=income_shift * delta,
        profit_chain_col_shift=PROFIT_CHAIN_STEP * delta, **base,
    )
    # 规则表模式下 mgmt2025 的列字母已在 render_rule 里替换成真实列，累计列
    # 不能再平移；但规则文字里的同表引用（J12 / J11 / SUM(J2:J11)）仍按基准月
    # 书写，必须随月份右移，否则 10 月的合计行会取到 9 月列。
    rule_mgmt = ShiftRule(
        col_shift=delta,
        mgmt_accum_col_shift=0 if RULES_MODE else 2 * delta,
        data_row_shift=delta,
        **base,
    )

    # ---- 1. 上半块：规则表基准公式 -> 本月列 -----------------------------
    upper_changes, prior_changes = expense_rules(year, mon, spec.key)
    prior_overrides = {**spec.mgmt2025_overrides, **prior_changes}
    detail_rows = range(2, spec.labour_sum_end + 1)
    for row in detail_rows:
        coord = f"{cur_col}{row}"
        if row in upper_changes:
            _set_formula(ws, coord, upper_changes[row].format(cur=cur_link), prov, spec,
                         "科目归类（2026-11 起）")
            continue
        if row in spec.detail_skip:
            _set_formula(ws, coord, None, prov, spec, "本月留空（逐表特例）")
            continue
        if row == spec.exec_salary_row:
            if exec_salary is None:
                _set_formula(ws, coord, None, prov, spec, "高管工资（待手工录入）")
                result.warnings.append(f"{spec.label} 高管工资未录入，该格留空")
            else:
                _set_formula(ws, coord, exec_salary, prov, spec,
                             "高管工资（手工录入）", "财务人员录入")
            continue
        if row in spec.detail_overrides:
            formula = spec.detail_overrides[row].format(cur=cur_link)
            _set_formula(ws, coord, formula, prov, spec, "逐表特例公式")
            continue
        src = (rule_formula(spec, "upper", row, cur_link, prev_link, out_link)
               if RULES_MODE else ws[f"{prev_col}{row}"].value)
        if src is None:
            continue
        value = rule_upper.apply(src) if is_formula(src) else src
        _set_formula(ws, coord, value, prov, spec,
                     "科目（规则表生成）" if RULES_MODE else "科目（P001 平移）",
                     "规则表" if RULES_MODE else f"{prev_col}{row}")

    # 人工合计 / 其他管理费用 / 合计：规则表已含 SUM 与合计公式
    for row in (spec.labour_total_row, spec.other_mgmt_row, spec.grand_total_row):
        src = (rule_formula(spec, "upper", row, cur_link, prev_link, out_link)
               if RULES_MODE else ws[f"{prev_col}{row}"].value)
        if src is None:
            continue
        value = rule_upper.apply(src) if is_formula(src) else src
        _set_formula(ws, f"{cur_col}{row}", value, prov, spec,
                     "合计行（规则表生成）" if RULES_MODE
                     else "合计行（P001 平移，SUM 范围自动修正）",
                     "规则表" if RULES_MODE else f"{prev_col}{row}")

    # 补齐未来月份合计行（从本月合计公式向右平移，补到逐表约定的月份为止）
    grand_formula = ws[f"{cur_col}{spec.grand_total_row}"].value
    if is_formula(grand_formula):
        for m2 in range(mon + 1, min(spec.future_total_until, 12) + 1):
            col = month_col(m2)
            delta = column_index_from_string(col) - column_index_from_string(cur_col)
            _set_formula(ws, f"{col}{spec.grand_total_row}",
                         ShiftRule(col_shift=delta).apply(grand_formula),
                         prov, spec, "未来月份合计行补齐")

    # ---- 2. 利润简表本月行 ------------------------------------------------
    # 利润简表按「月」排成行（A 列写月份数字），config.pl_row 固定是 8 月行。
    # 上报月份变化时整块行号必须跟着平移，否则会覆盖 8 月历史行、
    # 清掉后续月份行的 E 列，却留空本月行。
    pl_cur = spec.pl_row + (mon - 8)
    prev_row = pl_cur - 1
    for col in ("B", "C", "E", "F", "H", "I"):
        coord = f"{col}{pl_cur}"
        if col in spec.pl_skip:
            continue
        if col in spec.pl_constants:
            _set_formula(ws, coord, spec.pl_constants[col], prov, spec,
                         "逐表常量口径")
            continue
        if col in spec.pl_overrides:
            _set_formula(ws, coord, _render_override(
                spec.pl_overrides[col], cur_col, prev_col,
                cur_link, prev_link, pl_row=pl_cur, pl_col=cur_col,
            ), prov, spec, "逐表特例公式")
            continue
        src = (rule_formula(spec, "pl", col, cur_link, prev_link, out_link)
               if RULES_MODE else ws[f"{col}{prev_row}"].value)
        if src is None:
            continue
        value = rule_pl.apply(src) if is_formula(src) else src
        _set_formula(ws, coord, value, prov, spec,
                     "利润简表（规则表生成）" if RULES_MODE else "利润简表（P001 平移）",
                     "规则表" if RULES_MODE else f"{col}{prev_row}")
    # D/G/J 增减列模板已正确，保留不动
    for col in ("D", "G", "J"):
        if ws[f"{col}{pl_cur}"].value is not None:
            prov.append({
                "利润中心": spec.label, "工作表": ws.title,
                "单元格": f"{col}{pl_cur}", "类别": "增减列（模板原样保留）",
                "写入值": str(ws[f"{col}{pl_cur}"].value), "来源": "模板",
            })

    # 清理本月之后各行 E 列残留错误公式（残留到年底，行数随上报月份变化）
    for ahead in range(1, 12 - mon + 1):
        coord = f"E{pl_cur + ahead}"
        if ws[coord].value is not None:
            prov.append({
                "利润中心": spec.label, "工作表": ws.title, "单元格": coord,
                "类别": "清理残留错误公式", "写入值": str(ws[coord].value),
                "来源": "模板",
            })
            _set_formula(ws, coord, None, prov, spec, "清理后留空")

    # ---- 3. 上一年管理费用 sheet（巴淡、雅加达、帕鲁） ---------------------
    mgmt_name = spec.mgmt2025_sheet or mgmt_sheet(year)
    if spec.fill_mgmt2025 and mgmt_name not in wb.sheetnames:
        raise ProfitCenterError(f"{spec.label} 模板缺少「{mgmt_name}」工作表")
    if spec.fill_mgmt2025:
        w2 = wb[mgmt_name]
        if spec.has_exec_salary and prev_salary_accum is not None:
            _set_formula(w2, f"{cur_col}11", prior_salary_formula(prev_salary_accum, mon),
                         prov, spec, "上年同期单月工资", "录入上年同期累计减去此前各月工资")
            _set_formula(w2, f"{cur_col}12", f"=SUM({cur_col}2:{cur_col}11)",
                         prov, spec, "上年同期人工费用小计")
        for row in range(2, spec.mgmt2025_labour_row + 1):
            coord = f"{cur_col}{row}"
            if row in spec.mgmt2025_skip:
                continue
            if row in prior_overrides:
                formula = prior_overrides[row].format(
                    cur=cur_link, prev=prev_link,
                    acc_cur=mgmt_mc if RULES_MODE else mgmt_accum_col(mon),
                    acc_prev=mgmt_pc if RULES_MODE else mgmt_accum_col(mon - 1),
                )
                _set_formula(w2, coord, formula, prov, spec,
                             "2025 管理费用（逐表特例）")
                continue
            src = (rule_formula(spec, "mgmt2025", row, cur_link, prev_link,
                                out_link, mgmt_mc, mgmt_pc, shift=rule_mgmt)
                   if RULES_MODE else w2[f"{prev_col}{row}"].value)
            if src is None:
                continue
            # 规则表模式已在 rule_formula 内平移过，不能再 apply 一次
            value = src if RULES_MODE else (
                rule_mgmt.apply(src) if is_formula(src) else src)
            _set_formula(w2, coord, value, prov, spec,
                         "2025 管理费用（规则表生成）" if RULES_MODE
                         else "2025 管理费用（P001 平移）",
                         "规则表" if RULES_MODE else f"{prev_col}{row}")
        # 其他管理费用 / 合计行
        for row in sorted({spec.mgmt2025_other_row, spec.mgmt2025_total_row}):
            src = (rule_formula(spec, "mgmt2025", row, cur_link, prev_link,
                                out_link, mgmt_mc, mgmt_pc, shift=rule_mgmt)
                   if RULES_MODE else w2[f"{prev_col}{row}"].value)
            if src is None:
                continue
            # 规则表模式已在 rule_formula 内平移过，不能再 apply 一次
            value = src if RULES_MODE else (
                rule_mgmt.apply(src) if is_formula(src) else src)
            _set_formula(w2, f"{cur_col}{row}", value, prov, spec,
                         "2025 管理费用合计行（规则表生成）" if RULES_MODE
                         else "2025 管理费用合计行（P001 平移）",
                         "规则表" if RULES_MODE else f"{prev_col}{row}")
        total_formula = w2[f"{cur_col}{spec.mgmt2025_total_row}"].value
        if is_formula(total_formula):
            for m2 in range(mon + 1, min(spec.mgmt2025_future_until, 12) + 1):
                col = month_col(m2)
                delta = column_index_from_string(col) - column_index_from_string(cur_col)
                _set_formula(w2, f"{col}{spec.mgmt2025_total_row}",
                             ShiftRule(col_shift=delta).apply(total_formula),
                             prov, spec, "未来月份合计行补齐")

    _limit_totals(ws, spec.grand_total_row, cur_col, prov, spec)
    if spec.fill_mgmt2025 and mgmt_name in wb.sheetnames:
        _limit_totals(wb[mgmt_name], spec.mgmt2025_total_row, cur_col, prov, spec)
        if spec.key == "palu":
            _repair_palu_links(ws, wb[mgmt_name], pl_cur, prov, spec)

    # ---- 4. 一次性历史列固化（值取自原始模板公式缓存，不硬编码答案） ----
    # ("prev", row) 落在上月列（随上报月份变化），("cur", row) 落在本月列。
    def history_col(role: str) -> str:
        return cur_col if role == "cur" else prev_col

    # 规则表模式下财务模板的历史列已清理完毕，跳过整段固化以确保历史零改动。
    for role, row in sorted(() if RULES_MODE else spec.history_round):
        coord = f"{history_col(role)}{row}"
        value = ws[coord].value
        if is_formula(value) and not value.startswith("=ROUND("):
            _set_formula(ws, coord, f"=ROUND({value[1:]},0)", prov, spec,
                         "历史列消除浮点小数")
    for role, row in sorted(
        frozenset() if RULES_MODE else spec.history_hard | spec.history_int
    ):
        coord = f"{history_col(role)}{row}"
        cached = ssnap[coord].value
        if cached is None:
            result.warnings.append(f"{spec.label} {coord} 模板无缓存值，未固化")
            continue
        category = "历史列固化（模板缓存）"
        if (role, row) in spec.history_int and isinstance(cached, (int, float)):
            # 截去小数但保留符号（int() 对负数同样向零取整，与财务口径一致）
            cached = int(cached)
            category = "历史列固化（截去显示小数）"
        _set_formula(ws, coord, cached, prov, spec, category,
                     f"data_only!{coord}")

    # ---- 5. 保存 + 注入外链部件 ------------------------------------------
    buf = io.BytesIO()
    wb.save(buf)
    data = buf.getvalue()
    if RULES_MODE:
        # 上月外链被差额链 / 2025 累计列引用；缓存必须从上月源报表写全，
        # 否则 WPS 重算时会像旧模板那样整列 #REF!。
        prev_target = f"{spec.report_stem}{prev_period}.XLS"
        prev_cache = collect_link_cache(wb, prev_link, prev_book)
        data = inject_external_link(
            data, prev_target, list(prev_book.sheet_names()), prev_cache, prev_link,
        )
        result.warnings.append(
            f"已注入 [{prev_link}] -> {prev_target}"
            f"（缓存 {sum(len(v) for v in prev_cache.values())} 个单元格）"
        )
    cache = collect_link_cache(wb, cur_link, book)
    data = inject_external_link(
        data, target_name, list(book.sheet_names()), cache, cur_link,
    )
    # 模板自带外链普遍残缺（9 月那条常只剩几格缓存），WPS 重算时缺格按 0
    # 算，历史列/本月列整片变 0。这里按外链文件名里的月份匹配已上传的源报表，
    # 能对上的直接用真实数值重建缓存；对不上的月份保留模板缓存，再缺才补 0。
    period_books: dict[int, object] = {}
    for idx, filename in link_map.items():
        if prev_period in filename:
            period_books[idx] = prev_book
        elif period in filename:
            period_books[idx] = book
    period_books[prev_link] = prev_book
    period_books[cur_link] = book
    result.data = ensure_link_cells(data, wb, template, period_books)
    # openpyxl 保存会清空全部公式缓存，WPS 在「外链不更新」时不重算，
    # 财务看到的整列空白由此而来。这里用同一份文件的外链缓存算一遍写回 <v>。
    result.data, filled = fill_formula_caches(result.data, wb, snap)
    result.warnings.append(f"已写入公式数值缓存 {filled} 格")
    result.data = harden_workbook_links(result.data)
    result.warnings.append(
        f"已注入 [{cur_link}] -> {target_name}（缓存 {sum(len(v) for v in cache.values())} 个单元格）"
    )
    snap.close()
    return result


# --------------------------------------------------------------------------
# 复现比对
# --------------------------------------------------------------------------


def _cell_text(value, link_map: dict[int, str]) -> str:
    if value is None:
        return ""
    if is_formula(value):
        return normalize_links(value, link_map)
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def reproduce(generated: bytes, reference: bytes, spec: RegionSpec) -> list[dict]:
    """全表逐格比对；外链索引按文件名归一化，消除冗余外链的假差异。"""
    gen_parts, ref_parts = _zip_parts(generated), _zip_parts(reference)
    gen_map, ref_map = external_link_map(gen_parts), external_link_map(ref_parts)
    gwb = openpyxl.load_workbook(io.BytesIO(generated), data_only=False, keep_links=True)
    rwb = openpyxl.load_workbook(io.BytesIO(reference), data_only=False, keep_links=True)
    diffs: list[dict] = []
    for sheet in gwb.sheetnames:
        if sheet not in rwb.sheetnames:
            continue
        gws, rws = gwb[sheet], rwb[sheet]
        max_row = max(gws.max_row, rws.max_row)
        max_col = max(gws.max_column, rws.max_column)
        for row in range(1, max_row + 1):
            for col in range(1, max_col + 1):
                gc, rc = gws.cell(row=row, column=col), rws.cell(row=row, column=col)
                expected, actual = (_cell_text(rc.value, ref_map),
                                    _cell_text(gc.value, gen_map))
                if expected == actual:
                    continue
                diffs.append({
                    "region": spec.label, "sheet": sheet, "cell": gc.coordinate,
                    "expected": expected[:300], "actual": actual[:300],
                    "match": False,
                })
    gwb.close()
    rwb.close()
    return diffs


# --------------------------------------------------------------------------
# 双口径校验（Python 侧独立累加，不依赖 Excel 公式缓存）
# --------------------------------------------------------------------------


def _region_2026_values(spec: RegionSpec, book, mon: int) -> dict[str, float]:
    """单地 2026 当月 / 累计：利润表净利润、收入成本表毛利、管理费用表合计。"""
    sh = book.sheet_by_name("收入成本表")
    gross_month = gross_accum = 0.0
    month_label = f"本年{mon}月实际"
    for col in range(min(sh.ncols, 140)):
        label = str(sh.cell_value(3, col)).strip()
        if label == month_label:
            gross_month += _num(sh.cell_value(7, col))
        elif label == "本年累计实际":
            gross_accum += _num(sh.cell_value(7, col))
    return {
        "net_month": _num(xls_value(book, spec.profit_sheet, "C60")),
        "net_accum": _num(xls_value(book, spec.profit_sheet, "D60")),
        "gross_month": gross_month,
        "gross_accum": gross_accum,
        "mgmt_month": _num(xls_value(book, spec.mgmt_sheet, "D5")),
        "mgmt_accum": _num(xls_value(book, spec.mgmt_sheet, "E5")),
    }


def _region_2025_values(spec: RegionSpec, book) -> dict[str, float]:
    """单地 2025 同期累计：列位按表头标签定位，不写死字母。"""
    profit_col = _label_column(book, spec.profit_sheet, "上年同期累计")
    net = revenue = cost = 0.0
    if profit_col is not None:
        sh = book.sheet_by_name(spec.profit_sheet)
        net = _num(sh.cell_value(59, profit_col))
        revenue = _num(sh.cell_value(3, profit_col))
        cost = _num(sh.cell_value(19, profit_col))
    mgmt_col = _label_column(book, spec.mgmt_sheet, "上年同期累计", last=True)
    mgmt = 0.0
    if mgmt_col is not None:
        mgmt = _num(book.sheet_by_name(spec.mgmt_sheet).cell_value(4, mgmt_col))
    return {
        "net": net, "gross": revenue - cost, "mgmt": mgmt,
    }


def audit_output(result, template, year, mon, current, previous, salaries=None):
    """从最终 xlsx 读取保存值，以模板历史和独立源表口径交叉核对。"""
    spec = REGION_BY_KEY[result.key]
    saved = openpyxl.load_workbook(io.BytesIO(result.data), data_only=True, keep_links=False)
    original = openpyxl.load_workbook(io.BytesIO(template), data_only=True, keep_links=False)
    issues = []
    count = 0
    col = month_col(mon)
    pl_row = spec.pl_row + mon - 8
    main = saved[main_sheet(year)]

    def check(sheet, coord, expected, reason):
        nonlocal count
        count += 1
        actual = sheet[coord].value
        if not isinstance(actual, (float, int)) or not math.isclose(
                actual, expected, abs_tol=0.005, rel_tol=0):
            issues.append(f"{sheet.title}!{coord} {reason}，应为 {expected}，实际 {actual}")

    try:
        areas = [(main, spec.grand_total_row)]
        prior_name = spec.mgmt2025_sheet or mgmt_sheet(year)
        if spec.fill_mgmt2025 and prior_name in saved.sheetnames:
            areas.append((saved[prior_name], spec.mgmt2025_total_row))
        for sheet, end in areas:
            for row in range(2, end + 1):
                for m in range(1, mon):
                    addr = f"{month_col(m)}{row}"
                    old = original[sheet.title][addr].value
                    if isinstance(old, (float, int)):
                        check(sheet, addr, old, "历史金额变化")
                if (sheet[f"N{row}"].value is not None or original[sheet.title][f"N{row}"].value is not None
                        or (sheet is main and row == end)):
                    total = sum(_num(sheet.cell(row, m + 1).value) for m in range(1, mon + 1))
                    check(sheet, f"N{row}", total, "截至本月累计")
        for row in range(spec.pl_row - 7, pl_row):
            for letter in "BCDEFGHIJ":
                addr = f"{letter}{row}"
                old = original[main.title][addr].value
                if isinstance(old, (float, int)):
                    check(main, addr, old, "历史利润简表")
        src = _region_2026_values(spec, current, mon)
        salary = result.exec_salary or 0
        check(main, f"{col}{spec.grand_total_row}", src["mgmt_month"] + salary, "当月管理费用")
        check(main, f"E{pl_row}", src["mgmt_month"] + salary, "管理费用引用")
        check(main, f"H{pl_row}", src["net_month"], "当月净利润")
        check(main, f"B{pl_row}", src["gross_month"] + salary, "当月毛利")
        if spec.has_exec_salary and salaries:
            if salaries.get("accum") is not None:
                check(main, f"N{spec.exec_salary_row}", salaries["accum"], "本年累计工资与录入不符")
            if salaries.get("prev_accum") is not None:
                if prior_name not in saved.sheetnames:
                    issues.append(f"缺少{prior_name}，无法复核上年同期工资")
                else:
                    prior = saved[prior_name]
                    check(prior, "N11", salaries["prev_accum"], "上年同期累计工资与录入不符")
                    history = [original[prior_name].cell(11, m + 1).value for m in range(1, mon)]
                    if all(isinstance(v, (int, float)) for v in history):
                        check(prior, col + "11", salaries["prev_accum"] - sum(history), "上年同期单月工资")
                    else:
                        issues.append(f"{prior_name} 第11行历史工资不完整，请核对原模板")
        if spec.key == "palu":
            now = _region_2025_values(spec, current)
            prev = _region_2025_values(spec, previous)
            for letter, metric in (("C", "gross"), ("I", "net"), ("F", "mgmt")):
                check(main, f"{letter}{pl_row}", now[metric] - prev[metric], "上年同期单月")
            prior = saved[prior_name]
            columns = [_label_column(b, spec.mgmt_sheet, "上年同期累计", last=True)
                       for b in (current, previous)]
            if None in columns:
                raise ProfitCenterError(f"{spec.label} 管理费用表缺少上年同期累计列")
            def amount(book, idx, rows):
                sheet = book.sheet_by_name(spec.mgmt_sheet)
                return sum(_num(sheet.cell_value(row - 1, idx)) for row in rows)
            subtotal = _num(prior[col + "11"].value)
            for dest, rows in PALU_PRIOR_ROWS.items():
                expected = amount(current, columns[0], rows) - amount(previous, columns[1], rows)
                check(prior, col + str(dest), expected, "上年同期管理费用明细")
                subtotal += expected
            check(prior, col + "12", subtotal, "人工费用小计")
            check(prior, col + "13", now["mgmt"] - prev["mgmt"] - subtotal, "其他管理费用")
            check(prior, col + "14", now["mgmt"] - prev["mgmt"], "上年同期管理费用合计")
            for m in range(1, mon):
                ref = saved[prior_name][f"{month_col(m)}14"].value
                if isinstance(ref, (float, int)):
                    check(main, f"F{spec.pl_row + m - 8}", ref, "历史管理费用引用")
        if (year, mon) >= (2026, 11):
            if spec.key in ("batam", "jakarta"):
                travel = sum(_num(xls_value(current, spec.mgmt_sheet, f"D{r}")) for r in (13, 14))
                check(main, col + ("7" if spec.key == "batam" else "6"), travel, "差旅费")
                def prior_travel(book):
                    idx = _label_column(book, spec.mgmt_sheet, "上年同期累计", last=True)
                    if idx is None:
                        raise ProfitCenterError(f"{spec.label} 管理费用表缺少上年同期累计列")
                    sheet = book.sheet_by_name(spec.mgmt_sheet)
                    return sum(_num(sheet.cell_value(r, idx)) for r in (12, 13))
                check(saved[prior_name], col + "6", prior_travel(current) - prior_travel(previous),
                      "上年同期差旅费")
            if spec.key == "semarang":
                check(main, col + "5", _num(xls_value(current, spec.mgmt_sheet, "D10")), "年度奖金")
    finally:
        saved.close()
        original.close()
    return {"region": spec.label, "count": count, "issues": issues}


def collect_totals(period: str, prev_period: str,
                   report_books: dict[tuple[str, str], xlrd.book.Book]) -> dict[str, float]:
    """从四地源报表独立累加各口径金额，供校验与对账表共用。

    所有「上年同期累计」列按表头标签定位（各地列位不同），不再写死列字母。
    2025 同期单月按 SOP V2.1 §02 R3：当期累计 − 上期累计，分别计算三项指标。
    """
    mon = int(period[-2:])  # period 是 202610 这类文件标记，不是 YYYY-MM
    keys = (
        "net_month", "net_accum", "net_2025_accum", "net_2025_month",
        "gross_month", "gross_accum", "gross_2025_accum", "gross_2025_month",
        "mgmt_month", "mgmt_accum", "mgmt_2025_accum", "mgmt_2025_month",
    )
    totals: dict[str, float] = {k: 0.0 for k in keys}
    for spec in REGIONS:
        cur = report_books[spec.key, period]
        prev = report_books[spec.key, prev_period]
        c26 = _region_2026_values(spec, cur, mon)
        c25 = _region_2025_values(spec, cur)
        p25 = _region_2025_values(spec, prev)
        totals["net_month"] += c26["net_month"]
        totals["net_accum"] += c26["net_accum"]
        totals["gross_month"] += c26["gross_month"]
        totals["gross_accum"] += c26["gross_accum"]
        totals["mgmt_month"] += c26["mgmt_month"]
        totals["mgmt_accum"] += c26["mgmt_accum"]
        for metric, key in (("net", "net"), ("gross", "gross"), ("mgmt", "mgmt")):
            totals[f"{key}_2025_accum"] += c25[metric]
            totals[f"{key}_2025_month"] += c25[metric] - p25[metric]
    return totals


def collect_rolling(period: str, prev_period: str,
                    report_books: dict[tuple[str, str], xlrd.book.Book]) -> list[dict]:
    """累计滚动勾稽（SOP V2.1 §02 R2/R3、§04）。

    2026：上月累计 + 本月单月 = 本月累计；2025：同期单月由当期累计 −
    上期累计差值法得到（按定义恒等，仅作留痕）。差额保留在对账表，
    不自动抹平；净利润差额必须追查税费/跨公司调整/归属月份/报表版本
    并取得授权后才能修改历史月份。
    """
    mon = int(period[-2:])  # period 是 202610 这类文件标记，不是 YYYY-MM
    rows: list[dict] = []

    def add(region, metric, scope, label, prev_accum, month, cur_accum, note):
        delta = cur_accum - (prev_accum + month)
        rows.append({
            "地区": region, "指标": label, "口径": scope,
            "上月累计": round(prev_accum, 2), "本月单月": round(month, 2),
            "本月累计": round(cur_accum, 2), "滚动差额": round(delta, 2),
            # 源报表累计/单月可能各有 1–2 IDR 的四舍五入尾差；滚动勾稽只容忍
            # 10 IDR 以内的取整噪声，重大差额一律留痕核实，绝不自动抹平。
            "状态": "对平" if abs(delta) <= 10 else "需核实", "说明": note,
        })

    net_note = ("净利润累计不平须核实税费/跨公司调整/归属办事处/归属月份及"
                "原报与修订版本，取得授权后才可调整，禁止自动抹平（SOP §04）")
    other_note = "请核实跨期调整依据；未确认差额留在对账表，不直接改原表"
    for spec in REGIONS:
        cur = report_books[spec.key, period]
        prev = report_books[spec.key, prev_period]
        c26 = _region_2026_values(spec, cur, mon)
        p26 = _region_2026_values(spec, prev, mon - 1)
        c25 = _region_2025_values(spec, cur)
        p25 = _region_2025_values(spec, prev)
        for key, label, note in (
            ("net", "净利润-2026", net_note),
            ("gross", "毛利润-2026", other_note),
            ("mgmt", "管理费用-2026", other_note),
        ):
            add(spec.label, key, "2026 本年累计", label,
                p26[f"{key}_accum"], c26[f"{key}_month"],
                c26[f"{key}_accum"], note)
        for key, label in (("net", "净利润-2025"),
                           ("gross", "毛利润-2025"),
                           ("mgmt", "管理费用-2025")):
            add(spec.label, key, "2025 同期累计", label,
                p25[key], c25[key] - p25[key], c25[key],
                "同期单月按当期累计−上期累计差值法取数（SOP §02 R3），仅作留痕")

    # 合计行：四地差额相加，便于一眼看到整体是否存在跨期调整
    for key, label, note in (
        ("net", "净利润-2026", net_note),
        ("gross", "毛利润-2026", other_note),
        ("mgmt", "管理费用-2026", other_note),
        ("net", "净利润-2025", "同期累计直接取源报表，单月为差值法结果"),
        ("gross", "毛利润-2025", "同期累计直接取源报表，单月为差值法结果"),
        ("mgmt", "管理费用-2025", "同期累计直接取源报表，单月为差值法结果"),
    ):
        picked = [r for r in rows
                  if r["指标"] == label and r["口径"] == (
                      "2026 本年累计" if "2026" in label else "2025 同期累计")]
        add("四地合计", key, picked[0]["口径"], label,
            sum(r["上月累计"] for r in picked),
            sum(r["本月单月"] for r in picked),
            sum(r["本月累计"] for r in picked), note)
    return rows


def _norm_cn_label(value) -> str:
    """把「办公费 \\nOffice expenses」之类的标签归一成中文键。"""
    if value is None:
        return ""
    text = str(value).split("\n")[0]
    return re.sub(r"\s+", "", text).strip()


def _source_label_row(book, sheet_name: str, label: str) -> int | None:
    """按科目标签定位源报表行（1-based），不依赖固定行号或工作表顺序。"""
    try:
        sh = book.sheet_by_name(sheet_name)
    except Exception:
        return None
    for row in range(min(sh.nrows, 40)):
        if _norm_cn_label(sh.cell_value(row, 2)) == label:
            return row + 1
    return None


def collect_mgmt_details(inputs: Inputs, period: str,
                         report_books: dict[tuple[str, str], xlrd.book.Book],
                         exec_salaries: dict[str, dict[str, float | None]]) -> list[dict]:
    """管理费用逐项核对（SOP V2.1 §05）。

    2026 当月/累计：印尼《管理费用表-考核》逐项 vs 四地源报表逐项相加，
    **不含**高管工资重分类；高管工资单列解释。2025 只核累计总额，
    并保留「长期待摊费用 681,818」历史分类差异的提示。
    """
    wb = openpyxl.load_workbook(
        io.BytesIO(inputs.indonesia or b""), data_only=True, read_only=True
    )
    rows: list[dict] = []
    try:
        mg = wb["管理费用表-考核"]
        for r in range(6, 34):
            label = _norm_cn_label(mg.cell(r, 3).value)
            if not label:
                continue
            bench_month = _num(mg.cell(r, 4).value)
            bench_accum = _num(mg.cell(r, 5).value)
            off_month = off_accum = 0.0
            for spec in REGIONS:
                book = report_books[spec.key, period]
                src_row = _source_label_row(book, spec.mgmt_sheet, label)
                if src_row is None:
                    continue
                off_month += _num(xls_value(book, spec.mgmt_sheet, f"D{src_row}"))
                off_accum += _num(xls_value(book, spec.mgmt_sheet, f"E{src_row}"))
            for scope, bench, office in (
                ("当月", bench_month, off_month),
                ("1—当月累计", bench_accum, off_accum),
            ):
                delta = office - bench
                rows.append({
                    "项目": label, "口径": scope,
                    "考核金额": round(bench, 2), "四地合计": round(office, 2),
                    "差额": round(delta, 2), "高管工资重分类": "",
                    "状态": "对平" if abs(delta) < 1 else "需核实",
                    "说明": "源报表逐项相加，不含重分类",
                })

        # 2025 只要求同期累计总额同口径对平（SOP §05）
        bench_2025 = _num(mg["G5"].value)
        off_2025 = sum(
            _region_2025_values(spec, report_books[spec.key, period])["mgmt"]
            for spec in REGIONS
        )
        delta_2025 = off_2025 - bench_2025
        approved = abs(abs(delta_2025) - 681818) < 1
        rows.append({
            "项目": "管理费用合计", "口径": "2025 同期累计",
            "考核金额": round(bench_2025, 2), "四地合计": round(off_2025, 2),
            "差额": round(delta_2025, 2), "高管工资重分类": "",
            "状态": ("已批准历史差异" if approved else
                     ("对平" if abs(delta_2025) < 1 else "需核实")),
            "说明": ("2025 长期待摊费用/其他费用 681,818 IDR 为已批准分类差异，"
                     "非通用容差（SOP §05）" if approved else
                     "2025 同期累计总额按源报表真实累计列取数"),
        })
    finally:
        wb.close()

    for scope, key in (("当月", "month"), ("1—当月累计", "accum"),
                       ("2025 同期累计", "prev_accum")):
        salary = sum(_num(v.get(key)) for v in exec_salaries.values())
        rows.append({
            "项目": "高管工资（成本转管理费用）", "口径": scope,
            "考核金额": "", "四地合计": "", "差额": round(salary, 2),
            "高管工资重分类": round(salary, 2), "状态": "重分类说明",
            "说明": "毛利+、管理费用+、净利润不变；逐项明细不含该金额（SOP §03）",
        })
    return rows


def december_prefill_audit(inputs: Inputs, year: int, mon: int) -> list[dict]:
    """识别模板里的 12 月预填/预测值并声明排除（SOP V2.1 §02 R5）。

    累计金额只取源报表「本年累计实际」列；模板 12 月列不参与任何
    1—11 月实际累计计算。这里把预填值列出来作为审计留痕。
    """
    dec_col = month_col(12)
    rows: list[dict] = []
    for spec in REGIONS:
        wb = openpyxl.load_workbook(
            io.BytesIO(inputs.templates[spec.key]), data_only=False
        )
        hits: list[str] = []
        try:
            if main_sheet(year) in wb.sheetnames:
                ws = wb[main_sheet(year)]
                for row in range(1, ws.max_row + 1):
                    value = ws[f"{dec_col}{row}"].value
                    if value not in (None, "") and (
                        isinstance(value, (int, float)) or is_formula(value)
                    ):
                        hits.append(f"{main_sheet(year)}!{dec_col}{row}")
            pl_dec = spec.pl_row + (12 - 8)  # config.pl_row 基准为 8 月行
            if main_sheet(year) in wb.sheetnames:
                ws = wb[main_sheet(year)]
                for col in ("B", "C", "E", "F", "H", "I"):
                    if ws[f"{col}{pl_dec}"].value not in (None, ""):
                        hits.append(f"{main_sheet(year)}!{col}{pl_dec}")
            mg25 = spec.mgmt2025_sheet or mgmt_sheet(year)
            if mg25 in wb.sheetnames:
                ws2 = wb[mg25]
                for row in range(1, ws2.max_row + 1):
                    value = ws2[f"{dec_col}{row}"].value
                    if value not in (None, "") and (
                        isinstance(value, (int, float)) or is_formula(value)
                    ):
                        hits.append(f"{mg25}!{dec_col}{row}")
        finally:
            wb.close()
        rows.append({
            "利润中心": spec.label,
            "12月预填/公式位置数": len(hits),
            "示例": "、".join(hits[:6]) + ("…" if len(hits) > 6 else ""),
            "处理": ("12 月为实际月份，按源报表累计取数"
                     if mon == 12 else
                     "已排除：1—11 月累计只取源报表「本年累计实际」列"),
        })
    return rows


def _used_bounds(ws):
    """按非空单元格算实际使用范围。

    openpyxl 会丢弃尾部只有样式、没有内容的空行（模板 15 行 → 结果 14 行），
    这不构成 SOP 禁止的「新增行列」。结构自检应比较真实使用范围。
    """
    max_row = max_col = 0
    for row in ws.iter_rows():
        for cell in row:
            if cell.value not in (None, ""):
                max_row = max(max_row, cell.row)
                max_col = max(max_col, cell.column)
    return max_row, max_col


def structural_selfcheck(results: list[RegionResult],
                         inputs: Inputs) -> list[dict]:
    """交付前文件结构 / 非授权单元格差异检查（SOP V2.1 §06/§08）。"""
    rows: list[dict] = []
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    for result in results:
        issues: list[str] = []
        template = inputs.templates[result.key]
        twb = openpyxl.load_workbook(io.BytesIO(template), data_only=False,
                                     keep_links=True)
        gwb = openpyxl.load_workbook(io.BytesIO(result.data), data_only=False,
                                     keep_links=True)
        authorized = {
            (row["工作表"], row["单元格"]) for row in result.provenance
        }
        try:
            if twb.sheetnames != gwb.sheetnames:
                issues.append("工作表名称或顺序变化")
            for sheet in twb.sheetnames:
                if sheet not in gwb.sheetnames:
                    continue
                ts, gs = twb[sheet], gwb[sheet]
                t_rows, t_cols = _used_bounds(ts)
                g_rows, g_cols = _used_bounds(gs)
                if (t_rows, t_cols) != (g_rows, g_cols):
                    issues.append(f"{sheet}: 行列规模变化")
                if {str(r) for r in ts.merged_cells.ranges} != {
                    str(r) for r in gs.merged_cells.ranges
                }:
                    issues.append(f"{sheet}: 合并单元格变化")
                for row in range(1, max(t_rows, g_rows) + 1):
                    for col in range(1, max(t_cols, g_cols) + 1):
                        coord = f"{get_column_letter(col)}{row}"
                        if (sheet, coord) in authorized:
                            continue
                        if ts.cell(row, col).value != gs.cell(row, col).value:
                            if len(issues) < 20:
                                issues.append(f"{sheet}!{coord}: 非授权单元格变化")
        finally:
            twb.close()
            gwb.close()

        parts = _zip_parts(result.data)
        wb_xml = parts.get("xl/workbook.xml", b"").decode("utf-8", "ignore")
        for attr in ("updateLinks=\"never\"",
                     "saveExternalLinkValues=\"1\"",
                     "fullCalcOnLoad=\"1\""):
            if attr not in wb_xml:
                issues.append(f"workbook.xml 缺少 {attr}")

        tmap = external_link_map(_zip_parts(template))
        gmap = external_link_map(parts)
        for name in tmap.values():
            if name not in gmap.values():
                issues.append(f"外链丢失：{name}")

        refs: set[tuple[int, str, str]] = set()
        gwb2 = openpyxl.load_workbook(io.BytesIO(result.data), data_only=False,
                                      keep_links=True)
        try:
            for ws in gwb2.worksheets:
                for row in ws.iter_rows():
                    for cell in row:
                        if is_formula(cell.value):
                            for idx, sheet, coord in external_refs(cell.value):
                                refs.add((int(idx), sheet, coord))
        finally:
            gwb2.close()
        missing = 0
        for idx, sheet, coord in refs:
            xml = parts.get(f"xl/externalLinks/externalLink{idx}.xml")
            if xml is None:
                missing += 1
                continue
            root = ET.fromstring(xml)
            names = [e.get("val") for e in root.findall(
                f".//{ns}sheetNames/{ns}sheetName")]
            have = set()
            for sd in root.findall(f".//{ns}sheetData"):
                sid = int(sd.get("sheetId"))
                sname = names[sid] if sid < len(names) else ""
                for cell in sd.findall(f".//{ns}cell"):
                    have.add((sname, cell.get("r")))
            if (sheet, coord) not in have:
                missing += 1
        if missing:
            issues.append(f"外链缓存缺失 {missing} 格")

        rows.append({
            "利润中心": result.label,
            "工作表/顺序": "一致" if "工作表名称或顺序变化" not in issues else "变化",
            "行列与合并": "一致" if not any(
                "行列规模" in x or "合并单元格" in x for x in issues) else "变化",
            "非授权改动": "0" if not any(
                "非授权单元格" in x for x in issues) else str(
                sum(1 for x in issues if "非授权单元格" in x)),
            "外链缓存": "完整" if not missing else f"缺 {missing} 格",
            "状态": "通过" if not issues else "未通过",
            "问题": "；".join(issues[:20]) if issues else "",
        })
    return rows


def verify(inputs: Inputs, period: str, prev_period: str,
           exec_salaries: dict[str, dict[str, float | None]],
           report_books: dict[tuple[str, str], xlrd.book.Book]) -> list[dict]:
    """双口径校验：Python 侧从源报表独立累加 vs 印尼考核表。

    ``exec_salaries`` 为按地区分的三口径高管工资
    ``{key: {"month": x, "accum": y, "prev_accum": z}}``。重分类金额**只认**
    这三笔可核实录入，不再用考核表「技术及外包服务支出」(C32/D32) 兜底。
    """
    benchmark = indonesia_values(inputs.indonesia)
    totals = collect_totals(period, prev_period, report_books)

    def salary_sum(key: str) -> float:
        return sum(
            _num(v.get(key)) for v in exec_salaries.values()
        )

    def salary_entered(key: str) -> bool:
        """两个工资地区都已录入该口径（含明确填写的 0）。"""
        return all(exec_salaries.get(r.key, {}).get(key) is not None
                   for r in REGIONS if r.has_exec_salary)

    # 三口径分别取数，严禁互相复用（SOP V2.1 §03）
    exec_month = salary_sum("month")
    exec_accum = salary_sum("accum")
    exec_prev_accum = salary_sum("prev_accum")
    entered = {
        "当月": salary_entered("month"),
        "全年累计": salary_entered("accum"),
        "上年同期累计": salary_entered("prev_accum"),
    }

    # 简表口径 = 源报表口径 + 同口径高管工资重分类（成本转管理费用，净利不变）
    gross_month = totals["gross_month"] + exec_month
    gross_accum = totals["gross_accum"] + exec_accum
    gross_2025_accum = totals["gross_2025_accum"] + exec_prev_accum
    mgmt_month = totals["mgmt_month"] + exec_month
    mgmt_accum = totals["mgmt_accum"] + exec_accum
    mgmt_2025_accum = totals["mgmt_2025_accum"] + exec_prev_accum
    amounts = {
        "gross_month": gross_month, "gross_accum": gross_accum,
        "gross_2025_accum": gross_2025_accum,
        "mgmt_month": mgmt_month, "mgmt_accum": mgmt_accum,
        "mgmt_2025_accum": mgmt_2025_accum,
        "net_month": totals["net_month"], "net_accum": totals["net_accum"],
        "net_2025_accum": totals["net_2025_accum"],
    }

    def check(name, scope, value, benchmark_value, note="", kind="strict"):
        delta = value - benchmark_value
        if kind == "explain":
            # 重分类口径：只有该口径录入了可核实高管工资，才严格校验
            # 「差额 == 录入金额」；未录入时不武断判 FAIL，改为提示无法验收。
            if entered.get(scope, False):
                expected = {
                    "当月": exec_month, "全年累计": exec_accum,
                    "上年同期累计": exec_prev_accum,
                }.get(scope, 0.0)
                passed = abs(delta - expected) < 1e-6
            else:
                passed = True  # 仅列示，note 明确提示未录入
        elif kind == "info":
            passed = True
        else:
            passed = abs(delta) < 1e-6
        return {
            "name": name, "scope": scope, "sum": round(value, 2),
            "benchmark": round(benchmark_value, 2), "delta": round(delta, 2),
            "pass": passed, "note": note,
            "unverified": kind == "explain" and not entered.get(scope, False),
        }

    def salary_note(scope: str, base: str) -> str:
        return base if entered.get(scope, False) else (
            "该口径未录入可核实高管工资，重分类差额无法验收，请补录"
        )

    b = benchmark
    return [
        check("净利润-2026", "当月", totals["net_month"], b["net_cur_month"]),
        check("净利润-2026", "全年累计", totals["net_accum"], b["net_cur_accum"]),
        check("净利润-2025", "全年累计", totals["net_2025_accum"], b["net_2025_accum"]),
        check("净利润-增减", "全年累计",
              totals["net_accum"] - totals["net_2025_accum"], b["net_delta_accum"]),
        check("净利润-2025", "当月", totals["net_2025_month"], 0,
              "印尼表无上年同期当月基准，仅列示", kind="info"),
        check("毛利润", "当月", gross_month, b["gross_month"],
              salary_note("当月", f"源报表 + 当月可核实高管工资 {exec_month:,.0f}，差额应等于该金额"),
              kind="explain"),
        check("毛利润", "全年累计", gross_accum, b["gross_accum"],
              salary_note("全年累计", f"源报表 + 累计可核实高管工资 {exec_accum:,.0f}"),
              kind="explain"),
        check("毛利润", "上年同期累计", gross_2025_accum, b["gross_2025_accum"],
              salary_note("上年同期累计", f"源报表 + 上年同期可核实高管工资 {exec_prev_accum:,.0f}"),
              kind="explain"),
        check("管理费用", "当月", mgmt_month, b["mgmt_month"],
              salary_note("当月", f"源报表 + 当月可核实高管工资 {exec_month:,.0f}"),
              kind="explain"),
        check("管理费用", "全年累计", mgmt_accum, b["mgmt_accum"],
              salary_note("全年累计", f"源报表 + 累计可核实高管工资 {exec_accum:,.0f}"),
              kind="explain"),
        check("管理费用", "上年同期累计", mgmt_2025_accum, b["mgmt_2025_accum"],
              salary_note("上年同期累计", f"源报表 + 上年同期可核实高管工资 {exec_prev_accum:,.0f}"),
              kind="explain"),
    ]


# --------------------------------------------------------------------------
# 报告 / 结果包
# --------------------------------------------------------------------------


def _safe_text(ws, coord: str, value):
    """明细表里的外部文本一律强制字符串，杜绝公式注入。"""
    cell = ws[coord]
    cell.value = "" if value is None else str(value)
    cell.data_type = "s"


def build_provenance_xlsx(rows: list[dict]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "取数明细"
    headers = ["利润中心", "工作表", "单元格", "类别", "写入值", "来源"]
    for col, head in enumerate(headers, 1):
        _safe_text(ws, f"{get_column_letter(col)}1", head)
    for r, row in enumerate(rows, 2):
        for c, head in enumerate(headers, 1):
            _safe_text(ws, f"{get_column_letter(c)}{r}", row.get(head, ""))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _append_table_sheet(wb, title: str, headers: list[str], rows: list[dict],
                        widths: tuple[int, ...] | None = None):
    """统一的纯文本/数值表格 Sheet，文本强制字符串防公式注入。"""
    ws = wb.create_sheet(title)
    for col, head in enumerate(headers, 1):
        _safe_text(ws, f"{get_column_letter(col)}1", head)
        ws.cell(row=1, column=col).font = openpyxl.styles.Font(bold=True)
    for r, row in enumerate(rows, 2):
        for col, head in enumerate(headers, 1):
            value = row.get(head, "")
            cell = ws.cell(row=r, column=col)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                cell.value = value
                if "金额" in head or "累计" in head or "单月" in head or "差额" in head:
                    cell.number_format = "#,##0"
            else:
                _safe_text(ws, f"{get_column_letter(col)}{r}", value)
    ws.freeze_panes = "A2"
    for col, width in enumerate(widths or (16,) * len(headers), 1):
        ws.column_dimensions[get_column_letter(col)].width = width
    return ws


def build_reconciliation_xlsx(inputs: Inputs, month: str, period: str,
                              prev_period: str,
                              exec_salaries: dict[str, dict[str, float | None]],
                              report_books: dict[tuple[str, str], xlrd.book.Book],
                              rolling: list[dict] | None = None,
                              mgmt_details: list[dict] | None = None,
                              prefill: list[dict] | None = None,
                              structure: list[dict] | None = None) -> bytes:
    """生成集团考核对账表（SOP V2.1 §06/§07 正式交付物）。

    逐行给出 9 项指标（毛利/管理费用/净利润 × 当月/累计/上年同期累计），
    列：原始总表金额、办事处金额、可核实高管工资、原始差额、同口径差额、
    来源与版本。金额一律 Python 侧独立累加，不读公式缓存。
    """
    b = indonesia_values(inputs.indonesia)
    totals = collect_totals(period, prev_period, report_books)

    def salary_sum(key: str) -> float:
        return sum(_num(v.get(key)) for v in exec_salaries.values())

    exec_month = salary_sum("month")
    exec_accum = salary_sum("accum")
    exec_prev = salary_sum("prev_accum")

    stamp = month.replace("-", "")
    src = f"财务报表-物流印尼{stamp}.XLSX（损益表-考核/管理费用表-考核）"
    # 指标, 口径, 考核原始, 源报表累计, 高管工资, 来源
    specs = [
        ("毛利润", "当月", b["gross_month"], totals["gross_month"], exec_month, src),
        ("毛利润", "1—当月累计", b["gross_accum"], totals["gross_accum"], exec_accum, src),
        ("毛利润", "上年同期累计", b["gross_2025_accum"], totals["gross_2025_accum"], exec_prev, src),
        ("管理费用", "当月", b["mgmt_month"], totals["mgmt_month"], exec_month, src),
        ("管理费用", "1—当月累计", b["mgmt_accum"], totals["mgmt_accum"], exec_accum, src),
        ("管理费用", "上年同期累计", b["mgmt_2025_accum"], totals["mgmt_2025_accum"], exec_prev, src),
        ("净利润", "当月", b["net_cur_month"], totals["net_month"], 0.0, src),
        ("净利润", "1—当月累计", b["net_cur_accum"], totals["net_accum"], 0.0, src),
        ("净利润", "上年同期累计", b["net_2025_accum"], totals["net_2025_accum"], 0.0, src),
    ]

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "考核对账表"
    headers = [
        "考核项目", "口径", "原始总表金额", "四地简表金额", "可核实高管工资",
        "原始差额", "同口径差额", "来源与版本",
    ]
    for col, head in enumerate(headers, 1):
        _safe_text(ws, f"{get_column_letter(col)}1", head)
        ws.cell(row=1, column=col).font = openpyxl.styles.Font(bold=True)
    for r, (metric, scope, original, source_sum, salary, source) in enumerate(specs, 2):
        office = source_sum + salary           # 四地简表金额 = 源报表 + 重分类
        raw_diff = office - original           # 原始差额
        same_caliber = raw_diff - salary       # 同口径差额（应为 0）
        values = [metric, scope, original, office, salary,
                  raw_diff, same_caliber, source]
        for col, value in enumerate(values, 1):
            cell = ws.cell(row=r, column=col)
            if isinstance(value, (int, float)):
                cell.value = value
                cell.number_format = "#,##0"
            else:
                _safe_text(ws, f"{get_column_letter(col)}{r}", value)
    ws.freeze_panes = "A2"
    widths = (14, 16, 20, 20, 20, 18, 18, 60)
    for col, width in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(col)].width = width

    # SOP V2.1 §04：累计滚动勾稽（差额留痕，不自动抹平）
    _append_table_sheet(
        wb, "累计勾稽",
        ["地区", "指标", "口径", "上月累计", "本月单月", "本月累计",
         "滚动差额", "状态", "说明"],
        rolling or [],
        (14, 16, 16, 20, 20, 20, 18, 12, 72),
    )

    # SOP V2.1 §02 R3：2025 同期单月 = 当期累计 − 上期累计
    _append_table_sheet(
        wb, "2025同期单月",
        ["项目", "本月单月", "上年同期累计", "取数规则", "说明"],
        [
            {"项目": "毛利润", "本月单月": round(totals["gross_2025_month"], 2),
             "上年同期累计": round(totals["gross_2025_accum"], 2),
             "取数规则": "当期2025累计−上期2025累计",
             "说明": "毛利=营业收入−营业成本，按源报表同期累计列计算"},
            {"项目": "管理费用", "本月单月": round(totals["mgmt_2025_month"], 2),
             "上年同期累计": round(totals["mgmt_2025_accum"], 2),
             "取数规则": "当期2025累计−上期2025累计",
             "说明": "管理费用取源报表上年同期累计合计"},
            {"项目": "净利润", "本月单月": round(totals["net_2025_month"], 2),
             "上年同期累计": round(totals["net_2025_accum"], 2),
             "取数规则": "当期2025累计−上期2025累计",
             "说明": "印尼考核表无同期单月基准，仅作差值法留痕"},
        ],
        (18, 22, 22, 30, 56),
    )

    # SOP V2.1 §05：管理费用逐项核对 + 高管工资单列
    _append_table_sheet(
        wb, "管理费用逐项",
        ["项目", "口径", "考核金额", "四地合计", "差额",
         "高管工资重分类", "状态", "说明"],
        mgmt_details or [],
        (28, 16, 20, 20, 18, 20, 16, 68),
    )

    # SOP V2.1 §02 R5：12 月预填排除留痕
    _append_table_sheet(
        wb, "12月预填排除",
        ["利润中心", "12月预填/公式位置数", "示例", "处理"],
        prefill or [],
        (16, 24, 60, 60),
    )

    # SOP V2.1 §06/§08：交付前结构自检
    _append_table_sheet(
        wb, "结构自检",
        ["利润中心", "工作表/顺序", "行列与合并", "非授权改动",
         "外链缓存", "状态", "问题"],
        structure or [],
        (16, 14, 14, 14, 14, 12, 80),
    )

    note = wb.create_sheet("口径说明")
    for row, text in enumerate([
        "集团考核对账表口径说明（SOP V2.1）",
        "1. 原始总表金额：印尼考核表《损益表-考核》《管理费用表-考核》对应口径。",
        "2. 四地简表金额：四地原始财务报表独立累加 + 可核实高管工资重分类。",
        "3. 可核实高管工资：财务逐口径录入（当月/累计/上年同期累计），严禁用考核表技术及外包服务支出整行代替。",
        "4. 原始差额 = 四地简表金额 − 原始总表金额；同口径差额 = 原始差额 − 可核实高管工资，应为 0。",
        "5. 净利润不受重分类影响（成本转费用一加一减抵消），可核实高管工资记为 0。",
        "6. 毛利润上年同期累计 = 考核表 F4−F20；管理费用上年同期累计 = 考核表 G5。",
        f"7. 金额单位 IDR；上报期间 {month}。",
        "8. 「累计勾稽」按 SOP §02/§04 列出上月累计+本月单月与本月累计的差额；"
        "非零不自动抹平，须核实历史修订证据并取得授权。",
        "9. 「2025同期单月」按 SOP §02 R3 用当期累计−上期累计计算三项指标。",
        "10. 「管理费用逐项」按 SOP §05 对比考核表与四地源报表（不含重分类）；"
        "高管工资单列解释；2025 只核累计总额。",
        "11. 「12月预填排除」列示模板预填位置；1—11 月累计只取源报表「本年累计实际」。",
        "12. 「结构自检」核对工作表、行列、合并单元格、非授权改动与外链缓存，"
        "确保模板结构和历史数据不受损。",
    ], 1):
        _safe_text(note, f"A{row}", text)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_verify_report(checks: list[dict], month: str) -> str:
    stamp = month.replace("-", "")
    lines = [
        f"# 利润中心双口径校验报告 · {month}", "",
        f"校验基准：印尼 `财务报表-物流印尼{stamp}.XLSX` 的「-考核」表。",
        "下表从源报表独立累加。最终简表保存值另行复核，见报告末尾。", "",
        "| 指标 | 口径 | 四地合计 | 印尼基准 | 差额 | 判定 | 说明 |",
        "|---|---|---:|---:|---:|:---:|---|",
    ]
    for c in checks:
        lines.append(
            f"| {c['name']} | {c['scope']} | {c['sum']:,.2f} | "
            f"{c['benchmark']:,.2f} | {c['delta']:,.2f} | "
            f"{'待补录' if c.get('unverified') else '通过' if c['pass'] else '未通过'} | {c['note']} |"
        )
    lines += [
        "", "## 判定口径（SOP V2.1 §03）", "",
        "- 净利润当月 / 累计 / 上年同期累计 + 增减：严格对平，差额必须为 0"
        "（高管工资重分类一加一减抵消，不影响净利润）。",
        "- 毛利润 / 管理费用：差额应恰好等于**财务逐口径录入的可核实高管工资**"
        "（当月 / 1—当月累计 / 上年同期累计分别取数、严禁复用）。"
        "不得以印尼考核表「技术及外包服务支出」整行（C32 / D32）代替高管工资；"
        "未录入的口径差额无法解释，校验不通过。",
        "- 上年同期当月：印尼表无对应基准，仅列示数值，不参与通过判定。",
    ]
    return "\n".join(lines) + "\n"


def build_diff_report(diffs: list[dict], month: str, regions: int) -> str:
    lines = [
        f"# 阶段 A 独立复现逐格比对 · {month}", "",
        "比对方式：工具按内置规则表独立生成目标月，与财务手工版全表逐格比较；",
        "公式里的外链索引按目标文件名归一化，消除冗余外链造成的假差异。", "",
    ]
    if not regions:
        lines += ["未提供手工版，未执行逐格比对。", ""]
    elif not diffs:
        lines += [f"**结果：已比对 {regions} 份手工版，0 处差异。**", ""]
    else:
        by_region: dict[str, list[dict]] = {}
        for d in diffs:
            by_region.setdefault(d["region"], []).append(d)
        lines += [f"**结果：{len(diffs)} 处差异（覆盖 {len(by_region)}/{regions} 个利润中心）。**", "",
                  "| 利润中心 | 工作表 | 单元格 | 财务手工版 | 工具复现 |",
                  "|---|---|---|---|---|"]
        for d in diffs:
            lines.append(
                f"| {d['region']} | {d['sheet']} | {d['cell']} | "
                f"`{d['expected']}` | `{d['actual']}` |"
            )
    return "\n".join(lines) + "\n"


DELIVERY_NOTE = """# 交付说明

1. 本结果包**只含公式版**简表（4 份 .xlsx），不含静态数值版。
2. 请用 **Excel / WPS** 打开并**允许自动重算**；若询问是否更新外部链接，
   请选择「**不更新**」——新月份源报表的缓存值已内嵌在文件里，外部路径在本机不存在。
3. 「外包服务成本：高管工资」由财务手工查账录入，且**当月 / 1—当月累计 /
   上年同期累计三个口径分别录入、严禁互相复用**；简表「本月列」填当月口径。
   上年同月工资按录入的上年同期累计减去此前各月工资计算。未录入该累计时保留原模板取数，标为待补录。
4. 校验数值一律由工具在 Python 侧独立累加，见 `校验报告.md` 与
   `集团考核对账表.xlsx`（SOP V2.1 §06 正式交付物）；重分类金额只认逐口径
   录入的可核实高管工资，不以印尼考核表「技术及外包服务支出」整行代替。
   最终简表保存值复核见《校验报告》。
5. 累计列仅统计截至上报月份的金额。帕鲁历史管理费用误指空表时改引有效合计，
   具体坐标见取数明细。请核对校验报告中的最终简表复核结果。
6. 打开时若提示「是否更新外部链接」，请选**不更新**：文件已设置 `updateLinks="never"`，
   源报表路径在财务电脑上不存在，更新会把公式清空。
7. `集团考核对账表.xlsx` 另含「累计勾稽」「2025同期单月」「管理费用逐项」
   「12月预填排除」「结构自检」五张附表，均为 SOP V2.1 强制留痕：
   累计差额不自动抹平，须凭原报表/调整明细核实并取得授权后才可改历史。
"""


def build_zip(month: str, results: list[RegionResult], checks: list[dict],
              diffs: list[dict], warnings: list[str],
              recon_bytes: bytes | None = None,
              sop_summary: dict | None = None, output_audits=None,
              reference_count: int | None = None) -> bytes:
    buf = io.BytesIO()
    prov = [row for r in results for row in r.provenance]
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
        for r in results:
            zout.writestr(f"{r.label}-简表-{month}.xlsx", r.data)
        if recon_bytes is not None:
            zout.writestr("集团考核对账表.xlsx", recon_bytes)
        zout.writestr("取数明细.xlsx", build_provenance_xlsx(prov))
        report = build_verify_report(checks, month)
        if output_audits:
            report += "\n\n## 最终简表保存值复核\n"
            for audit in output_audits:
                report += f"\n### {audit['region']} · {audit['count']} 项，异常 {len(audit['issues'])} 项\n"
                report += "".join(f"- {issue}\n" for issue in audit["issues"])
        zout.writestr("校验报告.md", report)
        zout.writestr("复现比对.md", build_diff_report(
            diffs, month, len(results) if reference_count is None else reference_count))
        zout.writestr("交付说明.md", DELIVERY_NOTE)
        meta = [
            f"生成时间: {datetime.now().isoformat(timespec='seconds')}",
            f"月份: {month}",
            f"校验项: {len(checks)}，通过: {sum(1 for c in checks if c['pass'] and not c.get('unverified'))}",
            f"最终简表复核异常: {sum(len(a['issues']) for a in output_audits or [])}",
            f"逐格差异: {len(diffs)}" if reference_count != 0 else "逐格比对: 未执行",
            *( [f"SOP累计勾稽需核实: {sop_summary['rolling']}",
                f"SOP管理费用逐项需核实: {sop_summary['mgmt']}",
                f"SOP结构自检未通过: {sop_summary['structure']}"]
              if sop_summary else [] ),
            "提示:", *[f"- {w}" for w in warnings],
        ]
        zout.writestr("运行摘要.txt", "\n".join(meta) + "\n")
    return buf.getvalue()


def normalize_exec_salaries(raw) -> dict[str, dict[str, float | None]]:
    """把高管工资录入归一化成三口径结构。

    新格式（推荐）：``{key: {"month": x, "accum": y, "prev_accum": z}}``；
    旧扁平格式 ``{key: 金额}`` 视为**仅当月**，累计/上年同期留空待录，
    绝不把当月金额复用到其他口径（SOP V2.1 §03）。
    """
    out: dict[str, dict[str, float | None]] = {}
    for key, val in (raw or {}).items():
        if isinstance(val, dict):
            out[str(key)] = {
                "month": _to_number_or_none(val.get("month")),
                "accum": _to_number_or_none(val.get("accum")),
                "prev_accum": _to_number_or_none(val.get("prev_accum")),
            }
        else:
            out[str(key)] = {
                "month": _to_number_or_none(val),
                "accum": None,
                "prev_accum": None,
            }
    return out


def run_engine(files: list[tuple[str, bytes]], month: str,
               exec_salaries, templates: dict[str, bytes] | None = None,
               *, slots: list[str] | None = None) -> dict:
    """主入口：返回前端契约所需字段 + 结果包字节。"""
    year, mon, period, prev_period = parse_month(month)
    inputs = (assign_slots(files, slots, month, templates) if slots is not None
              else classify(files, month, templates))
    report_books = validate_inputs(inputs)
    salaries = normalize_exec_salaries(exec_salaries)
    warnings = list(inputs.warnings)

    results: list[RegionResult] = []
    for spec in REGIONS:
        target_name = f"{spec.report_stem}{period}.XLS"
        results.append(run_region(
            spec, inputs, year, mon, period, prev_period,
            salaries.get(spec.key, {}).get("month"), target_name,
            report_books[spec.key, period], report_books[spec.key, prev_period],
            prev_salary_accum=salaries.get(spec.key, {}).get("prev_accum"),
        ))

    checks = verify(inputs, period, prev_period, salaries, report_books)

    # SOP V2.1 §02/§04/§05/§02 R5/§06：五项补充验收，全部随对账表交付留痕
    rolling = collect_rolling(period, prev_period, report_books)
    mgmt_details = collect_mgmt_details(inputs, period, report_books, salaries)
    prefill = december_prefill_audit(inputs, year, mon)
    structure = structural_selfcheck(results, inputs)
    recon = build_reconciliation_xlsx(
        inputs, month, period, prev_period, salaries, report_books,
        rolling, mgmt_details, prefill, structure,
    )
    rolling_bad = sum(
        1 for r in rolling if r["状态"] == "需核实" and r["地区"] != "四地合计")
    mgmt_bad = sum(
        1 for r in mgmt_details if r["状态"] == "需核实")
    structure_bad = sum(
        1 for r in structure if r["状态"] != "通过")
    if rolling_bad:
        warnings.append(
            f"累计勾稽 {rolling_bad} 项需核实（历史修订须证据与授权，不自动抹平）")
    if mgmt_bad:
        warnings.append(f"管理费用逐项 {mgmt_bad} 项需核实，详见集团考核对账表")
    if structure_bad:
        warnings.append(f"交付结构自检 {structure_bad} 份未通过，详见集团考核对账表")
    output_audits = [
        audit_output(r, inputs.templates[r.key], year, mon,
                     report_books[r.key, period], report_books[r.key, prev_period],
                     salaries.get(r.key))
        for r in results
    ]
    for audit, status in zip(output_audits, structure):
        if status["状态"] != "通过":
            audit["issues"].append(status["问题"])
        if audit["issues"]:
            warnings.append(f"{audit['region']} 最终简表复核未通过，详见校验报告")
    report_books.clear()
    diffs: list[dict] = []
    for r in results:
        reference = inputs.references.get(r.key)
        if reference:
            spec = next(s for s in REGIONS if s.key == r.key)
            found = reproduce(r.data, reference, spec)
            diffs.extend(found)
            warnings.append(f"{r.label} 逐格比对：{len(found)} 处差异")
        warnings.extend(r.warnings)

    zip_bytes = build_zip(
        month, results, checks, diffs, warnings, recon,
        sop_summary={"rolling": rolling_bad, "mgmt": mgmt_bad,
                     "structure": structure_bad}, output_audits=output_audits,
        reference_count=len(inputs.references),
    )
    return {
        "checks": checks,
        "output_audits": output_audits,
        "diffs": diffs,
        "warnings": warnings,
        "download_name": f"利润中心上报-{month}.zip",
        "zip_bytes": zip_bytes,
    }
