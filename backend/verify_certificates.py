"""证书导入核验与设备启用的验收场景脚本（服务层，不依赖 HTTP 客户端）。

运行：
    cd backend
    WORKBENCH_DB=/tmp/wb_verify.sqlite3 .venv/bin/python verify_certificates.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

os.environ.setdefault("WORKBENCH_DB", "/tmp/wb_verify.sqlite3")
if os.path.exists(os.environ["WORKBENCH_DB"]):
    os.remove(os.environ["WORKBENCH_DB"])

from datetime import date

from app.services import SERVICES

TODAY = date(2026, 11, 30)
cert_svc = SERVICES["calibration_certificate"]
equip_svc = SERVICES["equipment_deploy"]

PASS, FAIL = "✅ 通过", "❌ 失败"
results: list[tuple[str, bool, str]] = []


def check(title: str, condition: bool, detail: str = "") -> None:
    results.append((title, bool(condition), detail))
    print(f"{PASS if condition else FAIL} {title}" + (f" —— {detail}" if detail else ""))


def cert_rows():
    return cert_svc.list_entries(page=1, size=100)[0]


def find_cert(cert_no: str, instrument: str, version: int):
    return next(
        row for row in cert_rows()
        if row["证书编号"] == cert_no and row["仪器编号"] == instrument
        and row["版本号"] == version
    )


def find_equip(no: str):
    return next(row for row in equip_svc.list_entries(page=1, size=100)[0]
                if row["设备编号"] == no)


# 场景 0：种子数据中 C4 两版本状态与角色
v1 = find_cert("C4", "CTD-204", 1)
v2 = find_cert("C4", "CTD-204", 2)
check("C4 首发版本（先到达）为当前可用", v1["status"] == "可用" and v1["版本角色"] == "当前可用")
check("C4 补发版本（后到达、偏差不同）为当前待核且标注需补核",
      v2["status"] == "待核" and v2["需补核"] is True and v2["版本角色"] == "当前待核")
check("两版本偏差值确实不同，旧登记保留", v1["偏差值"] != v2["偏差值"] and v1["id"] != v2["id"])

# 场景 1：人员用证书 C4 启用 CTD-204，应使用第1版并提示补核
entry, message, receipt = equip_svc.run_action(
    find_equip("CTD-204")["id"], "标记运行", context={"certificate_no": "C4", "today": TODAY.isoformat()})
check("C4 启用 CTD-204 成功", entry is not None, message)
check("启用回执记录实际使用 C4 第1版",
      receipt and receipt["certificate_no"] == "C4" and receipt["version_no"] == 1, str(receipt))
check("启用回执标明存在补发版本待补核",
      receipt and receipt["recheck_required"] is True and receipt["pending_versions"] == [2], str(receipt))
equip = find_equip("CTD-204")
check("设备记录落库证书号与版本",
      equip["status"] == "运行中" and equip["启用证书号"] == "C4"
      and equip["启用证书版本"] == "第1版" and "补核" in equip["启用核验说明"])

# 场景 2：再补发 C4 第3版（偏差值再变），旧登记必须保留
_, missing, receipt = cert_svc.import_certificate({
    "证书编号": "C4", "仪器编号": "CTD-204", "校准项目": "电导率",
    "签发机构": "海仪计量院", "签发日期": "2026-08-01", "有效期至": "2027-07-31",
    "标准值": "50.000 mS/cm", "实测值": "49.995 mS/cm", "偏差值": "-0.005 mS/cm",
}, today=TODAY)
v3 = find_cert("C4", "CTD-204", 3)
check("补发 C4 第3版导入回执标明需补核",
      not missing and receipt["recheck_required"] is True and receipt["version_no"] == 3, str(receipt))
check("第3版进入待核，前两版登记全部保留",
      v3["status"] == "待核" and find_cert("C4", "CTD-204", 1)["id"] == v1["id"]
      and find_cert("C4", "CTD-204", 2)["id"] == v2["id"])

# 场景 3：核验第3版后，它成为当前可用，旧可用版自动失效但登记保留
entry, message, receipt = cert_svc.run_action(v3["id"], "核验通过", context={"today": TODAY.isoformat()})
v1_after = find_cert("C4", "CTD-204", 1)
v2_after = find_cert("C4", "CTD-204", 2)
v3_after = find_cert("C4", "CTD-204", 3)
check("第3版核验通过成为当前可用",
      v3_after["status"] == "可用" and v3_after["版本角色"] == "当前可用", message)
check("旧可用第1版自动转为已失效且登记保留",
      v1_after["status"] == "已失效" and v1_after["版本角色"] == "历史版本"
      and v1_after["偏差值"] == "-0.018 mS/cm")
check("未核验的第2版保持待核（历史待核），不被自动代替",
      v2_after["status"] == "待核" and v2_after["版本角色"] == "历史待核")
check("核验回执列出被替代的旧版本", receipt and receipt["superseded_versions"] == [1], str(receipt))

# 场景 4：重复导入完全相同的证书应被拒绝
_, missing, receipt = cert_svc.import_certificate({
    "证书编号": "C4", "仪器编号": "CTD-204", "校准项目": "电导率",
    "签发机构": "海仪计量院", "签发日期": "2026-08-01", "有效期至": "2027-07-31",
    "标准值": "50.000 mS/cm", "实测值": "49.995 mS/cm", "偏差值": "-0.005 mS/cm",
}, today=TODAY)
check("重复证书被拦截且回执指向已登记版本",
      receipt["duplicate"] is True and receipt["version_no"] == 3, receipt.get("message", ""))

# 场景 5：过期证书（TUR-118 的 C9）不能让设备标记运行
entry, message, receipt = equip_svc.run_action(
    find_equip("TUR-118")["id"], "标记运行", context={"today": TODAY.isoformat()})
check("过期证书不能通过启用核验", entry is None and "不覆盖部署日期" in message, message)
check("TUR-118 状态未被改变", find_equip("TUR-118")["status"] == "已部署")
# 过期证书本身也不能被人工核验为可用
expired = find_cert("C9", "TUR-118", 1)
entry, message, _ = cert_svc.run_action(expired["id"], "核验通过", context={"today": TODAY.isoformat()})
check("已过期证书禁止核验为可用", entry is None and "已过期" in message, message)

# 场景 6：其他仪器同号证书（C4 登记在 CTD-204、PH-709 名下）不能替 DO-305 通过
entry, message, receipt = equip_svc.run_action(
    find_equip("DO-305")["id"], "标记运行", context={"certificate_no": "C4", "today": TODAY.isoformat()})
check("其他仪器同号证书不能代用（DO-305 请求 C4 被拦截）",
      entry is None and "不能代用" in message and "登记仪器" in message, message)
check("DO-305 状态未被改变", find_equip("DO-305")["status"] == "已部署")
# 反向验证：DO-305 不指定证书号时也不会捡到其他仪器的 C4
entry, message, _ = equip_svc.run_action(
    find_equip("DO-305")["id"], "标记运行", context={"today": TODAY.isoformat()})
check("自动解析同样不会跨仪器挪用证书", entry is None and "没有已确认" in message, message)

# 场景 7：导入核验三要素——仪器编号、校准项目、有效期，缺一即拒
_, missing, receipt = cert_svc.import_certificate({
    "证书编号": "CX", "校准项目": "电导率", "签发日期": "2026-10-01",
    "有效期至": "2027-09-30", "偏差值": "0"}, today=TODAY)
check("缺少仪器编号等必填字段被拒", "仪器编号" in missing, str(missing))

entry, _, receipt = cert_svc.import_certificate({
    "证书编号": "CX", "仪器编号": "UNKNOWN-9", "校准项目": "电导率",
    "签发日期": "2026-10-01", "有效期至": "2027-09-30", "偏差值": "0"}, today=TODAY)
check("仪器编号未登记时核验不通过、禁止按设备类型代用",
      entry is None and receipt["checks"]["仪器编号"] == "不通过", receipt.get("message", ""))

entry, _, receipt = cert_svc.import_certificate({
    "证书编号": "CY", "仪器编号": "CTD-204", "校准项目": "温湿度（设备登记项目为电导率）",
    "签发日期": "2026-10-01", "有效期至": "2027-09-30", "偏差值": "0"}, today=TODAY)
check("校准项目与设备登记不一致被拒（不能按设备类型代用）",
      entry is None and receipt["checks"]["校准项目"] == "不通过", receipt.get("message", ""))

entry, _, receipt = cert_svc.import_certificate({
    "证书编号": "CZ", "仪器编号": "CTD-204", "校准项目": "电导率",
    "签发日期": "2027-10-02", "有效期至": "2027-09-30", "偏差值": "0"}, today=TODAY)
check("签发日期晚于有效期至被拒",
      entry is None and receipt["checks"]["签发有效期"] == "不通过", receipt.get("message", ""))

# 核验不通过的证书不得落库为凭据（CX/CY/CZ/UNKNOWN-9 均不应出现在清单里）
persisted = {(r["证书编号"], r["仪器编号"]) for r in cert_rows()}
check("被拒证书不产生任何登记记录",
      all(pair not in persisted for pair in [("CX", "UNKNOWN-9"), ("CY", "CTD-204"), ("CZ", "CTD-204")]),
      str(sorted(persisted)))

# 场景 8：证书有效但不覆盖部署日期时仍拦截
entry, _, receipt = cert_svc.import_certificate({
    "证书编号": "C10", "仪器编号": "CTD-204", "校准项目": "电导率",
    "签发日期": "2025-11-01", "有效期至": "2026-11-20", "偏差值": "-0.001"}, today=TODAY)
check("导入时已过期证书仅登记警告、不直接可用",
      entry is not None and entry["已过期"] is True and entry["status"] == "待核"
      and any("已过期" in w for w in receipt["warnings"]))

print()
failed = [t for t, ok, _ in results if not ok]
print(f"共 {len(results)} 项验收，失败 {len(failed)} 项")
if failed:
    print("失败项：")
    for t in failed:
        print(" -", t)
    sys.exit(1)
print("全部验收通过")
