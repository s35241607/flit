import { describe, expect, it } from 'vitest'
import { typesInField } from '../dom'

const field = (matches: boolean) => ({ matches: () => matches }) as unknown as HTMLElement

describe('typesInField', () => {
  it('leaves number keys to the field they are typed in', () => {
    const composer = field(true)
    expect(typesInField(field(true), composer)).toBe(true) // the history search
    expect(typesInField(composer, composer)).toBe(false)
    expect(typesInField(field(false), composer)).toBe(false) // a button, the page
    expect(typesInField({} as EventTarget, composer)).toBe(false) // the window itself
    expect(typesInField(null, null)).toBe(false)
  })
})
