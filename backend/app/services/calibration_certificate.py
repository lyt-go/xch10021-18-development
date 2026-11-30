"""校准证书领域服务：把仪器厂商证书导入为设备准用凭据。

证书必须同时核对仪器编号、校准项目和签发有效期，三者按证书原文核验，
不允许按设备类型代用。同一证书编号补发且偏差值不同的新版本会保留旧登记，
并明确标记哪个版本当前待核、哪个版本可用。
"""
from __future__ import annotations

from datetime import date
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

# 导入时必须随证书提供的字段，缺一不可核验。
CERT_REQUIRED_FIELDS = ["证书编号", "仪器编号", "校准项目", "签发日期", "有效期至", "偏差值"]
# 用于判定“同一份证书补发”的业务键：证书编号 + 仪器编号。
# 其他仪器持有的同号证书不属于同一补发序列，不能互相替代。
IDENTITY_FIELDS = ("证书编号", "仪器编号")
COMPARE_FIELDS = ("校准项目", "签发日期", "有效期至", "偏差值", "标准值", "实测值", "签发机构")


def parse_iso_date(raw: Any) -> date | None:
    """把 YYYY-MM-DD 文本解析成日期；非法或缺失返回 None。"""
    if not raw or not isinstance(raw, str):
        return None
    try:
        return date.fromisoformat(raw.strip())
    except ValueError:
        return None


class CalibrationCertificateService(BaseModuleService):
    MODULE = "calibration_certificate"
    ENTITY = "校准证书"
    OPERATION_TERM = "导入证书"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "证书编号", "版本号", "版本角色", "仪器编号", "校准项目", "签发机构",
        "签发日期", "有效期至", "标准值", "实测值", "偏差值", "导入时间", "备注说明",
    ]
    REQUIRED_FIELDS = CERT_REQUIRED_FIELDS
    STATUS_ORDER = ["待核", "可用", "已失效"]
    ACTION_RULES = {"核验通过": "可用", "标记失效": "已失效"}
    NEGATIVE_ACTIONS = ["标记失效"]

    # ------------------------------------------------------------------ 导入
    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        # 证书只能走导入核验通道，禁止用通用登记绕过仪器编号/项目/有效期三要素核验。
        raise NotImplementedError("校准证书请使用证书导入核验接口，不支持手工登记")

    def import_certificate(
        self, values: dict[str, Any], *, today: date | None = None
    ) -> tuple[dict[str, Any] | None, list[str], dict[str, Any]]:
        """导入一张厂商证书并完成三要素核验，返回(证书行, 错误列表, 回执)。"""
        today = today or date.today()
        with store.edit(self.MODULE):
            missing = [
                field for field in CERT_REQUIRED_FIELDS
                if not str(values.get(field) or "").strip()
            ]
            if missing:
                return None, missing, {"accepted": False, "recheck_required": False}

            issue_date = parse_iso_date(values.get("签发日期"))
            expiry_date = parse_iso_date(values.get("有效期至"))
            if issue_date is None:
                return None, [], {
                    "accepted": False, "recheck_required": False,
                    "message": "签发日期格式应为 YYYY-MM-DD",
                    "errors": ["签发日期格式应为 YYYY-MM-DD"]}
            if expiry_date is None:
                return None, [], {
                    "accepted": False, "recheck_required": False,
                    "message": "有效期至格式应为 YYYY-MM-DD",
                    "errors": ["有效期至格式应为 YYYY-MM-DD"]}

            instrument_no = str(values["仪器编号"]).strip()
            cert_no = str(values["证书编号"]).strip()
            calibration_item = str(values["校准项目"]).strip()

            # 核验一：仪器编号必须对应一台已登记设备，且逐字一致。
            equipment = next(
                (row for row in store.rows("equipment_deploy")
                 if str(row.get("设备编号", "")).strip() == instrument_no),
                None,
            )
            instrument_match = equipment is not None

            # 核验二：校准项目必须与该设备登记的校准项目一致，不能按设备类型代用。
            required_item = str((equipment or {}).get("校准项目", "")).strip()
            item_match = bool(required_item) and required_item == calibration_item

            # 核验三：签发有效期，签发日不晚于到期日；是否覆盖今天单独提示。
            period_valid = issue_date <= expiry_date
            expired = expiry_date < today

            rows = store.rows(self.MODULE)
            family = [
                row for row in rows
                if all(str(row.get(field, "")).strip() == str(values.get(field, "")).strip()
                       for field in IDENTITY_FIELDS)
            ]
            same_version = [
                row for row in family
                if all(str(row.get(field, "")).strip() == str(values.get(field, "")).strip()
                       for field in COMPARE_FIELDS)
            ]
            if same_version:
                duplicate = same_version[0]
                return None, [], {
                    "accepted": False,
                    "duplicate": True,
                    "recheck_required": False,
                    "certificate_no": cert_no,
                    "instrument_no": instrument_no,
                    "version_no": duplicate.get("版本号"),
                    "version_status": duplicate.get("status"),
                    "message": f"证书 {cert_no}（{instrument_no}）第{duplicate.get('版本号')}版已登记，无需重复导入",
                }

            # 同编号补发：旧登记全部保留，新版本进入待核并挂“补核”标记。
            reissued = bool(family)
            version_no = (max(int(row.get("版本号", 1)) for row in family) + 1) if family else 1

            entry: dict[str, Any] = {
                "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
                "status": "待核",
                "pending": True,
                "abnormal": expired,
                "证书编号": cert_no,
                "版本号": version_no,
                "版本角色": "待核版本" if reissued else "当前待核",
                "仪器编号": instrument_no,
                "校准项目": calibration_item,
                "签发机构": str(values.get("签发机构", "") or "").strip(),
                "签发日期": issue_date.isoformat(),
                "有效期至": expiry_date.isoformat(),
                "标准值": str(values.get("标准值", "") or "").strip(),
                "实测值": str(values.get("实测值", "") or "").strip(),
                "偏差值": str(values.get("偏差值", "") or "").strip(),
                "导入时间": today.isoformat(),
                "备注说明": str(values.get("备注说明", "") or "").strip(),
                "仪器编号核验": "通过" if instrument_match else "不通过",
                "校准项目核验": "通过" if item_match else "不通过",
                "有效期核验": "通过" if period_valid else "不通过",
                "已过期": expired,
                "需补核": reissued,
                "替代版本": max((int(row.get("版本号", 1)) for row in family), default=None),
            }

            checks = [
                ("仪器编号", instrument_match, f"仪器编号 {instrument_no} 未在设备部署中登记，禁止按设备类型代用"),
                ("校准项目", item_match,
                 f"校准项目「{calibration_item}」与设备登记项目「{required_item or '未登记'}」不一致"),
                ("签发有效期", period_valid, "签发日期晚于有效期至，证书有效期不成立"),
            ]
            failed = [message for _, ok, message in checks if not ok]
            warnings: list[str] = []
            if not failed and expired:
                warnings.append(
                    f"证书 {cert_no} 有效期至 {expiry_date.isoformat()}，已过期，"
                    "可登记但核验时不得转为可用"
                )
            if reissued:
                prior = sorted(family, key=lambda row: int(row.get("版本号", 1)))
                warnings.append(
                    f"证书 {cert_no} 第{version_no}版为补发证书，旧登记保留；"
                    f"当前待核为第{version_no}版，"
                    + ("、".join(f"第{row.get('版本号')}版状态「{row.get('status')}」" for row in prior))
                )

            receipt = {
                "accepted": not failed,
                "duplicate": False,
                "recheck_required": reissued,
                "certificate_no": cert_no,
                "instrument_no": instrument_no,
                "version_no": version_no,
                "version_status": "待核",
                "checks": {name: ("通过" if ok else "不通过") for name, ok, _ in checks},
                "expired": expired,
                "warnings": warnings,
                "errors": failed,
                "message": (
                    f"证书 {cert_no} 第{version_no}版已导入待核"
                    + ("，属同编号补发，需补核后才能成为可用版本" if reissued else "")
                ) if not failed else "；".join(failed),
            }
            if failed:
                # 核验不通过的证书不生成准用凭据，仅通过回执说明原因。
                # 第二返回值只承载“缺少必填字段”，核验错误走 receipt，避免路由误报。
                return None, [], receipt

            # 仅核验通过的证书才落库为待核凭据（过期证书允许登记但不可转可用）。
            rows.append(entry)
            return entry, [], receipt

        # ------------------------------------------------------------------ 动作
    def _run_action(self, entry_id, action, context):  # type: ignore[override]
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档", None
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围", None

        if action == "核验通过":
            today = parse_iso_date(context.get("today")) or date.today()
            expiry = parse_iso_date(entry.get("有效期至"))
            if entry.get("已过期") or (expiry is not None and expiry < today):
                return None, (
                    f"证书 {entry.get('证书编号')} 第{entry.get('版本号')}版有效期至 "
                    f"{entry.get('有效期至')}，已过期，不能核验为可用"
                ), None
            if entry.get("仪器编号核验") != "通过":
                return None, "仪器编号核验未通过，不能核验为可用", None
            if entry.get("校准项目核验") != "通过":
                return None, "校准项目核验未通过，不能核验为可用", None
            if entry.get("有效期核验") != "通过":
                return None, "签发有效期核验未通过，不能核验为可用", None

            # 新版本核验通过：同编号同仪器的旧可用版本自动转为已失效，旧登记保留。
            superseded = []
            for row in store.rows(self.MODULE):
                if row is entry:
                    continue
                same_family = all(
                    str(row.get(field, "")) == str(entry.get(field, ""))
                    for field in IDENTITY_FIELDS
                )
                if same_family:
                    if row.get("status") == "可用":
                        row["status"] = "已失效"
                        row["pending"] = False
                        row["版本角色"] = "历史版本"
                        superseded.append(row.get("版本号"))
                    elif row.get("status") == "待核":
                        row["版本角色"] = "历史待核"
            entry["status"] = "可用"
            entry["pending"] = False
            entry["abnormal"] = False
            entry["版本角色"] = "当前可用"
            message = (
                f"证书 {entry['证书编号']} 第{entry['版本号']}版核验通过，成为当前可用版本"
            )
            if superseded:
                message += f"；旧版本（第{'、'.join(map(str, superseded))}版）已转为已失效，登记保留"
            receipt = {
                "accepted": True,
                "recheck_required": False,
                "certificate_no": entry["证书编号"],
                "instrument_no": entry["仪器编号"],
                "version_no": entry["版本号"],
                "version_status": "可用",
                "superseded_versions": superseded,
            }
            return entry, message, receipt

        # 标记失效：仅状态切换，登记保留以便追溯。
        entry["status"] = target
        entry["pending"] = False
        entry["abnormal"] = True
        entry["版本角色"] = "历史版本" if entry.get("版本角色") == "当前可用" else entry.get("版本角色")
        return entry, f"{self.ENTITY}已{action}", None

    # ------------------------------------------------------------ 设备启用核验
    def resolve_for_equipment(
        self,
        equipment: dict[str, Any],
        *,
        deploy_date: date,
        requested_cert_no: str | None = None,
    ) -> dict[str, Any]:
        """为一台设备解析可覆盖部署日期的校准证书。

        只接受：仪器编号逐字相等、状态可用、有效期覆盖部署日期的证书。
        设备类型不参与匹配，其他仪器的同号证书不能代用。
        """
        instrument_no = str(equipment.get("设备编号", "")).strip()
        rows = store.rows(self.MODULE)
        exact = [
            row for row in rows
            if str(row.get("仪器编号", "")).strip() == instrument_no
        ]
        if requested_cert_no:
            requested = str(requested_cert_no).strip()
            numbered = [row for row in exact if str(row.get("证书编号", "")).strip() == requested]
            if not numbered:
                # 同号但属于其他仪器：明确指出不能代用。
                foreign = [
                    row for row in rows
                    if str(row.get("证书编号", "")).strip() == requested
                    and str(row.get("仪器编号", "")).strip() != instrument_no
                ]
                if foreign:
                    return {
                        "ok": False,
                        "reason": "foreign_instrument",
                        "message": (
                            f"证书 {requested} 登记仪器为 {foreign[0].get('仪器编号')}，"
                            f"与当前仪器 {instrument_no} 编号不一致，不能代用"
                        ),
                    }
                return {
                    "ok": False,
                    "reason": "not_found",
                    "message": f"仪器 {instrument_no} 名下未查到证书 {requested}",
                }
            candidate_rows = numbered
        else:
            candidate_rows = exact

        usable: list[dict[str, Any]] = []
        blockers: list[str] = []
        for row in candidate_rows:
            expiry = parse_iso_date(row.get("有效期至"))
            if row.get("status") != "可用":
                blockers.append(
                    f"证书 {row.get('证书编号')} 第{row.get('版本号')}版状态为「{row.get('status')}」，尚未确认可用"
                )
                continue
            if expiry is None or expiry < deploy_date:
                blockers.append(
                    f"证书 {row.get('证书编号')} 第{row.get('版本号')}版有效期至 "
                    f"{row.get('有效期至')}，不覆盖部署日期 {deploy_date.isoformat()}"
                )
                continue
            usable.append(row)

        if not usable:
            return {
                "ok": False,
                "reason": "no_coverage",
                "message": "；".join(blockers) or (
                    f"仪器 {instrument_no} 没有已确认且覆盖 {deploy_date.isoformat()} 的校准证书"
                ),
            }

        current = max(usable, key=lambda row: int(row.get("版本号", 1)))
        # 同编号同仪器存在更新的待核补发版本：仍可用当前版本启用，但提示补核。
        pending_reissues = [
            row for row in exact
            if str(row.get("证书编号", "")).strip() == str(current.get("证书编号", "")).strip()
            and int(row.get("版本号", 1)) > int(current.get("版本号", 1))
            and row.get("status") == "待核"
        ]
        return {
            "ok": True,
            "reason": "covered",
            "certificate": current,
            "certificate_no": current.get("证书编号"),
            "version_no": current.get("版本号"),
            "recheck_required": bool(pending_reissues),
            "pending_versions": [row.get("版本号") for row in pending_reissues],
            "message": (
                f"证书 {current.get('证书编号')} 第{current.get('版本号')}版覆盖部署日期，"
                "实际使用该版本"
                + ("；存在更新的补发版本待核，启用后请尽快补核" if pending_reissues else "")
            ),
        }
