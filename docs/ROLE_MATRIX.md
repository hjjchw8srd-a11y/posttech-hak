# Роли и области доступа

Обозначения: R читать, W создавать/изменять/архивировать, C выполнять/закрывать. Любое право ограничено областью. employee — branch_ids; maintenance — region_ids; regional_manager — region_ids; manager/admin — вся сеть. Scope регионов раскрывается в branches по settlement.region_id. Нет произвольных комбинированных ролей и клиентского override. У employee ровно одно основное отделение, primary_branch_id = первый branch_ids для блока «Моё отделение».

| Операция | Сотрудник | Руководитель | Эксплуатация | Рег. менеджер | Администратор |
|---|---|---|---|---|---|
| Реестр, паспорт, фото, оборудование | R | RW | R | RW | RW |
| Приборы и тарифы | R | RW | RW | RW | RW |
| Показания, посещаемость, импорт | RW | RW | RW | RW | RW |
| Работы | R,C только назначенные | RW,C | RW,C | RW,C | RW,C |
| Журнал | R; append при C | R/append | R/append | R/append | R/append |
| Аналитика/аномалии/рекомендации | R | R | R | R | R |
| Рейтинги/CSV/XLSX | R | R | R | R | R |
| Справочники и определения полей | R | R | R | R | RW |
| Значения пользовательских полей | R | W в редактируемых объектах | W equipment/task | W в редактируемых объектах | RW |
| Пользователи, назначение scope, audit | только me | — | — | — | RW; audit R |
| Уведомления | только свои R/mark-read | свои | свои | свои | свои |

W показаний сотрудника не означает W тарифа, прибора или паспорта. Нельзя назначить пользователя/подрядчика вне доступной области; подрядчик справочник admin RW, остальным R. Фото и equipment W следуют паспорту, кроме maintenance W equipment. Редактирование справочника не даёт доступа к пользовательским ролям. Отдельное /me доступно всем authenticated.

На каждой операции: authenticate → role permission → determine scope → load scoped entity → validate references belong to same branch where needed → service. Для чужого ID/фото/импорта 404, для запрещённого класса действия 403; списки, counts, analytics, exports, notifications и ranks считаются только после scope filter. Не допускать total_count утечки сети. UUID знание не разрешение.

Россия в рейтинге = вся разрешённая пользователю демо-сеть, не вся реальная Почта России. Регион/город вне scope →404. UI показывает «Доступная сеть», размер группы и scope label; сотрудник одной ветви не получает сетевой рейтинг и видит «Недостаточно сопоставимых отделений». Публичных анонимных рейтингов нет. Изменение scope пользователя аннулирует его сессии и import previews. Self-demotion/удаление последнего активного admin запрещены 409.

GET /auth/demo-users публичен только локально в DEMO_MODE, возвращает id, display_name, role_code, scope_label без контактов; это не production login. Нельзя выдать себя за user_id через query/header. Для mutations Origin allowlist, все cookies HttpOnly, request body extra forbid, audit без session token. По 401 UI очищает cache и форму входа, автоматического refresh нет.
