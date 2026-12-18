"""Bounded comparisons. Dimensions in metres, slopes in permille unless stated otherwise."""
from decimal import Decimal as D


def scope(q, rule):
    code = rule["code"]
    country = q.need("country", "страна применения, RU")
    if country and country != "RU":
        return "outside", ["Проверка ограничена территорией РФ"]
    kind = q.need("object", "тип объекта")
    if code.startswith("СП 59.") and kind == "private_single_family":
        return "outside", ["Уточнить исключение для частного одноквартирного дома по 1.3"]
    expected = "apartment" if code.startswith("СП 54.") else "public"
    if kind and kind != expected:
        q.missing.append("Для этого типа здания нужна другая ветвь проверки области применения")
    q.need("location", "регион, муниципалитет и площадка")
    operating = code.startswith("СП 255.")
    stage = q.need("stage", "стадия эксплуатации" if operating else "стадия проектирования")
    work = q.need("work", "эксплуатация" if operating else "новое строительство или реконструкция")
    if operating:
        if stage and stage!="operation" or work and work!="operation":
            return "outside", ["Ветка предназначена для эксплуатационного контроля"]
        if q.flag("excluded_255","особо опасный, технически сложный или линейный объект"):
            return "outside", ["Проверить исключения п. 1.2 СП 255"]
        if q.flag("ordinary_surface_building","обычное наземное здание без специальных режимов") is False:
            q.missing.append("Сверить специальные объекты, уникальность и область применения ГОСТ 31937")
    elif stage and stage != "design" or work and work not in ("new","reconstruction"):
        q.missing.append("Отдельно проверить вид работ и стадию")
    route = q.need("route", "проверяемый элемент или расчёт, ожидается "+rule["route"])
    if route and route != rule["route"]:
        return "outside", ["Выбран другой элемент. Ветка ограничена сценарием "+rule["route"]]
    if q.flag("special_conditions", "специальные условия или исключения") is True:
        q.missing.append("Проверить особый режим объекта и применимые исключения")
    if code.startswith("СП 59."):
        if q.flag("open_access", "открытый доступ населения") is False:
            q.missing.append("Отдельно рассмотреть объекты с ограниченным доступом")
        if q.flag("accessible_route", "участок предназначен для движения МГН") is False:
            q.missing.append("Установить, требуется ли доступность этого участка")
    if code.startswith("СП 54."):
        h = q.num("building_m", "высота здания для области применения СП 54, м")
        if h is not None and h > 75:
            q.missing.append("Проверить требования к высотному зданию")
    if code.startswith("СП 1."):
        q.need("fire_class", "класс функциональной пожарной опасности")
    if code.startswith("ГОСТ "):
        if q.need("limit_state", "группа предельных состояний", lambda n:type(n) is int and n in (1,2)) == 2:
            return "outside", ["Для второй группы применяется отдельная ветвь пункта 10.3"]
        q.need("brief", "задание с согласованным классом и уровнем ответственности")
        if q.flag("agreed", "согласование генерального проектировщика и заказчика") is False:
            q.missing.append("Подтвердить класс и коэффициент по пункту 10.2")
    return ("unknown" if q.missing else "within"), q.missing


def compare(name, q):
    data = q.data
    checks = []
    result = dict(state="insufficient", missing=q.missing, checks=checks)
    q.need("measurement","источник размеров или расчётных данных")

    def choice(key, options):
        return q.need(key, "допустимые значения "+", ".join(options), lambda x:x in options)

    def count(key, label):
        return q.need(key, label, lambda x:type(x) is int and 0 <= x <= 10_000_000)

    def nonnegative(key, label):
        value = q.num(key, label, False)
        if value is not None and value < 0:
            q.missing.append(key+" — значение не может быть отрицательным")
            return None
        return value

    def test(key, value, op, target):
        if value is None or target is None:
            return
        ok = {"≥":value >= target, "≤":value <= target, "=":value == target}[op]
        checks.append(dict(field=key, actual=str(value), op=op, target=str(target), passed=ok))

    def dimension(key, target, op="≥"):
        test(key, q.num(key, "размер, м"), op, D(str(target)) if target is not None else None)

    def flag(key, label):
        test(key, q.flag(key, label), "=", True)

    def slope(key, limit):
        test(key, nonnegative(key, "модуль уклона, ‰"), "≤", limit)

    def manual(why):
        q.missing.append(why)
        result["state"] = "manual"

    if name == "ramp_width":
        flow = count("flow_hour","максимум пешеходов в обоих направлениях за час")
        q.need("flow_source", "обоснование интенсивности движения")
        minimum = None
        if flow is not None:
            if flow <= 2400:
                q.need("width_source","расчёт по СП 42 и СП 35")
                calc = q.num("calculated_m","ширина по расчёту, м")
                if calc is not None:
                    minimum = max(calc,D("0.9"))
            else:
                minimum = D("1.8")
        dimension("width_m", minimum)
    elif name == "landing":
        two = q.flag("two_way", "встречное движение")
        turn = q.flag("turn","изменение направления")
        if two is not None and turn is not None:
            dimension("width_m", "1.8" if two else "1.5")
            dimension("length_m", "1.8" if two and turn else "1.5")
        if two is False:
            clear = q.num("between_rails_m","между поручнями в свету, м")
            test("between_rails_m",clear,"≥",D("0.9"))
            test("between_rails_m",clear,"≤",D("1.0"))
        choice("drainage", ("toward_descent","transverse"))
        drain = nonnegative("drain_permille","уклон для водоотвода, ‰")
        test("drain_permille",drain,"≥",5)
        test("drain_permille",drain,"≤",10)
        dimension("curb_m","0.05")
        flag("both_sides","ограждения с поручнями по обеим сторонам")
        flag("aligned","поручни в плоскости края прохожей части")
        dimension("low_rail_m","0.7","=")
        dimension("high_rail_m","0.9","=")
    elif name == "grate":
        if q.flag("outside_clear","вне прохожей части") is False:
            flag("perpendicular_cutoff","поперечная отсекающая решётка перпендикулярно пути")
        shape = choice("cell", ("round","slot"))
        if shape:
            test("opening_mm",q.num("opening_mm","диаметр или просвет ячейки, мм"),"≤",18 if shape == "round" else 13)
    elif name == "dropoff":
        slope("long_permille",20)
        slope("cross_permille",20)
        flag("even","ровное покрытие")
        flag("nonslip","нескользкое покрытие")
    elif name == "curb":
        width = q.num("width_m","ширина центральной поверхности, м")
        test("width_m",width,"≥",D("1.5"))
        test("width_m",width,"≤",q.num("path_m","ширина прохожей части, м"))
        slope("cross_permille",10)
        constrained = q.flag("constrained","стеснённые условия")
        if constrained:
            q.need("constraint_basis","подтверждение стеснённых условий")
        slope("long_permille", (80 if constrained else 60) if constrained is not None else None)
        if q.flag("sloped_sides","есть наклонные боковые грани"):
            slope("side_permille",180)
    elif name == "entrance":
        has = q.flag("has_ramp","есть пандус у входа")
        w = depth = None
        if has:
            w, depth = "2.2","2.2"
        elif has is False:
            auto = q.flag("auto_sliding","автоматические раздвижные двери")
            if auto:
                w, depth = "1.9","1.2"
            elif auto is False:
                if data.get("work") == "reconstruction" or q.flag("adaptation","режим разумного приспособления"):
                    flag("handles_642","ручки расположены по 6.4.2")
                    w, depth = "1.4","1.8"
                else:
                    w, depth = "1.6","2.2"
        dimension("width_m", w)
        dimension("depth_m", depth)
    elif name == "door":
        if q.flag("measured_90","проём измерен при открытии на 90°") is False:
            q.missing.append("Переизмерить ширину при открытии на 90°")
        bearing = data.get("work") == "reconstruction" and q.flag("bearing","проём в несущей конструкции")
        minimum = "0.8" if bearing else "0.9"
        if q.flag("evacuation","эвакуация через эту дверь"):
            people = count("m2_m4","число эвакуирующихся М2–М4")
            if people is not None and people > 15:
                minimum = "1.2"
                result["branch"] = "Примечание к 6.1.5 и пункт 6.2.21"
            else:
                result["branch"] = "Дополнительно проверить 6.2.21 и пожарные требования к выходу"
        dimension("clear_m",minimum)
        if q.flag("double_leaf","двухстворчатая дверь"):
            dimension("leaf_m","0.9","=")
        test("delay_s", nonnegative("delay_s","задержка автозакрывания, с"), "≥", 5)
    elif name == "opening":
        depth = nonnegative("reveal_m","глубина откоса, м")
        if depth is not None and depth > 1:
            passage = q.num("passage_m","ширина коммуникационного прохода, м")
            if passage is not None:
                dimension("clear_m",max(D("1.2"),passage))
        elif depth is not None:
            dimension("clear_m","0.9")
    elif name == "accessible_exit":
        if q.flag("car_storage","помещение хранения автомобилей"):
            manual("Нужна специальная норма для хранения автомобилей")
        m = count("m2_m4","число эвакуирующихся М2–М4")
        nm = count("nm_nt","число НМ и НТ в помещении")
        if m == 0 and data.get("m4") is True:
            manual("Наличие М4 противоречит нулевому числу М2–М4. Сверьте состав потока")
            return result
        if (m is not None and m > 15) or (nm is not None and nm > 5):
            dimension("clear_m","1.2")
        elif m is not None and nm is not None:
            m4 = q.flag("m4","присутствуют люди группы М4")
            cls = q.need("fire_class","класс функциональной пожарной опасности")
            if m4 and cls and cls != "Ф1.3":
                dimension("clear_m","0.9")
            elif m4 is not None and cls:
                manual("Нет основания назначить минимальную ширину по этой ветви 6.2.21")
    elif name == "exit_width":
        n = count("evacuees","эвакуирующиеся через рассматриваемые выходы, чел.")
        if n is not None and (n == 0 or data.get("room") == "single_workplace" and n != 1):
            manual("Сверьте число эвакуирующихся и назначение помещения для этого выхода")
            return result
        if n is not None and n >= 50:
            dimension("clear_m","1.2")
        elif n is not None:
            room = choice("room", ("ordinary","utility","pantry","toilet_cubicle","shower_cubicle","bathroom","single_workplace"))
            exception = room in ("toilet_cubicle","shower_cubicle","bathroom","single_workplace")
            if room in ("utility","pantry"):
                area = q.num("area_m2","площадь помещения, м²")
                workplaces = q.flag("permanent_jobs","постоянные рабочие места")
                exception = area is not None and area <= 20 and workplaces is False
            if room:
                dimension("clear_m","0.6" if exception else "0.8")
    elif name == "exit_height":
        h = q.num("height_m","высота выхода в свету, м")
        minimum = D("1.9")
        if h is not None and h < minimum:
            flag("marked","верхний край обозначен по ГОСТ 12.4.026")
            flag("injury_safe","обеспечена травмобезопасность")
            room = choice("room",("ordinary","not_permanently_occupied","single_workplace"))
            if room in ("not_permanently_occupied","single_workplace"):
                minimum = D("1.8")
            if h < minimum and h >= D("1.5"):
                keep = q.flag("retain","сохраняется существующая геометрия выхода")
                if keep:
                    unchanged = data.get("work") == "reconstruction" and q.flag("untouched","работы не затрагивают выход")
                    if unchanged or q.flag("monument","статус памятника архитектуры"):
                        q.need("height_basis","обоснование сохранения фактической высоты выхода")
                        minimum = D("1.5")
        test("height_m",h,"≥",minimum)
    elif name == "stair_guard":
        flag("handrail","наличие поручня")
        gap = nonnegative("gap_m","максимальный горизонтальный просвет между маршами либо ограждениями, м")
        if gap is not None:
            strict = gap > D("0.12")
            dimension("guard_m","1.2" if strict else "0.9","=" if strict else "≥")
    elif name == "roof_guard":
        shape = choice("shape", ("flat","pitched"))
        if shape == "flat":
            if q.flag("occupied","эксплуатируемая кровля") is False:
                dimension("guard_m","1.2")
            elif data.get("occupied") is True:
                manual("Проверить требования к эксплуатируемой плоской кровле")
        elif shape == "pitched":
            pitch = q.num("slope_percent","уклон кровли в процентах")
            eaves = q.num("eaves_m","высота до карнизного свеса, м")
            if pitch is not None and eaves is not None:
                high = eaves > (10 if pitch <= 12 else 7)
                dimension("guard_m","1.2" if high else "0.6","≥" if high else "=")
    elif name == "public_guard":
        choice("element",("balcony","loggia","gallery","type3_stair","terrace","occupied_roof"))
        dimension("guard_m","1.2")
        flag("continuous","непрерывное ограждение")
        flag("handrail","наличие поручня")
        test("load_kn_m",q.num("load_kn_m","подтверждённая расчётом нагрузка, кН/м"),"≥",D("0.3"))
    elif name == "crossing":
        slope("long_permille",30)
        slope("cross_permille",30)
    elif name == "stair_rails":
        for k,label in [("guard_both","ограждения с обеих сторон"),("rails_both","поручни с обеих сторон"),
                        ("guard_continuous","непрерывность ограждения по всей длине"),
                        ("rails_continuous","непрерывность поручней по всей длине"),
                        ("standard_51261","проверка по ГОСТ Р 51261")]:
            flag(k,label)
    elif name == "entry_levels":
        rise=nonnegative("rise_m","перепад площадки относительно тротуара, м")
        stairs=q.flag("stairs","есть лестница")
        if stairs and q.flag("main_entry","главный вход"):
            width=q.num("stair_width_m","ширина лестницы, м")
            if width is not None and width>=4:
                flag("divider_bilateral","разделительные двусторонние поручни")
        if rise is not None and rise>0:
            ramp=q.flag("ramp_present","наличие пандуса")
            test("ramp_present",ramp,"=",True)
            if ramp and q.flag("rail_free","пандус без поручня по специальному условию"):
                result["branch"]="Допуск пандуса без поручня по 6.1.2"
                test("rise_m",rise,"≤",D("0.2"))
                slope("slope_permille",100)
                flag("one_side","пандус предусмотрен хотя бы с одной стороны")
        elif rise==0 and not checks:
            manual("При нулевом перепаде проверить иные условия входа. Условие о пандусе при перепаде не возникло")
    elif name == "paving":
        flag("hard","твёрдый материал")
        flag("even","ровность")
        flag("no_vibration","отсутствие вибрации при движении")
        test("loose",q.flag("loose","использован рыхлый материал"),"=",False)
        if q.flag("blocks","бетонные плиты или брусчатка"):
            test("joint_mm",nonnegative("joint_mm","толщина шва, мм"),"≤",10)
        weather=choice("weather",("ordinary","wet_freezing","other"))
        f=nonnegative("friction","продольный коэффициент сцепления, кН/кН")
        if weather=="ordinary":
            test("friction",f,"≥",D("0.6"))
            test("friction",f,"≤",D("0.75"))
        elif weather=="wet_freezing":
            test("friction",f,"≥",D("0.4"))
        elif weather=="other":
            manual("Уточнить режим испытания для сырой погоды или мороза по отдельности")
    elif name == "controls":
        device=choice("device",("handle","button","socket"))
        h=nonnegative("height_m","высота от пола, м")
        if device:
            socket=device=="socket"
            test("height_m",h,"≥",D("0.4" if socket else "0.85"))
            test("height_m",h,"≤",D("0.8" if socket else "1.1"))
            if not socket:
                test("wall_m",nonnegative("wall_m","до боковой стены, м"),"≥",D("0.6"))
    elif name == "corridor":
        mode=choice("mode",("normal","pockets","calculation","link"))
        width=q.num("width_m","минимальная ширина в свету, м")
        dimension("height_m","2.1")
        if mode=="pockets":
            result["branch"]="Вариант с карманами для разъезда"
            if width is not None and D("1.5")<width<D("1.8"):
                manual("Ширина между указанным диапазоном для карманов и общим минимумом. Проверить обоснование")
            elif width is not None and width>=D("1.8"):
                test("width_m",width,"≥",D("1.8"))
            else:
                test("width_m",width,"≥",D("1.2"))
                dimension("pocket_length_m","2")
                dimension("combined_m","1.8")
                flag("visible","следующий карман в прямой видимости")
        elif mode=="calculation":
            q.need("capacity_basis","обоснование числа пользователей кресел на этаже")
            people=count("wheelchairs","число пользователей кресел на этаже")
            if people is not None:
                test("width_m",width,"≥",D("1.4" if people<=1 else "1.8"))
        elif mode:
            test("width_m",width,"≥",D("2" if mode=="link" else "1.8"))
        turn=choice("turn",("none","90","180"))
        dead=q.flag("dead_end","тупиковый коридор")
        if turn=="90":
            dimension("turn_width_m","1.2")
            dimension("turn_length_m","1.2")
        if dead or turn=="180":
            dimension("turn_diameter_m","1.4")
    elif name == "projection":
        place=choice("placement",("stand","wall","overhead"))
        if place=="overhead":
            h=q.num("headroom_m","минимальный просвет, м")
            if h is not None and h<D("2.1"):
                flag("blocked","установлена преграда, исключающая доступ")
            else:
                test("headroom_m",h,"≥",D("2.1"))
        elif place:
            ext=nonnegative("projection_m","выступ, м")
            if place=="stand":
                test("projection_m",ext,"≤",D("0.30"))
            else:
                h=nonnegative("height_m","высота рассматриваемого сечения от пола, м")
                if h is not None and not D("0.7")<=h<=D("2.1"):
                    manual("Проверить пересечение элемента с полосой 0,7–2,1 м по всей высоте")
                elif q.flag("fire_equipment","пожарное оборудование"):
                    test("projection_m",ext,"≤",D("0.20"))
                else:
                    test("projection_m",ext,"≤",D("0.10"))
                    flag("rounded","скругление краёв")
    elif name in ("exit_landing","porch"):
        leaf=q.num("leaf_m","ширина полотна одной наружной двери, м")
        flag("horizontal","горизонтальная входная площадка")
        limit=leaf*D("1.5") if leaf is not None else None
        dimension("width_m",limit)
        if name=="exit_landing":
            dimension("depth_m",limit)
        else:
            steps=count("steps","число ступеней")
            rise=nonnegative("rise_m","подъём над тротуаром, м")
            if steps is not None and steps>=3 and rise is not None and rise>D("0.45"):
                dimension("guard_m","0.9")
    elif name == "evac_corridor":
        section=choice("section",("corridor","single_workplace","other"))
        people=count("evacuees","число эвакуирующихся по участку")
        if section=="single_workplace" and people!=1:
            manual("Уточнить, действительно ли это проход к одиночному рабочему месту")
        width=q.num("width_m","ширина до вычета полотен, м")
        deduction=D(0)
        if section=="corridor":
            layout=choice("door_layout",("none","one","both"))
            if layout in ("one","both"):
                if data.get("fire_class") == "Ф1.3":
                    manual("Исключение для секционного коридора Ф1.3 между квартирой и лестничной клеткой. Проверить область отдельно")
                if q.flag("equal_leaves","все открывающиеся в коридор полотна одинаковой ширины") is False:
                    manual("Нужна раскладка полотен разной ширины по участкам")
                leaf=q.num("leaf_m","ширина полотна, м")
                offset=nonnegative("opposite_m","минимум между противоположными дверями, м") if layout=="both" else None
                if leaf and (layout=="one" or offset is not None):
                    deduction=leaf*(D("0.5") if layout=="one" or offset>=10 else 1)
        if people is not None and width and section and not q.missing:
            minimum=D("0.7" if section=="single_workplace" else "1.2" if people>50 else "1.0")
            result["branch"]="Вычет из ширины пути, м — "+str(deduction)
            test("effective_width_m",width-deduction,"≥",minimum)
    elif name == "stair_exit":
        choice("destination",("outdoors","lobby"))
        q.need("width_basis","расчёт требуемой ширины пути по маршу")
        need=q.num("required_m","требуемая ширина выхода по пути на марше, м")
        if data.get("fire_class") in ("Ф2.1","Ф2.2","Ф4.1"):
            actual=q.num("flight_width_m","ширина марша между ограждениями или стеной и ограждением, м")
            if actual is not None and need:
                need=max(actual,need)
        widths=q.need("exit_widths_m","список ширин выходов в свету, м",lambda x:isinstance(x,list) and 1<=len(x)<=1000)
        if widths and need:
            from math import isfinite
            if any(type(w) not in (int,float,D) or not 0<w<=1000000 or not isfinite(w) for w in widths):
                q.missing.append("exit_widths_m — нужны положительные размеры каждого выхода, м")
            elif len(widths)>1 and need<D("1.2"):
                manual("При требуемой ширине менее 1,2 м проверить несколько выходов отдельно")
            else:
                values=[D(str(w)) for w in widths]
                test("sum_m",sum(values),"≥",need)
                if len(values)>1:
                    test("min_exit_m",min(values),"≥",D("0.9"))
    elif name == "storage":
        test("socket_count",count("socket_count","число розеток в кладовой"),"=",0)
    elif name == "child_window":
        flag("child_lock","защита от открывания детьми")
        flag("fall_protection","мероприятия от случайного выпадения")
        flag("standard_23166","проектирование проверено по ГОСТ 23166")
    elif name == "low_window":
        bottom=nonnegative("glazing_m","от чистого пола до низа светопрозрачного заполнения, м")
        if bottom is not None and bottom<D("0.9"):
            flag("safety_measures","меры безопасности для низкого остекления")
            flag("standard_56926","учтены требования ГОСТ Р 56926")
        elif bottom is not None:
            result["branch"]="При высоте от 0,9 м условие п. 6.4.9 не возникает. Проверить п. 6.4.8"
            result["state"]="outside"
    elif name == "guard_detail":
        flag("continuous","непрерывность ограждения")
        flag("handrail","наличие поручня")
        flag("load_verified","расчёт на горизонтальную нагрузку по СП 20")
        if q.flag("metal","металлическая конструкция"):
            flag("standard_25772","технические решения проверены по ГОСТ 25772")
    elif name == "inspection":
        high=q.flag("high_responsibility","повышенный уровень ответственности")
        freq=choice("frequency",("daily","weekly","less"))
        if high is not None and freq:
            result["branch"]="Ежедневно" if high else "Еженедельно"
            test("frequency",freq,"=", "daily" if high or freq=="daily" else "weekly")
    elif name == "survey":
        from operation import periodic
        periodic(q,result,test,manual,choice)
    elif name == "reliability":
        level = choice("class_code", ("КС-1","КС-2","КС-3"))
        values = {"КС-1":("low","0.8"),"КС-2":("normal","1.0"),"КС-3":("high","1.1")}
        if level and q.need("level","уровень low, normal или high") != values[level][0]:
            q.missing.append("Сверить соответствие класса и уровня ответственности")
        if q.flag("industrial_exception","применение примечания 2 для производственных объектов"):
            manual("Проверить опасность, техническую сложность и приложение А")
        geometry = [("building_m",250,"высота здания"),("span_m",100,"пролёт покрытия без промежуточных опор"),
                    ("rc_cantilever_m",20,"вылет железобетонной консоли"),("steel_cantilever_m",50,"вылет металлической консоли")]
        raised = []
        for field,threshold,label in geometry:
            size = q.num(field,label+", м") if field == "building_m" else nonnegative(field,label+", м, 0 при отсутствии")
            if size is not None and size > threshold:
                raised.append(field)
        if level:
            minimum = D("1.2" if raised else values[level][1])
            result["branch"] = "Примечание 1, "+", ".join(raised) if raised else "Таблица 2, "+level
            if raised and level != "КС-3":
                q.missing.append("Перепроверить класс при выходе за габариты примечания 1")
            test("gamma_n",q.num("gamma_n","коэффициент надёжности по ответственности"),"≥",minimum)
    else:
        raise ValueError("Нет алгоритма для выбранного пункта")
    # Unreported dimensions prevent a comparison without necessarily changing the applicable branch.
    facts = {"measurement","width_m","depth_m","length_m","guard_m","clear_m","leaf_m","delay_s",
             "curb_m","low_rail_m","high_rail_m","between_rails_m","drain_permille","long_permille",
             "cross_permille","side_permille","opening_mm","handrail","both_sides","aligned","even",
             "nonslip","continuous","load_kn_m","gamma_n","height_m","wall_m","joint_mm","friction","socket_count",
             "turn_width_m","turn_length_m","turn_diameter_m","glazing_m","projection_m","exit_widths_m"}
    result["branch_gaps"] = [v for v in q.missing if v.split(" — ",1)[0] not in facts]
    if checks and not q.missing:
        failed = [x for x in checks if not x["passed"]]
        result["state"] = "deviation" if failed else "within"
        # A specified nominal dimension is not automatically a prohibition on larger values.
        if any(c["op"] == "=" and c["field"].endswith("_m") and D(c["actual"]) > D(c["target"]) for c in failed):
            manual("Размер превышает указанное точное значение. Проверить допуски и трактовку размера")
    return result
