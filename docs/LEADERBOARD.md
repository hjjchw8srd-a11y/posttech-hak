# Методология рейтингов v2

Рейтинг — объяснимый список сопоставимой группы, а не общий балл по стране. На всех трёх уровнях одинаковый порядок: permission scope → geography → cohort → period/resource/metric eligibility → sort → rank → direction → pagination. Россия = только доступная демо-сеть, регион — region_id, населённый пункт — settlement_id с проверкой region_id. Уровень city требует оба ID; region требует region_id. Неверная связь →422, недоступная география →404. Другие геофильтры country запрещены, UI сбрасывает их.

## Сопоставимая группа
cohort_key=(branch_type_id,climate_zone,heating_kind,weekly_open_hours,area_band). area_band: (0,100),[100,250),[250,500),[500,+inf). Климатический признак в seed синтетический. Это консервативные ограничения вместо недоказанной поправки; отсутствие фактора исключает объект, не присваивает средний. Все запросы требуют cohort_branch_id доступного объекта, из него выводится ключ. При смене geography чужой cohort_branch_id не подменяет scope, а только задаёт признаки. UI явно показывает ключ и число объектов. Разница тарифов не влияет на resource intensity.

Weekly hours и тип фиксируются в группе; сезонность учтена одинаковым календарным месяцем и климатической категорией; различия посещаемости: для воды используется visitors, для электроэнергии выводится visitors/м² как контекст, не притворяться полной нормализацией. Продукт не заявляет универсальную сравнимость разных групп. Для heat/gas heating_kind обязателен. Нет нормализованного сводного индекса и сумм физических единиц.

| metric | resource analytic_kind | Значение | Направление лидеров |
|---|---|---|---|
| intensity_area | electricity/heat/gas/custom | Q/area | по возрастанию |
| intensity_visitors | water | Q/visitors | по возрастанию |
| reduction_pct | каждый standard | 100×(Q_same_month_prev_year−Q)/Q_same_month_prev_year | по убыванию |
| deviation_pct | каждый standard | из CALCULATIONS | по возрастанию |

resource_id обязателен. Неподходящая пара →422 METRIC_RESOURCE_MISMATCH. reduction_pct разрешён только для того же месяца прошлого года, той же длительности/режима/типа/площади/посещаемости (последняя ±10%, positive), иначе insufficient. У seed 12 месяцев, поэтому первая демонстрация этой метрики честно insufficient. Не подменять сравнением с прошлым месяцем.

Пользовательские ресурсы, включая твёрдое топливо, сравниваются только по фактическому Q/area в собственных единицах, внутри той же сопоставимой группы и одного resource_id. Для них не включаются прогноз нормы, аномалии, deviation_pct и reduction_pct. Минимальный размер группы, полнота показаний, запрет расчётных значений и ограничения доступа сохраняются. Недостаток данных возвращается как insufficient, а не как ошибка выбора ресурса. Интерфейс предлагает только допустимые для выбранного ресурса метрики и нормализует устаревшую метрику из URL до запроса и экспорта.

## Eligibility и стабильность
Месяц закрыт по локальному времени всех branch; future/current →422 PERIOD_NOT_CLOSED. Требуются full actual boundary readings всех meters ресурса; площадь>0; visitors>0 для water; не estimated. Missing → excluded со specific reason. eligible_count<5 → status=insufficient, ranks не назначать, показывать причины и список excluded без хороших мест. Для deviation нужно ≥5 OTHER peers на каждый target (поэтому минимум6). Не использовать отсутствие показаний как нулевое потребление.

Сортировать по точному Decimal, не округлённому UI. Места последовательные: 1,2,3,4 без пропусков и дубликатов. При равенстве точных результатов порядок стабильно определяется postal_code,id; это порядок представления, а не доказательство различий эффективности. Отображаемый score до6 знаков, tooltip full value, чтобы разные ranks с похожим display не вводили в заблуждение. ТОП-10 = первые10 строк, ties на границе не увеличивают размер; full ranking содержит остальных. direction=attention разворачивает metric sort, но rank остаётся местом эффективности, label «наибольшее отклонение/потребление», не «лидер». reduction отрицательное значение означает рост.

previous_rank и delta_rank предоставляются только для прошлого сопоставимого месяца (тот же месяц предыдущего года), той же scope/geography/cohort и EXACT eligible ID set. Иначе null, reason=not_comparable_history. delta=previous_rank−rank. Нет движения на основе изменения размера группы. my_branch определяется primary_branch_id; вне группы — my_entry=null + reason; если вне TOP10, отдельная строка my_entry. Специальных привилегий для моего объекта нет.

Response содержит methodology_version, source_revision, is_demo, scope_label, cohort_label, eligible_count, excluded_count, status, rows, excluded_reasons, my_entry. Полный рейтинг пагинирован; export использует тот же сервис и snapshot, одинаковые permissions/filters/scores. Переход в карточку только can_open=true (backend scope); методы API всё равно проверяют доступ.
