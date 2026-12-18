"""Input cross-checks, independent of statutory limits. No unit guessing."""
from decimal import Decimal
import math
import re

# Article 32, 123-FZ. Additional and unknown classes require human review.
FIRE_CLASSES = tuple(f"Ф{group}.{sub}" for group, maximum in enumerate((4,4,7,4,3),1)
                     for sub in range(1,maximum+1))
# Screening thresholds for possible millimetres pasted into metre fields.
# These are NOT design limits. Atypical sizes require manual confirmation.
SIZES = dict(clear_m=20, leaf_m=10, exit_widths_m=20, flight_width_m=50, required_m=50,
             width_m=80, length_m=150, depth_m=80, guard_m=10, curb_m=5, high_rail_m=5,
             low_rail_m=5, between_rails_m=30, reveal_m=20, stair_width_m=50, wall_m=50,
             height_m=50, flight_m=150, total_m=500, rise_m=30, turn_diameter_m=30,
             turn_length_m=30, turn_width_m=30, glazing_m=20, gap_m=10, projection_m=20,
             headroom_m=50, combined_m=80, passage_m=80, pocket_length_m=80, calculated_m=80,
             path_m=200, opposite_m=200, eaves_m=500, building_m=1200, span_m=1200,
             rc_cantilever_m=300, steel_cantilever_m=300)
# Engineering dimensions only. Excludes kN/m and elevation above sea level.
DIMENSIONS = tuple(SIZES)


def millimetres(data):
    for field in ("opening", "joint"):
        mm, metre = field + "_mm", field + "_m"
        if metre in data:
            if mm in data:
                raise ValueError(f"Укажите один размер в одной единице, {mm} или {metre}")
            value = data.pop(metre)
            if value is not None and not numeric(value):
                raise ValueError(f"{metre} — требуется число в метрах")
            data[mm] = Decimal(str(value)) * 1000 if value is not None else None
    for metre in DIMENSIONS:
        mm = metre+"m"
        if mm not in data:
            continue
        if metre in data:
            raise ValueError(f"Укажите один размер в одной единице, {mm} или {metre}")
        def convert(value):
            if type(value) not in (int,float,Decimal):
                raise ValueError(f"{mm} — требуется число в миллиметрах")
            n=Decimal(str(value))
            if not n.is_finite() or abs(n)>1_000_000_000:
                raise ValueError(f"{mm} — проверьте размер и единицы")
            return n / 1000
        value = data.pop(mm)
        if value is None:
            data[metre]=None
        elif metre=="exit_widths_m" and isinstance(value,list):
            data[metre]=[convert(x) for x in value]
        else:
            data[metre]=convert(value)
    return data


def printable(field,value):
    if field in DIMENSIONS or field in ("effective_width_m","sum_m","min_exit_m"):
        return format((Decimal(str(value))*1000).normalize(),"f").replace(".",",")+" мм"
    if field in ("opening_mm","joint_mm"):
        return str(value)+" мм"
    return value


def standardize(data):
    data = millimetres(dict(data))
    if isinstance(data.get("country"),str):
        data["country"]=data["country"].strip().upper()
    if isinstance(data.get("fire_class"),str):
        tag = re.sub(r"\s+", "", data["fire_class"].upper()).replace("F","Ф").replace(",",".")
        data["fire_class"] = re.sub(r"^Ф\.", "Ф", tag)
    return data


def numeric(value):
    return type(value) in (int,float,Decimal) and abs(value)<=1000000


def issues(data):
    result = []
    tag = data.get("fire_class")
    if tag is not None and tag not in FIRE_CLASSES:
        result.append("fire_class — уточните подкласс по ст. 32 закона № 123-ФЗ, например Ф4.1")
    for key,limit in SIZES.items():
        val = data.get(key)
        values = val if key=="exit_widths_m" and isinstance(val,list) else [val]
        if key=="projection_m" and data.get("rule")=="ramp":
            limit = SIZES["total_m"]
        if any(numeric(x) and x>limit for x in values):
            result.append(key+" — проверьте единицы. Ожидаются метры. Нетипичный габарит требует ручной сверки")
    if data["rule"]=="ramp" and data.get("uniform_slope") is True:
        rise,total,slope = (data.get(k) for k in ("rise_m","total_m","slope_permille"))
        if all(numeric(v) and v>0 for v in (rise,total,slope)):
            rise,total,slope = map(float,(rise,total,slope))
            implied = total*slope/math.hypot(1000,slope)
            if rise>=total or abs(implied-rise)>max(0.001,0.005*rise):
                result.append("slope_permille — перепад, суммарная длина по наклону и уклон не согласуются. "
                              "Ожидаемый перепад при введённом уклоне %.1f мм. Сверьте все три значения" % (implied*1000))
    if data["rule"] == "ramp" and data.get("projection_m") is not None:
        p = data["projection_m"]
        if not numeric(p) or p <= 0:
            result.append("projection_mm — подтвердите положительную горизонтальную проекцию")
        else:
            h, t, gradient = (data.get(k) for k in ("rise_m", "total_m", "slope_permille"))
            if numeric(h) and h > 0 and data.get("uniform_slope") is True:
                if numeric(t) and t > 0 and abs(math.hypot(float(p), float(h)) - float(t)) > 0.001:
                    result.append("projection_mm — проекция не согласуется с перепадом и длиной по наклону")
                if numeric(gradient) and abs(float(p)*float(gradient)/1000-float(h)) > 0.001:
                    result.append("slope_permille — надпись расходится с горизонтальной проекцией")
    return result


def geometry(data):
    """For display and sanity checks. No substitution into the rule's input."""
    if data["rule"]!="ramp" or data.get("uniform_slope") is not True:
        return None
    h,t=data.get("rise_m"),data.get("total_m")
    p=data.get("projection_m")
    if numeric(h) and numeric(p) and 0 < h <= SIZES["rise_m"] and 0 < p <= SIZES["total_m"]:
        return dict(projection_mm=float(p)*1000, inclined_mm=math.hypot(float(h),float(p))*1000,
                    slope_permille=1000*float(h)/float(p),
                    basis="По перепаду и горизонтальной проекции без площадок. Для сверки ввода.")
    if not (numeric(h) and numeric(t) and 0<h<t<=SIZES["total_m"] and h<=SIZES["rise_m"]):
        return None
    h,t=float(h),float(t)
    if not 0<h<t:
        return None
    projection=math.sqrt((t-h)*(t+h))
    if not projection:
        return None
    return dict(projection_mm=projection*1000,slope_permille=1000*h/projection,
                basis="По перепаду и сумме наклонных длин без площадок. Для сверки ввода.")


def demo(data):
    return any("учебн" in str(data.get(key,"")).casefold()
               for key in ("project_basis","measurement","fire_basis","date_context","location"))
