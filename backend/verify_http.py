"""证书导入核验 + 设备启用的 HTTP 端到端验收（仅用标准库 urllib）。

前置：后端以空库监听 127.0.0.1:8011。
运行：.venv/bin/python -I verify_http.py
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8011/api"
FAILURES: list[str] = []


def call(method: str, path: str, body: dict | None = None) -> dict:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:  # 业务失败仍返回 200，这里只兜底传输错误
        raise RuntimeError(f"HTTP {exc.code}: {exc.read().decode('utf-8')}") from exc


def check(title: str, condition: bool, detail: str = "") -> None:
    print(("✅ " if condition else "❌ ") + title + (f" —— {detail}" if detail else ""))
    if not condition:
        FAILURES.append(title)


def certs():
    return call("GET", "/calibration_certificate?size=100")["items"]


def equipment(no: str) -> dict:
    return next(r for r in call("GET", "/equipment_deploy?size=100")["items"]
                if r["设备编号"] == no)


def find_cert(no: str, instrument: str, version: int) -> dict:
    return next(r for r in certs()
                if r["证书编号"] == no and r["仪器编号"] == instrument
                and r["版本号"] == version)


# 1. 种子：C4 两版本与角色
v1, v2 = find_cert("C4", "CTD-204", 1), find_cert("C4", "CTD-204", 2)
check("C4 首发版本（先到达）当前可用", v1["status"] == "可用" and v1["版本角色"] == "当前可用")
check("C4 补发版本（偏差不同、后到达）当前待核且需补核",
      v2["status"] == "待核" and v2["需补核"] is True and v1["偏差值"] != v2["偏差值"])

# 2. 人员用 C4 启用 CTD-204（补发第2版刚上传、仍待核）
ctd = equipment("CTD-204")
r = call("POST", f"/equipment_deploy/{ctd['id']}/actions",
         {"action": "标记运行", "certificate_no": "C4"})
check("启用成功，实际使用 C4 第1版（待核补发版不代替）",
      r["ok"] and r["receipt"]["certificate_no"] == "C4" and r["receipt"]["version_no"] == 1,
      r["message"])
check("启用回执标明需补核、待核版本为第2版",
      r["receipt"]["recheck_required"] is True and r["receipt"]["pending_versions"] == [2])
ctd = equipment("CTD-204")
check("设备运行中且落库证书号/版本/补核说明",
      ctd["status"] == "运行中" and ctd["启用证书号"] == "C4"
      and ctd["启用证书版本"] == "第1版" and "补核" in ctd["启用核验说明"])

# 3. 再导入 C4 补发第3版（偏差值再次变化，到达更晚）
r = call("POST", "/calibration_certificate/import", {"values": {
    "证书编号": "C4", "仪器编号": "CTD-204", "校准项目": "电导率", "签发机构": "海仪计量院",
    "签发日期": "2026-08-01", "有效期至": "2027-07-31",
    "标准值": "50.000 mS/cm", "实测值": "49.995 mS/cm", "偏差值": "-0.005 mS/cm"}})
v3_id = r.get("entry", {}).get("id")
check("补发版导入成功并标明补核、版本号3",
      r["ok"] and r["receipt"]["recheck_required"] is True and r["receipt"]["version_no"] == 3,
      r["message"])
check("导入回执指出旧登记保留", "旧登记保留" in r["receipt"]["warnings"][0])

# 4. 重复导入被拦截
r = call("POST", "/calibration_certificate/import", {"values": {
    "证书编号": "C4", "仪器编号": "CTD-204", "校准项目": "电导率", "签发机构": "海仪计量院",
    "签发日期": "2026-08-01", "有效期至": "2027-07-31",
    "标准值": "50.000 mS/cm", "实测值": "49.995 mS/cm", "偏差值": "-0.005 mS/cm"}})
check("重复证书 duplicate=true 且不新增", r["ok"] is False and r["receipt"]["duplicate"] is True)

# 5. 三要素核验失败：消息不误报缺字段、不落库
r = call("POST", "/calibration_certificate/import", {"values": {
    "证书编号": "CX", "仪器编号": "CTD-204", "校准项目": "错误项目",
    "签发日期": "2026-10-01", "有效期至": "2027-09-30", "偏差值": "0"}})
check("校准项目不符被拒", not r["ok"] and r["receipt"]["checks"]["校准项目"] == "不通过")
check("核验错误未误报为缺少必填字段", "缺少必填字段" not in r["message"], r["message"])
check("被拒证书不落库", all(c["证书编号"] != "CX" for c in certs()))

# 6. 补发第3版补核通过 → 当前可用；旧版失效但登记保留
r = call("POST", f"/calibration_certificate/{v3_id}/actions", {"action": "核验通过"})
check("第3版核验通过并替代第1版",
      r["ok"] and r["receipt"]["superseded_versions"] == [1], r["message"])
v1_now, v3_now = find_cert("C4", "CTD-204", 1), find_cert("C4", "CTD-204", 3)
check("旧第1版已失效且登记保留（偏差值仍在）",
      v1_now["status"] == "已失效" and v1_now["版本角色"] == "历史版本"
      and v1_now["偏差值"] == "-0.018 mS/cm")
check("第3版成为当前可用", v3_now["status"] == "可用" and v3_now["版本角色"] == "当前可用")

# 7. 过期证书 C9：启用拦截 + 禁止人工核验为可用
tur = equipment("TUR-118")
r = call("POST", f"/equipment_deploy/{tur['id']}/actions", {"action": "标记运行"})
check("过期证书拦截启用并说明不覆盖部署日期",
      not r["ok"] and "不覆盖部署日期" in r["message"], r["message"])
check("TUR-118 状态不变", equipment("TUR-118")["status"] == "已部署")
c9 = next(c for c in certs() if c["证书编号"] == "C9" and c["仪器编号"] == "TUR-118")
r = call("POST", f"/calibration_certificate/{c9['id']}/actions", {"action": "核验通过"})
check("过期证书禁止核验为可用", not r["ok"] and "已过期" in r["message"], r["message"])

# 8. 其他仪器同号证书不能替 DO-305 通过
do = equipment("DO-305")
r = call("POST", f"/equipment_deploy/{do['id']}/actions",
         {"action": "标记运行", "certificate_no": "C4"})
check("同号他机证书拦截且明确不能代用", not r["ok"] and "不能代用" in r["message"], r["message"])
r = call("POST", f"/equipment_deploy/{do['id']}/actions", {"action": "标记运行"})
check("自动解析不跨仪器挪用证书", not r["ok"] and "没有已确认" in r["message"], r["message"])
check("DO-305 状态不变", equipment("DO-305")["status"] == "已部署")

print()
if FAILURES:
    print(f"⚠️ {len(FAILURES)} 项失败：")
    for t in FAILURES:
        print(" -", t)
    sys.exit(1)
print("🎉 HTTP 端到端验收全部通过")
