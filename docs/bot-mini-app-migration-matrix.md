# Bot → Mini App migration matrix

| Сценарий | Целевой интерфейс | Bot fallback | Cutover |
|---|---|---|---|
| Афиша и карточка события | Mini App | ссылка/кнопка | под `MINI_APP_ENABLED` |
| План и напоминания | Mini App + bot delivery | нет отдельного callback | сразу после пилота |
| Клубы, курсы, возможности | Mini App knowledge | старые callbacks пока flag off | удалить после метрик использования |
| Чекин участника | Mini App scanner | ручной чекин организатором | сразу |
| QR и live attendance | Mini App admin | нет | сразу |
| События, кампании, заявки | Mini App admin | нет | сразу |
| Контент и рассылки | Mini App admin | старый broadcast flow временно | после двух успешных рассылок |
| Профиль | Mini App, bot fallback | старый FSM | поздний cutover |
| Коворкинг | bot | полностью остаётся | вне текущего scope |

Старые callbacks не удаляются до подтверждения по логам, что flag включён,
Mini App стабилен и есть проверенный rollback. Новые обработчики не дублируют
правила events/attendance/points: они работают через общий доменный слой и БД.

