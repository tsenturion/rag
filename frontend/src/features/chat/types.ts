import type { components } from '../../shared/api/schema'

export type ConversationSummary = components['schemas']['ConversationSummary']
export type ConversationPage = components['schemas']['ConversationPage']
export type ConversationDetail = components['schemas']['ConversationDetail']
export type ChatMessage = components['schemas']['ChatMessage']
export type ConversationReviewStatus = components['schemas']['ConversationReviewStatus']
export type ChatResponse = components['schemas']['ChatResponse']
export type ChatPhase =
  'idle' | 'sending' | 'started' | 'stopped' | 'unknown' | 'completed' | 'failed'
