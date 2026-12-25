// Evidence for the Microsoft Office 365 Feed (v2) connector on a FortiSOAR box: its configuration and a use-case playbook run.
// Read-only: nothing is created, enabled or deleted. The record and the run below belong to the box the pictures come from:
// point them at your own.
// The run used a mock Microsoft service, not a real tenant.
//   make chapter T=../../ConnectorsV2/microsoft-office-365-feed/docubot/evidence CH=evidence      (from the docubot kit)
import { chapter, fortisoar, fortisoarPolicy, waitForAngular, type StepCtx } from 'docubot';
import * as h from './helpers';

const C = {
  label: 'Microsoft Office 365 Feed (v2)',
  major: 2,   // its version line: an older connector can have the same name
  config: 'Office 365 Feed Lab v2',
  runName: 'Office 365 feed - Incremental indicator pull',
  runPk: '720337',
  runExpect: 'Incremental indicator pull',
  outputSteps: ['Fetch Indicators', 'Route'],
};
const must = (ok: boolean, msg: string): void => { if (!ok) throw new Error(msg); };

async function configuration(ctx: StepCtx): Promise<void> {
  const soar = await ctx.open(fortisoar, 'soar');
  await soar.ui.contentHub.openConnector(C.label);
  await soar.ui.contentHub.openConnectorTab('Configurations');
  must(await soar.ui.contentHub.selectConfig(C.config), `${C.label} has no configuration named ${C.config}`);
  await soar.shot('o365-feed-01-configuration', { expect: 'Configurations' });
}

async function ingestion(ctx: StepCtx): Promise<void> {
  const soar = await ctx.open(fortisoar, 'soar');
  await soar.raw('Data Ingestion: no driver method opens a connector row', async (page) => {
    await page.goto(`${soar.base()}/data-ingestion`, { waitUntil: 'domcontentloaded', timeout: 60_000 });
    const panel = page.locator('.ingestion-panel').filter({ has: page.locator('a.accordion-toggle').filter({ hasText: C.label }).filter({ hasText: new RegExp(`Connector Version ${C.major}\\.`) }) }).last();
    await panel.waitFor({ state: 'visible', timeout: 120_000 });
    await panel.locator('a.accordion-toggle').first().click();
    // The row opens on "Please wait": its configurations and their schedules follow.
    await panel.locator('.panel-collapse').getByText(C.config, { exact: true }).first().waitFor({ state: 'visible', timeout: 60_000 });
    await panel.scrollIntoViewIfNeeded();
    await waitForAngular(page);
  });
  await soar.shot('o365-feed-02-ingestion', { expect: C.config });
}

/** The use-case run open in the playbook logs, finished without an error. */
async function openRun(ctx: StepCtx) {
  const soar = await ctx.open(fortisoar, 'soar');
  await soar.raw('a full page load, so nothing covers the logs panel', (page) => h.freshApp(page));
  await soar.ui.executionLog.openExecutionLogs();
  const run = await soar.raw('open one archived run by its number', (page) => h.showRun(page, C.runPk, C.runName));
  must(run.name.includes(C.runExpect) && /^FINISHED/i.test(run.status) && !/error/i.test(run.status), `the run is "${run.name}", ${run.status}`);
  return soar;
}

async function usecaseRun(ctx: StepCtx): Promise<void> {
  const soar = await openRun(ctx);
  await soar.shot('o365-feed-04-usecase-run', { expect: C.runExpect });
}

/** The first of the listed steps with an output the picture check allows. */
async function stepOutput(ctx: StepCtx): Promise<void> {
  const soar = await openRun(ctx);
  const why: string[] = [];
  for (const step of C.outputSteps) {
    try {
      await soar.ui.executionLog.openExecutionLogStep(step);
      await soar.ui.executionLog.stepTab('OUTPUT');
      must(!/^(|null|undefined|\{\})$/.test((await soar.ui.executionLog.jsonText()).trim()), 'no output');
      await soar.shot('o365-feed-05-step-output', { expect: step });
      return;
    } catch (e) { why.push(`${step}: ${(e as Error).message.split('\n')[0]}`); }
  }
  throw new Error(`no step output could be pictured (${why.join('; ')})`);
}

export default chapter('evidence', {
  devices: ['soar'],
  policy: fortisoarPolicy,
  stepTimeoutMs: 720_000,
  steps: {
    'ev01-01-configuration': (ctx) => configuration(ctx),
    'ev01-02-ingestion': (ctx) => ingestion(ctx),
    'ev01-04-usecase-run': (ctx) => usecaseRun(ctx),
    'ev01-05-step-output': (ctx) => stepOutput(ctx),
  },
});
