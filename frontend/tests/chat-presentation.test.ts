import { describe, expect, it } from 'vitest'
import {
  externalSourceUrl,
  formatChatDate,
  formatDuration,
  reviewStatusLabel,
} from '../src/features/chat/presentation'

describe('представление чата', () => {
  it('разрешает только внешние HTTP(S)-источники без учётных данных', () => {
    expect(externalSourceUrl('https://example.org/docs?q=1')).toBe('https://example.org/docs?q=1')
    expect(externalSourceUrl('http://example.org')).toBe('http://example.org/')
    expect(externalSourceUrl('https://user:secret@example.org')).toBeNull()
    expect(externalSourceUrl('file:///C:/private.txt')).toBeNull()
    expect(externalSourceUrl('C:\\private.txt')).toBeNull()
    expect(externalSourceUrl('javascript:alert(1)')).toBeNull()
  })

  it('устойчиво форматирует длительность и дату', () => {
    expect(formatDuration(950)).toBe('950 мс')
    expect(formatDuration(1250)).toBe('1,3 с')
    expect(formatDuration(-1)).toBe('—')
    expect(formatChatDate('not-a-date')).toBe('Время не указано')
  })

  it('переводит известные статусы проверки и сохраняет неизвестные', () => {
    expect(reviewStatusLabel('pending')).toBe('Ожидает проверки')
    expect(reviewStatusLabel('custom')).toBe('custom')
  })
})
