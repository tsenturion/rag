# Основа web-интерфейса

Общие компоненты находятся в `frontend/src/shared/ui` и не знают о ролях, API,
инцидентах или заданиях. `features` связывает их с серверными данными, а `pages`
собирает экран. При получении референсов меняются токены и стили компонентов;
маршрутизация, права и HTTP-контракты сохраняют свои границы ответственности.

## Типографика и компоновка

`src/app/tokens.css` задаёт шрифты Segoe UI/system и Cascadia Code/Consolas,
шкалу отступов 4/8/12/16/20/24/32 px, основной размер текста 15 px,
небольшие подписи 13 px, заголовок страницы 24 px и высоту контролов 42 px.
Размер шрифта не зависит от ширины viewport. Радиус обычных контролов — 6 px.

Цвета имеют назначение: фон, поверхность, текст, вторичный текст, граница,
акцент, фокус, информация, успех, предупреждение и ошибка. Состояния сопровождаются
текстом или значком, а не только цветом. Светлое/тёмное оформление и системный
выбор используют одну семантическую схему. Ключ `support-theme` в localStorage
содержит только оформление; запрет storage не мешает пользоваться приложением.

`styles.css` содержит адаптивную компоновку и состояния контролов. Desktop использует
боковую навигацию с собственной прокруткой; на узком экране она становится верхней
полосой. Формы и фильтры перестраиваются в одну колонку. Секции не оформлены как
вложенные карточки. Таблицы, код и JSON прокручиваются внутри своей области.
`prefers-reduced-motion` отключает вращение индикаторов; forced colors сохраняет границы.

## Компоненты

| Файл в `src/shared/ui` | Контракт и назначение |
| --- | --- |
| `UiButton.vue` | Варианты primary/secondary/danger/quiet, busy/disabled, слоты icon/default. Для `icon-only` обязательно задаётся понятный `label`: это имя для скринридера и tooltip. По умолчанию `type=button`. |
| `UiField.vue` | Label, required, hint/error. Слот получает `describedBy` для связывания поля с подсказкой и ошибкой. |
| `UiTextField.vue` | `v-model` строки, input/textarea, native attributes, имя и ARIA; пароль можно показать отдельной кнопкой без изменения значения. |
| `UiSelect.vue` | `v-model` строки и options с value/label; используется нативный select с привычной клавиатурной навигацией. |
| `UiCheckbox.vue` | `v-model` boolean, подпись и подсказка; нативный checkbox переключается пробелом. |
| `UiTable.vue`, `table.ts` | Columns/rows/caption, стабильные ключи, cell-слоты и сортировка копии текущей страницы. Числа сравниваются численно, строки — русским collator. `aria-sort` сообщает направление; пустое/загружаемое состояние объявляется скринридеру. |
| `UiPanel.vue` | Независимая секция с заголовком и слотами default/actions/footer, без декоративной карточки. |
| `UiAlert.vue` | Сохраняемое сообщение info/success/warning/danger; ошибки объявляются как alert, остальные сообщения — status. |
| `UiBadge.vue` | Компактная текстовая метка состояния; цвет дополняет подпись. |
| `UiDialog.vue` | `v-model:open`, title/description, busy и слоты default/footer. Native dialog, начальный фокус, Escape/backdrop, возврат фокуса и общая блокировка scroll нескольких модальных окон. |
| `UiNotifications.vue` | Глобальная ограниченная очередь уведомлений с ручным закрытием и паузой таймера. Ошибка остаётся до закрытия. Уведомление не забирает фокус при появлении. |
| `UiRichText.vue` | text + format=markdown/plain, безопасная разметка, таблицы, подсветка кода, копирование и события copied/copy-error. |
| `UiRecordDetails.vue` | Общий read-only просмотр полей полученной записи: подписи, текст и ограниченная область JSON. Предметная карточка позже может использовать отдельную композицию. |

Пример формы:

```vue
<UiTextField
  v-model="description"
  label="Описание инцидента"
  multiline
  required
  :error="errors.description"
/>
<UiButton type="submit" variant="primary" :busy="saving">
  <template #icon><Save :size="18" /></template>
  Сохранить
</UiButton>
```

Пример диалога:

```vue
<UiDialog v-model:open="open" title="Подтверждение" :busy="saving">
  <p>Удалить выбранную запись?</p>
  <template #footer>
    <UiButton :disabled="saving" @click="open = false">Отмена</UiButton>
    <UiButton variant="danger" :busy="saving" @click="remove">Удалить</UiButton>
  </template>
</UiDialog>
```

## Вспомогательные файлы и интеграция

| Файл | Назначение |
| --- | --- |
| `src/shared/lib/appearance.ts` | Выбор и сохранение темы без хранения пользовательских данных. |
| `src/shared/lib/notifications.ts` | Не более четырёх сообщений, очистка таймеров, независимые причины паузы hover/focus/visibility. |
| `src/shared/lib/markdown.ts` | Marked, allowlist языков highlight.js, отключение входного HTML/картинок, безопасные ссылки и финальная очистка DOMPurify. |
| `src/shared/lib/browserDiagnostics.ts` | Ограничение повторов диагностического события до одного в минуту по категории/разделу; отправляются только эти поля. |
| `src/app/App.vue` | Выбор темы, уведомления, переход фокуса к заголовку и skip-link. |
| `src/app/main.ts` | Обработчики Vue/unhandled rejection и безопасная телеметрия для пользователей с разрешением. |
| `src/pages/LoginPage.vue` | Использует общие поля, button и alert; серверная проверка учётных данных остаётся в auth feature. |
| `src/features/resources/ResourceTable.vue` | Поиск/фильтр загруженной страницы, сортировка, просмотр полей в dialog, обновление и уведомление. |
| `src/pages/IntegrationsPage.vue` | Панель и структурированный просмотр уже полученных настроек интеграций. |

Содержимое ответов недоверенное. Только `markdown.ts` формирует HTML для `v-html`;
DOMPurify применяется после разбора Markdown. Raw HTML, изображения, iframe, формы
и исполняемые атрибуты не попадают в результат. Ссылки открываются с
`noopener noreferrer`. Кнопки копирования добавляются компонентом после очистки,
поэтому входной ответ не может подменить управляющие элементы. JSON и обычный текст
выводятся как текст. Изображения из ответов не создают скрытых сетевых запросов.

Ошибки интерфейса не отправляют произвольный текст/stack/поля записей на сервер.
Используется существующий endpoint телеметрии и срок хранения серверных логов до
30 дней. Для обычных кликов, сортировки или выбора оформления отдельные логи не создаются.

## Проверки и развитие

Целевые проверки новых компонентов из `frontend`:

```powershell
npm run typecheck
npx vitest run tests/ui-controls.test.ts tests/ui-dialog.test.ts tests/rich-text.test.ts tests/notifications.test.ts
npm run test:e2e -- --grep "каркас"
```

Тесты проверяют отношения label/ARIA, пароль/textarea/select/checkbox, сортировку без
мутации исходного массива, время жизни уведомлений, XSS и clipboard. Браузерные
сценарии выполняют реальный Tab/Enter/Escape, проверяют удержание/возврат фокуса,
светлую/тёмную компоновку и ширины 320/390/1280 px с длинным текстом и таблицами.
Здесь HTTP-ответы заданы фикстурами, чтобы проверить поведение клиента без оплаты API.

После получения референсов нужно согласовать значения токенов, плотность таблиц и
виды предметных страниц. Создание и редактирование инцидентов, чат и полный просмотр
запусков будут использовать эти компоненты и существующие серверные разрешения.

Документация: [Vue](https://vuejs.org/guide/components/props.html),
[Tailwind](https://tailwindcss.com/docs/theme),
[HTML dialog](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/dialog),
[формы](https://www.w3.org/WAI/tutorials/forms/),
[таблицы](https://www.w3.org/WAI/tutorials/tables/),
[Marked](https://marked.js.org/),
[DOMPurify](https://github.com/cure53/DOMPurify),
[highlight.js](https://highlightjs.readthedocs.io/en/latest/api.html).
