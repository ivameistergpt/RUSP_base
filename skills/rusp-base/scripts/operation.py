"""Scheduling aid. The standard's recommendation is independent of the SP comparison."""
from datetime import date
from project_date import parsed_date


GROUNDS = {
    "service_expiry": "истёк расчётный срок службы или срок безопасной эксплуатации",
    "major_works": "разрабатывается проект реконструкции или капремонта",
    "safety_defects": "выявлены влияющие на безопасность повреждения, дефекты или деформации",
    "collapse_threat": "есть угроза разрушения после пожара, аварии или стихийного бедствия",
    "impact_zone": "есть влияние стройки, реконструкции или природно-техногенных воздействий",
    "owner_request": "обследование инициировал собственник",
    "continued_use_decision": "решается вопрос о дальнейшей эксплуатации или демонтаже",
    "demolition_design": "разрабатывается проект сноса или демонтажа",
    "change_of_use": "изменяется назначение здания",
    "supervision_order": "есть предписание органа государственного строительного надзора",
}


def periodic(q,result,test,manual,choice):
    cycle=choice("cycle",("initial","subsequent"))
    q.need("conditions_basis","источник данных о среде, событиях и документах эксплуатации")
    if q.flag("reconstruction_or_influence","подготовка к реконструкции или зона влияния стройки"):
        manual("Срок и состав обследования назначить с учётом СП 22.13330")
    grounds=q.data.get("grounds_4_3")
    reasons=[]
    for field,label in GROUNDS.items():
        value=grounds.get(field) if isinstance(grounds,dict) else None
        if type(value) is not bool:
            q.missing.append("grounds_4_3."+field+" — "+label)
        elif value:
            reasons.append(label)
    if reasons:
        result["grounds"]=reasons
        manual("ГОСТ 31937, п. 4.3. Проверить обследование вне планового цикла. Основания — "+", ".join(reasons))
    if q.flag("override","особые сроки в документах эксплуатации или продление по установленной процедуре"):
        manual("Уточнить специальные сроки и мероприятия по примечаниям к п. 4.2")
    on=parsed_date(q.data.get("on"))
    start=parsed_date(q.need("commissioned_on","дата ввода в эксплуатацию",parsed_date))
    anchor=start
    years=recommended=2
    if cycle=="subsequent":
        anchor=parsed_date(q.need("last_survey_on","дата предыдущего обследования",parsed_date))
        if q.flag("prior_report_override","есть особый срок в предыдущем заключении"):
            manual("Проверить срок в предыдущем заключении и основание его изменения")
        high=q.flag("high_responsibility","повышенный уровень ответственности")
        hygiene=q.flag("high_hygiene","повышенные санитарно-гигиенические требования")
        adverse=q.flag("adverse","агрессивная среда, вибрация, влажность или другие неблагоприятные факторы кроме сейсмичности")
        seismic=q.need("seismicity","сейсмичность района в баллах по исходным данным",
                       lambda x:type(x) is int and 1<=x<=12)
        adverse=adverse or seismic is not None and seismic>=7
        recommended=5 if adverse else 10
        years=5 if high or hygiene or adverse else 10
    elif cycle=="initial" and q.data.get("last_survey_on") is not None:
        q.missing.append("Для первого обследования указана дата предыдущего. Уточнить цикл")
    if start and on and anchor and not start<=anchor<=on:
        q.missing.append("Проверить хронологию ввода, предыдущего обследования и даты оценки")
    if q.missing or not on:
        return
    base=date.fromisoformat(anchor)
    try:
        until=base.replace(year=base.year+years).isoformat()
        advice=base.replace(year=base.year+recommended).isoformat()
    except ValueError:
        manual("Дата 29 февраля. Проверить исчисление последнего дня срока вручную")
        return
    result.update(anchor=anchor,interval_years=years,due_on=until,recommended_on=advice,
                  recommendation_years=recommended,
                  branch=f"От {anchor} по СП 255 ориентир {until}. ГОСТ 31937, п. 4.2 рекомендует {advice}. "
                         "Сравнение на дату оценки предполагает отсутствие более позднего обследования.")
    test("on",on,"≤",until)
