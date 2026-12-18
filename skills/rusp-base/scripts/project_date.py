"""Narrow date-selection aid for RF project documentation. Dates are calendar dates."""
from calendar import monthrange
from datetime import date
import re

TRANSITION = "2024-09-01"


def parsed_date(s):
    try:
        return date.fromisoformat(s).isoformat() if isinstance(s, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",s) else None
    except ValueError:
        return None


def plus_eighteen_months(start):
    d = date.fromisoformat(start)
    year, m0 = divmod(d.year * 12 + d.month - 1 + 18, 12)
    if year > 9999:
        return None
    month = m0 + 1
    return date(year, month, min(d.day, monthrange(year, month)[1])).isoformat()


def choose(data, checked):
    requested = parsed_date(data.get("on"))
    ctx = data.get("date_context")
    issues = []
    result = dict(on=requested, method="provided", gaps=issues, regime="unconfirmed")
    if data.get("country") != "RU":
        issues.append("Не установлено применение права РФ")
        return result
    if not isinstance(ctx, dict):
        issues.append("Основание даты и переходный режим не проверены")
        return result
    mode = ctx.get("mode")
    result["method"] = mode
    if mode == "operation":
        if data.get("stage")!="operation" or data.get("work")!="operation" or data.get("rule") not in ("survey","inspection"):
            issues.append("Подтвердить эксплуатацию здания и основание проверки")
        if not isinstance(ctx.get("basis"),str) or not ctx["basis"].strip():
            issues.append("Подтвердить основание выбора даты эксплуатации")
        if requested and TRANSITION <= requested <= checked and not issues:
            result["regime"] = "registry_to_check"
        else:
            issues.append("Сверить дату эксплуатационного контроля и действие норм на эту дату")
        return result
    if mode == "design":
        if data.get("stage") == "operation" or data.get("work") == "operation":
            issues.append("Для эксплуатации уточните основание даты эксплуатационного контроля")
        if not isinstance(ctx.get("basis"),str) or not ctx["basis"].strip():
            issues.append("Укажите основание даты проектирования")
        if requested and TRANSITION <= requested <= checked and not issues:
            result["regime"] = "registry_to_check"
        else:
            issues.append("Сверить дату и применимую редакцию законодательства")
        return result
    if data.get("stage") == "operation" or data.get("work") == "operation":
        issues.append("Уточните применимость режима экспертизы при эксплуатации")
    decision = None
    if mode == "amended_positive":
        decision = parsed_date(ctx.get("initial_requirements_on"))
        if not decision or ctx.get("positive_opinion") is not True:
            issues.append("Нужны исходное положительное заключение и дата применённых при экспертизе требований")
        # A previous opinion date alone is not the date of the initial requirements.
        if ctx.get("initial_registry_regime_confirmed") is not True:
            issues.append("Подтвердить первоначальный режим и действие переходных положений")
    elif mode in ("nonlinear", "linear", "linear_no_plan"):
        receipt = parsed_date(ctx.get("received_on"))
        if not receipt or receipt > checked:
            issues.append("Уточнить фактическую дату поступления на экспертизу на дату проверки")
        if mode == "linear_no_plan":
            if not isinstance(ctx.get("exemption_basis"), str) or not ctx["exemption_basis"].strip():
                issues.append("Обосновать отсутствие обязанности подготовки документации по планировке")
            decision = receipt
        else:
            field = "gpzu_on" if mode == "nonlinear" else "ppt_on"
            base = parsed_date(ctx.get(field))
            if not base or not receipt or base > receipt:
                issues.append("Сверить основание и хронологию "+field+" и received_on")
            else:
                boundary = plus_eighteen_months(base)
                result["boundary"] = boundary
                if boundary:
                    decision = base if receipt <= boundary else receipt
                if base < TRANSITION:
                    result["regime"] = "legacy_article_6"
                    issues.append("Ст. 4 закона 653-ФЗ. Для экспертизы проверить ст. 6 закона 384-ФЗ в прежней редакции")
    else:
        issues.append("Сценарий выбора даты не реализован")
    result["calculated"] = decision
    if not decision or decision > checked:
        issues.append("Не подтверждена дата применения требований")
    elif "on" in data and requested != decision:
        issues.append("Заданная дата расходится с датой по основанию. Уточнить документы")
        result["on"] = None
    else:
        result["on"] = decision
    if result["regime"] == "unconfirmed" and decision:
        if decision < TRANSITION:
            issues.append("Нужна прежняя редакция ст. 6 закона 384-ФЗ")
        elif not issues:
            result["regime"] = "registry_to_check"
    return result

