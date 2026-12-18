"""Illustrative arithmetic only. Reconcile all conditions with current sources."""
from decimal import Decimal

BANDS = [(30, 40, 15, 110), (40, 50, 12, 110), (50, 60, 9, 110), (61, 80, 6, 36)]
DISTRICTS = dict(zip("I II III IV V VI VII VIII".split(), ("0.5","1","1.5","2","2.5","3","3.5","4")))


def present(v):
    return isinstance(v, str) and bool(v.strip())


def number(v, positive=True):
    if type(v) not in (int, float, Decimal):
        return None
    x = Decimal(str(v))
    return x if x.is_finite() and abs(x) <= 1_000_000 and (not positive or x > 0) else None


class Inputs:
    def __init__(self, data):
        self.data = data
        self.missing = []

    def need(self, field, label, check=present):
        v = self.data.get(field)
        if not check(v):
            self.missing.append(f"{field} — {label}")
            return None
        return v

    def num(self, field, label, positive=True):
        return number(self.need(field, label, lambda v: number(v, positive) is not None), positive)

    def flag(self, field, label):
        return self.need(field, label, lambda x: type(x) is bool)


def scope(data, name):
    q = Inputs(data)
    region = q.need("country", "страна применения, код RU")
    if region and region != "RU":
        return "outside", ["Правила ограничены территорией РФ"]
    kind = q.need("object", "тип объекта")
    if name == "ramp" and kind == "private_single_family":
        return "outside", ["Пункт 1.3 исключает одноквартирный жилой дом в частной собственности"]
    q.need("location", "регион, муниципалитет и площадка")
    stage = q.need("stage", "стадия")
    work = q.need("work", "вид работ")
    if stage and stage != "design" or work and work not in ("new", "reconstruction"):
        q.missing.append("Для этой стадии или вида работ нужна отдельная проверка области применения")
    if q.flag("special_conditions", "специальные условия или исключения") is True:
        q.missing.append("Проверить специальный режим и исключения для объекта")
    if name == "ramp":
        if q.flag("accessible_route", "маршрут для МГН") is False:
            q.missing.append("Уточнить назначение маршрута и его доступность")
        if kind and kind != "public":
            q.missing.append("Уточнить область применения для данного назначения здания")
        if q.flag("open_access", "открытый доступ населения") is False:
            q.missing.append("Отдельно установить требования для объекта с ограниченным доступом")
        route = q.need("route", "тип пандуса и связь с наружной лестницей")
        if route in ("curb", "internal"):
            return "outside", ["Это другая область применения. Сверить раздел 5.4 или 6"]
        if route and route != "external_stair":
            q.missing.append("Проверить ссылку на 5.1.14 для конкретного маршрута")
        rise = q.num("rise_m", "перепад высот, м")
        if rise is not None and not Decimal("0.014") <= rise <= 6:
            q.missing.append("Перепад вне диапазона 0,014–6,0 м этой ветви. Проверить способ подъёма")
    else:
        if kind and kind != "canopy":
            q.missing.append("Методика здесь проверена только для навеса")
        if q.need("action", "вид нагрузки") not in (None, "roof_snow"):
            return "outside", ["Пункт 10.1 относится к снегу на покрытии"]
        if q.need("quantity", "нормативное значение на горизонтальную проекцию") not in (None, "normative_horizontal"):
            return "outside", ["Вес на земле и расчётное значение напрямую с формулой 10.1 не сравниваются"]
        q.need("limit_state", "группа предельных состояний", lambda x: type(x) is int and x in [1,2])
    return ("unknown" if q.missing else "within"), q.missing


def ramp(data):
    q = Inputs(data)
    slope = q.num("slope_permille", "продольный уклон, ‰, без округления")
    length = q.num("flight_m", "длина одного марша, м")
    total = q.num("total_m", "суммарная длина наклонных поверхностей, м")
    q.need("measurement", "источник размеров и способ измерения")
    if q.flag("uniform_slope", "одинаковый уклон всех маршей") is False:
        q.missing.append("Разные уклоны. Нужна проверка всех маршей и общего ограничения")
    if total is not None and length is not None and length > total:
        q.missing.append("Длина марша больше суммы. Исправить исходные данные")
    result = dict(state="insufficient", missing=q.missing, table="5.1", notes=[1, 2])
    if q.missing:
        return result
    result.update(slope_permille=float(slope), flight_m=float(length), total_m=float(total))
    if slope > 80:
        result["branch"] = "Примечание 1"
        if slope > 100 or total > 5 or data.get("constrained") is False or data.get("assisted") is False:
            result["state"] = "exceeds"
        else:
            result["branch"] = "Примечание 2, стеснённые условия, помощь сопровождающего, до 5 м"
            q.flag("constrained", "подтверждение стеснённых условий")
            q.flag("assisted", "обеспечено сопровождение")
            if not q.missing:
                result["state"] = "within_exception"
        return result
    options = [dict(range_permille=[lo, hi], flight_limit_m=single, total_limit_m=combined,
                    within=length <= single and total <= combined)
               for lo, hi, single, combined in BANDS if lo <= slope <= hi]
    result["rows"] = options
    if not options:
        result["state"] = "manual"
        q.missing.append("Нет однозначной строки для такого уклона, округление не применялось")
    elif len({o["within"] for o in options}) > 1:
        result["state"] = "ambiguous"
        q.missing.append("Две включительные границы. Необходимо обосновать выбор строки таблицы 5.1")
    else:
        result["state"] = "within" if options[0]["within"] else "exceeds"
    return result

def checked_ramp(data):
    result = ramp(data)
    if result["state"] not in ("within", "within_exception", "exceeds"):
        return result
    h, length = number(data.get("rise_m")), number(data.get("total_m"))
    if h is None or length is None or not 0 < h < length:
        return dict(state="insufficient", missing=["Проверьте перепад и длину по наклону"])
    actual = 1000 * h / (length * length - h * h).sqrt()
    alternate = ramp(dict(data, slope_permille=actual))
    def branch(a):
        return (a["state"], a.get("branch"), [v["range_permille"] for v in a.get("rows", [])])
    projection = number(data.get("projection_m"))
    projected = ramp(dict(data, slope_permille=1000*h/projection)) if projection else result
    if branch(alternate) != branch(result) or branch(projected) != branch(result):
        return dict(state="insufficient", missing=[
            "slope_permille — уклон по геометрии и введённое значение попадают в разные ветви. "
            "Проверьте уклон без округления и способ измерения длин"])
    return result


def snow(data):
    q = Inputs(data)
    elevation = q.num("elevation_m", "отметка площадки над уровнем моря, м", False)
    mountain = q.flag("mountain_or_unstudied", "горный или малоизученный район по карте 1 приложения Е")
    terrain = q.flag("complex_terrain", "сложный рельеф")
    listed = q.flag("in_k", "проверка населённого пункта по приложению К")
    q.need("ground_source", "обоснование Sg с привязкой к площадке")
    source = q.need("ground_method", "метод определения Sg")
    special = mountain or (terrain and elevation is not None and elevation > 500)
    sg = None
    if special:
        if source not in ("elevation", "hydromet"):
            q.missing.append("Для особой площадки нужны примечание 1 к карте 1 приложения Е и коэффициент из таблицы Е.1 либо гидрометеоданные")
        else:
            q.need("site_study", "расчёт с высотным коэффициентом или заключение гидрометеослужбы")
            sg = q.num("sg_kpa", "обоснованный вес снега на земле, кПа")
    elif source == "hydromet":
        q.need("site_study", "обоснование уточнения по 10.2")
        sg = q.num("sg_kpa", "уточнённый вес снега на земле, кПа")
    elif listed is True and source == "appendix_k":
        sg = q.num("sg_kpa", "значение приложения К для места строительства, кПа")
    elif listed is False and source == "district":
        district = q.need("district", "снеговой район I–VIII по карте", lambda v: present(v) and v in DISTRICTS)
        if district:
            sg = Decimal(DISTRICTS[district])
            if "sg_kpa" in data and number(data["sg_kpa"]) != sg:
                q.missing.append("Переданный Sg расходится с таблицей 10.1")
    else:
        q.missing.append("Проверить приоритет приложения К и основания использования таблицы 10.1")
    q.need("roof", "форма, уклон и размеры покрытия")
    q.need("scheme", "схема приложения Б или отдельное обоснование по 10.4")
    q.need("drift", "перепады, примыкания, перенос, сход снега и неравномерные схемы")
    factors = []
    for key, label in [("mu","форма, 10.4"), ("ce","снос, 10.5–10.9"), ("ct","тепловой режим, 10.10")]:
        v = q.num(key, label, key != "mu")
        if v is not None and v < 0:
            q.missing.append(key+" — отрицательный коэффициент")
        factors.append(v)
        q.need(key+"_source", "основание коэффициента, "+label)
    result = dict(state="insufficient", missing=q.missing, formula="S0 = ce × ct × μ × Sg",
                  method=source, unit="кПа = кН/м²", note="Sg относится к земле, S0 к горизонтальной проекции покрытия")
    if q.missing or sg is None:
        return result
    mu, ce, ct = factors
    value = mu * ce * ct * sg
    result.update(sg_kpa=str(sg), s0_kpa=str(value), state="calculated")
    if data.get("limit_state") == 1:
        result.update(gamma_f="1.4", clause_gamma="4.2, 10.12",
                      factored_single_action_kpa=str(Decimal("1.4")*value))
    else:
        result["gamma_review"] = "Для второй группы отдельно уточните коэффициент и исключения по 4.2"
    given = q.num("project_s0_kpa", "сопоставимое S0 в проекте, кПа", False)
    q.need("measurement", "ссылка на проектный расчёт")
    if given is not None and given < 0:
        q.missing.append("Отрицательная снеговая нагрузка")
    if not q.missing:
        result.update(project_s0_kpa=str(given), state="equal" if given == value else "different",
                      delta_kpa=str(given-value))
    return result
