import type { Plan, PlanReason, PlanRow } from '../types/plan'

/*
 * Reasons a plugin gave for a plan row (plugin_system.set_plan_reasons()). Predbat appends them after its own, marked
 * plugin, so the first reason is still Predbat's.
 */
export function getPluginReasons(row: PlanRow): PlanReason[] {
  return row.reasons?.filter((reason) => reason.plugin) ?? []
}

/*
 * The plugin reasons of rows as text, one sentence each, in order and without repeats: a plugin's reason usually
 * covers several rows.
 */
export function getPluginReasonText(plan: Plan, rows: PlanRow[]): string {
  const texts: string[] = []

  for (const row of rows) {
    for (const reason of getPluginReasons(row)) {
      const template = plan.reason_templates?.[reason.code]
      const text = template
        ? template.replace(/\{(\w+)\}/g, (_match, key: string) => {
            const value = reason.params?.[key]

            return value !== undefined && value !== null ? String(value) : `{${key}}`
          })
        : reason.code.replaceAll('_', ' ')

      if (!texts.includes(text)) {
        texts.push(text)
      }
    }
  }

  return texts.join(' ')
}
