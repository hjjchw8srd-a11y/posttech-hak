# Модель данных

Время — ISO 8601 UTC с Z; локальные отчётные даты — timezone объекта (IANA). ID — UUID, seed UUIDv5. Все persistent records: id, version:int>=1, created_at, updated_at; архивируемые: archived_at:null|datetime. Числовые измерения и деньги передаются строкой Decimal, не binary float; counts/int, booleans — JSON native. Величины неотрицательны, scale измерений ≤6, тариф ≤6, деньги 2; validation extra=forbid. Все строки trim, имена 1–200, заметки ≤2000. Рубль — единственная валюта MVP.

| Сущность | Поля сверх общих и связи |
|---|---|
| roles | code: employee/manager/maintenance/regional_manager/admin; пять фиксированных security roles |
| users | display_name, role_code:employee/network_owner, active, branch_ids (одно назначенное ОПС у сотрудника), network_id (назначенная сеть у владельца); устаревшие роли в старом снимке допускаются для истории |
| regions | name, code уникальный, climate_zone (синтетическая категоризация, не официальная климатическая оценка) |
| settlements | region_id FK, name, code; unique(region_id,code); одинаковые названия допустимы |
| branch_types | code unique, name, active |
| networks | id UUID, name; явный справочник сетей, используемый при вычислении области владельца |
| branches | postal_code string из 6 цифр unique, network_id FK для ОПС сети, settlement_id FK, branch_type_id FK, address, area_m2>0, floors>=1, weekly_open_hours>0<=168, timezone, schedule: [{weekday:1..7,open:HH:mm,close:HH:mm}], responsible_user_ids[], heating_kind:central/gas/electric/other, photo_ids[]; область из settlement.region, не дублировать region_id |
| equipment | branch_id, name, equipment_type_id FK, serial_number nullable, installed_on nullable |
| equipment_types | code unique, name, active; редактируемый справочник |
| resource_types | code unique, name, unit:kwh/gcal/m3/custom, unit_label, analytic_kind:electricity/heat/water/gas/custom, active; unit после использования неизменен |
| meters | branch_id, resource_type_id, serial_number, multiplier>0, installed_at, retired_at nullable, initial_value>=0, replacement_of_id nullable, equipment_id nullable |
| meter_readings | meter_id, measured_at, value>=0, source:manual/import/seed, quality:actual/estimated; unique(meter_id,measured_at); corrections обновляют version с audit |
| tariffs | branch_id, resource_type_id, valid_from, valid_to nullable (exclusive), price_per_unit>=0, currency:RUB; интервалы одной пары не пересекаются |
| visitor_statistics | branch_id, month:YYYY-MM, visitors:int>=0; unique(branch_id,month) |
| maintenance_types | code unique,name,active,default_interval_days nullable >0 |
| contractors | name, contact_label nullable; только синтетические контакты |
| maintenance_tasks | branch_id, maintenance_type_id, title, assigned_user_id, contractor_id nullable, due_at, status:planned/in_progress/completed/cancelled, recurrence_days nullable, series_id nullable, occurrence_date; unique(series_id,occurrence_date) при recurrence |
| maintenance_logs | task_id, performed_at, author_user_id, note, outcome; append-only |
| custom_field_definitions | entity_type:branch/equipment/task, key уникальный в типе, label, value_type:text/number/date/boolean, required, active; type неизменен при наличии values |
| custom_field_values | definition_id, entity_id, value строго соответствующего типа; unique(definition_id,entity_id) |
| anomalies | derived, не отдельная mutable таблица: branch/resource/period, observed, expected, deviation_pct, method, source_revision, quality |
| recommendations | derived: anomaly_key, problem, hypothesis, action, potential_saving_rub, formula, assumptions, method_version; без недоказанных утверждений |
| notifications | recipient_id, task_id, occurrence_date, kind:due/overdue, read_at nullable; дедупликационный ключ в ARCHITECTURE |
| audit_logs | actor_id, action, entity_type, entity_id, before/after (без tokens), request_id, timestamp; append-only, администратор читает |
| sessions | token_hash unique,user_id,expires_at,revoked_at nullable; internal only |
| import_previews | owner_id, scope_revision, file_hash, normalized_rows, errors, expires_at, state:validated/committed, result nullable; internal only, TTL 30 минут |
| idempotency_records | principal_id,route,key,request_hash,response,expires_at; internal only, TTL 24 часа |
| media | branch_id,filename,mime,size,sha256; файл отдельно, metadata в snapshot |

roles не пользовательский справочник. Пользовательские поля не меняют схему security entities. Для required нового поля существующие записи помечаются неполными; блокируется только следующее сохранение соответствующей сущности без заполнения, не чтение сети. Поля мёртвых определений сохраняются в истории и не показываются в форме.

FK и unique проверяются под lock. Архивация справочников запрещает новые ссылки, но не чтение истории. Объект с действующим прибором/работой нельзя архивировать (409). Прибор retiring требует финальное показание; replacement — отдельный прибор с собственной базой. Physical DELETE только сессий/временных служебных данных по TTL; business DELETE API означает archive. Для logs запрет edit/delete; исправление новым событием.

Границы состояния: snapshot schema_version=1, revision>=0, seed_version, methodology_version, generated_at, is_demo=true, collections с массивами перечисленных persistent entities. derived anomalies/recommendations туда не сериализуются. JSON схемы HTTP определены в contracts/openapi.json, storage record расширяет DTO общими audit полями и internal-only сущностями выше.
