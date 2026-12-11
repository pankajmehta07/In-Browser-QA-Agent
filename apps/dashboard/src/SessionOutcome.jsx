import React from 'react';
import { AlertTriangle, CheckCircle2, FileText } from 'lucide-react';
import './session-outcome.css';

const titles = { drafts_ready: 'Drafts only', partial: 'Partially tested', tests_failed: 'Checks failed',
  checks_passed: 'Checks passed', blocked: 'Testing blocked', uncertain: 'Outcome uncertain', in_progress: 'Testing in progress' };
const reasons = { action_limit: 'Action budget exhausted', time_limit: 'Time budget exhausted',
  state_limit: 'State limit reached', page_limit: 'Page limit reached', depth_limit: 'Branch depth limit reached',
  proposal_cycle_limit: 'Planning cycle limit reached', no_next_action: 'No further supported action was proposed' };

export function SessionOutcome({ session }) {
  if (session.agentVersion === 4) return null;
  const report = session.outcome || (() => {
    const cases = session.cases || [], runs = cases.map(c => c.lastRun).filter(r => r?.steps?.length);
    const passed = runs.filter(r => r.status === 'passed').length, failed = runs.filter(r => r.status === 'failed').length;
    return { drafted: cases.length, executed: runs.length, passed, failed, blocked: 0, uncertain: 0,
      status: session.stopReason && session.stopReason !== 'proposal_complete' ? 'partial'
        : failed ? 'tests_failed' : !runs.length ? 'drafts_ready' : runs.length < cases.length ? 'partial' : 'checks_passed' };
  })();
  const revised = session.status === 'completed' && session.lastOperation === 'draft_refinement'
    && report.status === 'drafts_ready' && report.executed === 0;
  const Icon = report.status === 'checks_passed' ? CheckCircle2 : report.status === 'drafts_ready' ? FileText : AlertTriangle;
  return <section className="pa-outcome" data-outcome={report.status} aria-label="Testing outcome">
    <Icon size={19} aria-hidden="true" />
    <div><h3>{revised ? 'Draft updated' : titles[report.status] || 'Testing results'}</h3>
      <ul className="pa-outcome-counts">{['drafted', 'executed', 'passed', 'failed', 'blocked', 'uncertain'].map(key =>
        <li key={key}>{report[key] || 0} {key}</li>)}</ul>
      {report.stopReason && reasons[report.stopReason] && <p>{reasons[report.stopReason]}</p>}
      {report.experimental > 0 && <p>{report.experimental} experimental executions with unconfirmed expectations</p>}
      {revised && <p>{session.summary}</p>}
      <p className="pa-muted">Coverage remains partial.</p>
    </div>
  </section>;
}
