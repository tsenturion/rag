import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import UiTextField from '../src/shared/ui/UiTextField.vue'
import UiSelect from '../src/shared/ui/UiSelect.vue'
import UiCheckbox from '../src/shared/ui/UiCheckbox.vue'
import UiTable from '../src/shared/ui/UiTable.vue'

describe('общие поля', () => {
  it('связывает имя, подсказку и ошибку; раскрытие пароля не меняет значение', async () => {
    const field = mount(UiTextField, {
      props: {
        id: 'password',
        label: 'Пароль',
        type: 'password',
        modelValue: 'secret',
        error: 'Ошибка',
        hint: 'Подсказка',
      },
    })
    const input = field.get('input')
    expect(field.get('label').attributes('for')).toBe(input.attributes('id'))
    expect(input.attributes('aria-describedby')).toBe('password-hint password-error')
    expect(input.attributes('aria-invalid')).toBe('true')
    await field.get('[aria-label="Показать пароль"]').trigger('click')
    expect(input.attributes('type')).toBe('text')
    expect(input.element.value).toBe('secret')
    expect(field.emitted('update:modelValue')).toBeUndefined()
    await input.setValue('new-value')
    expect(field.emitted('update:modelValue')?.[0]).toEqual(['new-value'])
  })

  it('прокидывает нативные атрибуты textarea/select/checkbox к управляемому полю', async () => {
    const text = mount(UiTextField, {
      props: { label: 'Комментарий', multiline: true },
      attrs: { maxlength: 128, name: 'comment' },
    })
    expect(text.get('textarea').attributes('maxlength')).toBe('128')
    const select = mount(UiSelect, {
      props: {
        label: 'Выбор',
        options: [
          { value: 'a', label: 'Первый' },
          { value: 'b', label: 'Второй' },
        ],
      },
    })
    await select.get('select').setValue('b')
    expect(select.emitted('update:modelValue')?.[0]).toEqual(['b'])
    const checkbox = mount(UiCheckbox, { props: { label: 'Согласие', hint: 'Подсказка' } })
    await checkbox.get('input').setValue(true)
    expect(checkbox.emitted('update:modelValue')?.[0]).toEqual([true])
    expect(checkbox.get('input').attributes('aria-describedby')).toBe(
      checkbox.get('p').attributes('id'),
    )
  })
})

describe('таблица', () => {
  it('сортирует числа, объявляет направление и не изменяет серверные данные', async () => {
    const rows = [
      { id: 'first', count: 10 },
      { id: 'second', count: 2 },
    ]
    const table = mount(UiTable, {
      props: {
        columns: [{ key: 'count', label: 'Число', sortable: true, numeric: true }],
        rows,
        caption: 'Результаты',
      },
    })
    const sort = table.get('button')
    await sort.trigger('click')
    expect(table.findAll('tbody td').map((item) => item.text())).toEqual(['2', '10'])
    expect(table.get('th').attributes('aria-sort')).toBe('ascending')
    await sort.trigger('click')
    expect(table.findAll('tbody td').map((item) => item.text())).toEqual(['10', '2'])
    expect(table.get('th').attributes('aria-sort')).toBe('descending')
    expect(rows.map((item) => item.id)).toEqual(['first', 'second'])
    expect(table.get('[role="region"]').attributes('tabindex')).toBe('0')
  })
})
