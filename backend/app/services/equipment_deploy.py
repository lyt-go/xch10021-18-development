"""设备部署领域服务：标记运行前必须核验本仪器已确认且覆盖部署日期的校准证书。"""
from __future__ import annotations

from datetime import date

from app.services.base import BaseModuleService
from app.services.calibration_certificate import parse_iso_date
from app.store import store


class EquipmentDeployService(BaseModuleService):
    MODULE = "equipment_deploy"
    ENTITY = "设备记录"
    OPERATION_TERM = "确认部署"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "设备编号", "设备类型", "校准项目", "部署站点", "部署深度", "部署日期",
        "回收日期", "负责人", "设备状态", "启用证书号", "启用证书版本", "启用核验说明", "备注说明",
    ]
    REQUIRED_FIELDS = ["设备编号", "设备类型", "校准项目", "部署站点", "部署日期"]
    STATUS_ORDER = ["待部署", "已部署", "运行中", "已回收"]
    ACTION_RULES = {"确认部署": "已部署", "标记运行": "运行中", "回收设备": "已回收"}
    NEGATIVE_ACTIONS = []

    def _run_action(self, entry_id, action, context):  # type: ignore[override]
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档", None
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围", None

        if action == "标记运行":
            today = parse_iso_date(context.get("today")) or date.today()
            deploy_date = parse_iso_date(entry.get("部署日期")) or today
            cert_service = self._cert_service()
            resolution = cert_service.resolve_for_equipment(
                entry,
                deploy_date=deploy_date,
                requested_cert_no=(context.get("certificate_no") or None),
            )
            if not resolution["ok"]:
                entry["abnormal"] = True
                return None, f"标记运行被证书核验拦截：{resolution['message']}", None

            cert = resolution["certificate"]
            entry["status"] = "运行中"
            entry["pending"] = False
            entry["abnormal"] = False
            entry["启用证书号"] = cert.get("证书编号")
            entry["启用证书版本"] = f"第{cert.get('版本号')}版"
            note = resolution["message"]
            if resolution.get("recheck_required"):
                note += "（本次启用属待补核状态）"
            entry["启用核验说明"] = note
            message = (
                f"设备记录已标记运行，实际使用证书 {cert.get('证书编号')} "
                f"第{cert.get('版本号')}版，证书号已记录"
            )
            if resolution.get("recheck_required"):
                message += "；存在补发新版本待核，需补核"
            receipt = {
                "accepted": True,
                "recheck_required": resolution.get("recheck_required", False),
                "certificate_no": cert.get("证书编号"),
                "instrument_no": entry.get("设备编号"),
                "version_no": cert.get("版本号"),
                "version_status": cert.get("status"),
                "deploy_date": deploy_date.isoformat(),
                "pending_versions": resolution.get("pending_versions", []),
            }
            return entry, message, receipt

        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}", None

    @staticmethod
    def _cert_service():
        # 延迟导入避免服务注册表循环依赖。
        from app.services import SERVICES
        return SERVICES["calibration_certificate"]
