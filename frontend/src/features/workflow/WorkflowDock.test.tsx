import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import type { RecordWorkflow } from '@/types/record'
import type { WorkflowSchema } from '@/types/schema'
import { WorkflowDock } from './WorkflowDock'

const REQUEST = { name: 'request', label: 'Request approval', from: ['draft'], to: 'requested', hint: 'This goes to a Manager.' }
const REJECT = { name: 'reject', label: 'Reject', from: ['requested'], to: 'rejected' }

const workflow: WorkflowSchema = {
  field: 'state',
  states: [
    { value: 'draft', label: 'Draft', tone: 'neutral' },
    { value: 'requested', label: 'Requested', tone: 'warning' },
    { value: 'approved', label: 'Approved', tone: 'positive' },
    { value: 'rejected', label: 'Rejected', tone: 'danger', after: 'requested' },
  ],
  path: ['draft', 'requested', 'approved'],
  locked: ['requested', 'approved', 'rejected'],
  transitions: [REQUEST, REJECT],
}

const status = (overrides: Partial<RecordWorkflow>): RecordWorkflow => ({
  available: [],
  locked: false,
  locked_reason: null,
  waiting: null,
  ...overrides,
})

const render = (state: string, s: RecordWorkflow | undefined, dirty = false) =>
  renderToStaticMarkup(
    <WorkflowDock workflow={workflow} state={state} status={s} verboseName="adjustment" storageKey="workflow-dock.test" dirty={dirty} />,
  )

const buttons = (html: string) => [...html.matchAll(/<button[^>]*>([^<]*)<\/button>/g)].map((m) => m[1]).filter(Boolean)

describe('WorkflowDock', () => {
  it('names the step, its place on the path and the next action', () => {
    const html = render('draft', status({ available: ['request'] }))
    expect(html).toContain('Draft')
    expect(html).toContain('Step 1 of 3')
    expect(html).toContain('Ready to request approval.')
    expect(buttons(html)).toContain('Request approval')
  })

  it('offers nothing to press while there are unsaved edits, and says why', () => {
    const html = render('draft', status({ available: ['request'] }), true)
    expect(html).toContain('Save your changes before you request approval.')
    expect(buttons(html)).not.toContain('Request approval')
  })

  it('says whose step it is instead of showing a disabled button', () => {
    const html = render('requested', status({ waiting: 'Waiting for a Manager to approve or reject this adjustment.' }))
    expect(html).toContain('Waiting for a Manager')
    expect(buttons(html)).not.toContain('Reject')
  })

  it('shows where an exit left the path', () => {
    const html = render('rejected', status({}))
    expect(html).toContain('Rejected')
    expect(html).toContain('Left after Requested')
  })

  it('is collapsed to the header and the next step until opened', () => {
    expect(render('draft', status({ available: ['request'] }))).not.toContain('aria-label="Progress"')
  })

  it('tells a new record where it starts and what comes after, with no buttons, as the bar did', () => {
    const html = render('draft', undefined)
    expect(buttons(html)).toEqual([])
    expect(html).toContain('Step 1 of 3')
    expect(html).toContain('Saved as a draft first.')
    expect(html).toContain('Then: Request approval. This goes to a Manager.')
  })

  it('the row layout is the same card with the same words and buttons, in a frame that measures itself', () => {
    const html = renderToStaticMarkup(
      <WorkflowDock
        workflow={workflow}
        state="draft"
        status={status({ available: ['request'] })}
        verboseName="adjustment"
        storageKey="workflow-dock.test"
        layout="row"
      />,
    )
    expect(html).toContain('workflow-dock-frame')
    expect(html).toContain('workflow-dock--row')
    expect(buttons(html)).toContain('Request approval')
    expect(html).toContain('Ready to request approval.')
  })

  it('the line layout (editing) names the stage and what the next step means, with no buttons', () => {
    const html = renderToStaticMarkup(
      <WorkflowDock
        workflow={workflow}
        state="draft"
        status={status({ available: ['request'] })}
        verboseName="adjustment"
        storageKey="workflow-dock.test"
        layout="line"
      />,
    )
    expect(html).not.toContain('<button')
    expect(html).toContain('Draft')
    expect(html).toContain('Step 1 of 3')
    expect(html).toContain('This goes to a Manager.')
  })
})
