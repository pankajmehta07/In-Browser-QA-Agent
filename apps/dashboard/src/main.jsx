import React, { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { AiComposer, ScanConclusion, SavedScans } from "./AiComposer.jsx";
import { runJob } from "./jobClient.js";
import { ScheduleControls } from "./ScheduleControls.jsx";
import { usePagedCollection } from './usePagedCollection.js';
import { CollectionPager } from './CollectionPager.jsx';
import {
  Activity,
  AlertCircle,
  Archive,
  ArrowUpRight,
  BookOpenCheck,
  Check,
  CheckCircle2,
  ChevronRight,
  CircleDollarSign,
  Clock3,
  Code2,
  ExternalLink,
  FileSearch,
  FileSpreadsheet,
  FlaskConical,
  Globe2,
  History,
  LayoutDashboard,
  LoaderCircle,
  LockKeyhole,
  Menu,
  MessagesSquare,
  Moon,
  Pencil,
  PanelLeftClose,
  PanelLeftOpen,
  Play,
  Plus,
  RefreshCw,
  Save,
  Search,
  ShieldCheck,
  Sparkles,
  Sun,
  Trash2,
  WandSparkles,
  X,
  XCircle,
} from "lucide-react";
import { API_BASE_URL, apiRequest, jsonRequest } from "./api.js";
import "./styles.css";
import "./workspace-theme.css";
import "./workspace-polish.css";

const DEMO_TARGET_URL = "http://127.0.0.1:5173/";

function parseWebsiteUrl(value) {
  try {
    const url = new URL(value.trim());
    if (!["http:", "https:"].includes(url.protocol) || !url.hostname || url.username || url.password) return null;
    return url.toString();
  } catch {
    return null;
  }
}

function isDemoWebsite(value) {
  const url = parseWebsiteUrl(value);
  if (!url) return false;
  const parsed = new URL(url);
  return ["localhost", "127.0.0.1"].includes(parsed.hostname) && parsed.port === "5173";
}

function websiteLabel(value) {
  const url = parseWebsiteUrl(value);
  return url ? new URL(url).host : "Demo website";
}

const defaultInstruction = `Go to Login.
Type user@example.com into Email.
Type password123 into Password.
Click Login.
Check that Dashboard is visible.
Go to QA Playground.
Clear Scenario Name.
Type Checkout regression into Scenario Name.
Select Critical from Priority.
Check Requires approval.
Check that Requires approval is checked.
Type Validate the checkout flow into Test Notes.
Press End in Test Notes.
Hover over Hover target.
Wait for Hover detected.
Double click Increment counter.
Check that Counter value has text 2.
Check that Archive scenario is disabled.`;

const grammarExamples = [
  "Go to Users", "Type Maya Chen into Name", "Clear Search users",
  "Click Add User", "Double click Increment counter",
  "Select Critical from Priority", "Set Progress (%) to 20", "Check Requires approval",
  "Uncheck Weekly digest", "Press Enter in Search users", "Press Escape",
  "Hover over Hover target", "Wait for Hover detected",
  "Check that Dashboard is visible", "Check that Add User is hidden",
  "Check that Email contains user@example.com",
  "Check that page title contains Example Domain",
  "Check that Counter value has text 2",
  "Check that Job Title equals QA Lead",
  "Check that Save Profile is enabled",
  "Check that Archive scenario is disabled",
  "Check that Weekly digest is checked",
  "Check that Weekly digest is unchecked",
  "Check that every form field has an accessible label",
];

const views = [
  { id: "runner", label: "Test Runner", icon: FlaskConical },
  { id: "analysis", label: "Site Analysis", icon: ShieldCheck },
  { id: "agent", label: "Page Agent", icon: MessagesSquare },
  { id: "tests", label: "Test Library", icon: BookOpenCheck },
  { id: "history", label: "Run History", icon: History },
];

function formatConfidence(value) {
  return typeof value === "number" ? `${Math.round(value * 100)}%` : "n/a";
}

function formatCost(value) {
  return typeof value === "number" ? `$${value.toFixed(4)}` : "$0.0000";
}

function formatDuration(value) {
  if (!value) return "0 ms";
  return value >= 1000 ? `${(value / 1000).toFixed(1)} s` : `${value} ms`;
}

function extractTargetFromSelector(selector) {
  if (!selector) return null;
  const match = selector.match(/name="([^"]+)"/);
  return match ? match[1] : selector;
}

function getApprovalKey(step) {
  return `${step.name}-${step.oldSelector}-${step.newSelector}`;
}

const LazyPageAgent = lazy(() => import('./PageAgent.jsx').then(module => ({ default: module.PageAgent })));

function PageAgent(props) {
  return <Suspense fallback={<p role="status">Loading Page Agent...</p>}><LazyPageAgent {...props} /></Suspense>;
}

export default function App() {
  const [activeView, setActiveView] = useState("runner");
  const [agentSessionId, setAgentSessionId] = useState(null);
  const [adaptiveLaunch, setAdaptiveLaunch] = useState(null);
  const [theme, setTheme] = useState(() => window.localStorage.getItem("browserqa-theme") === "light" ? "light" : "dark");
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [compactSidebar, setCompactSidebar] = useState(() => window.localStorage.getItem("browserqa-compact-sidebar") === "true");
  const [workspaceSearch, setWorkspaceSearch] = useState("");
  const [instruction, setInstruction] = useState(defaultInstruction);
  const [variant, setVariant] = useState("original");
  const [reruns, setReruns] = useState(1);
  const [testName, setTestName] = useState("Expanded QA playground workflow");
  const [requirementId, setRequirementId] = useState("");
  const [visualCheck, setVisualCheck] = useState(false);
  const [draftNotice, setDraftNotice] = useState(false);
  const [editingTestId, setEditingTestId] = useState(null);
  const [isSavingTest, setIsSavingTest] = useState(false);
  const [activeJob, setActiveJob] = useState(null);
  const [variables, setVariables] = useState({});
  const [maxPages, setMaxPages] = useState(25);
  const [targetUrl, setTargetUrl] = useState(DEMO_TARGET_URL);
  const [useSavedSession, setUseSavedSession] = useState(false);
  const [savedSessionStatus, setSavedSessionStatus] = useState("checking");
  const [sessionRefresh, setSessionRefresh] = useState(0);
  const [result, setResult] = useState(null);
  const [runMetrics, setRunMetrics] = useState(null);
  const [editingDefinition, setEditingDefinition] = useState(null);
  const [selectedRun, setSelectedRun] = useState(null);
  const [selectedTestIds, setSelectedTestIds] = useState([]);
  const [approvalDecisions, setApprovalDecisions] = useState({});
  const [isRunning, setIsRunning] = useState(false);
  const [isLoadingData, setIsLoadingData] = useState(true);
  const [serviceStatus, setServiceStatus] = useState("checking");
  const [testSearch, setTestSearch] = useState("");
  const [runFilter, setRunFilter] = useState("all");
  const [testCategory, setTestCategory] = useState('all');
  const testsPage = usePagedCollection('/tests', { search: testSearch, category: testCategory });
  const runsPage = usePagedCollection('/runs', { status: runFilter });
  const tests = testsPage.items, runs = runsPage.items;
  const [pendingDelete, setPendingDelete] = useState(null);
  const [pendingBulkDelete, setPendingBulkDelete] = useState(null);
  const [isDeletingTests, setIsDeletingTests] = useState(false);
  const [toast, setToast] = useState(null);
  const [analysis, setAnalysis] = useState(null);
  const [analysisMode, setAnalysisMode] = useState("passive");
  const [externalScope, setExternalScope] = useState({ authorized: false, form: true, button: false, buttonName: "", expectedText: "", sql: false, sqlUrl: "", sqlParameter: "" });
  const [pendingExternalApproval, setPendingExternalApproval] = useState(false);
  useEffect(() => {
    setAnalysisMode("passive");
    setExternalScope({ authorized: false, form: true, button: false, buttonName: "", expectedText: "", sql: false, sqlUrl: "", sqlParameter: "" });
    setPendingExternalApproval(false);
  }, [targetUrl]);
  const [isAnalyzing, setIsAnalyzing] = useState(false);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    window.localStorage.setItem("browserqa-theme", theme);
  }, [theme]);

  useEffect(() => {
    window.localStorage.setItem("browserqa-compact-sidebar", String(compactSidebar));
  }, [compactSidebar]);

  useEffect(() => {
    initialize();
  }, []);

  useEffect(() => {
    function refreshVisibleMetrics() {
      if (document.visibilityState === "visible") {
        loadRunMetrics();
        loadTests();
      }
    }
    window.addEventListener("focus", refreshVisibleMetrics);
    document.addEventListener("visibilitychange", refreshVisibleMetrics);
    return () => {
      window.removeEventListener("focus", refreshVisibleMetrics);
      document.removeEventListener("visibilitychange", refreshVisibleMetrics);
    };
  }, []);

  useEffect(() => {
    const websiteUrl = parseWebsiteUrl(targetUrl);
    if (!websiteUrl) {
      setSavedSessionStatus("missing");
      setUseSavedSession(false);
      return;
    }

    let cancelled = false;
    setSavedSessionStatus("checking");
    const timer = window.setTimeout(async () => {
      try {
        const session = await apiRequest(`/auth-session?targetUrl=${encodeURIComponent(websiteUrl)}`);
        if (!cancelled) {
          setSavedSessionStatus(session.available ? "ready" : "missing");
          if (!session.available) setUseSavedSession(false);
        }
      } catch {
        if (!cancelled) setSavedSessionStatus("missing");
      }
    }, 250);

    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [targetUrl, sessionRefresh]);

  useEffect(() => {
    function handleShortcut(event) {
      if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
        event.preventDefault();
        if (!isRunning && activeView === "runner") runInstruction();
      }
    }

    window.addEventListener("keydown", handleShortcut);
    return () => window.removeEventListener("keydown", handleShortcut);
  });

  async function initialize() {
    setIsLoadingData(true);
    await Promise.all([checkService(), loadRuns(), loadRunMetrics(), loadTests()]);
    setIsLoadingData(false);
  }

  function notify(message, tone = "success") {
    setToast({ message, tone });
    window.setTimeout(() => setToast(null), 3000);
  }

  async function checkService() {
    try {
      await apiRequest("/health");
      setServiceStatus("online");
    } catch {
      setServiceStatus("offline");
    }
  }

  async function loadRuns() {
    try {
      await runsPage.reload();
    } catch (error) {
      setServiceStatus("offline");
      notify(error.message, "error");
    }
  }

  async function loadRunMetrics() {
    try {
      setRunMetrics(await apiRequest("/run-metrics"));
    } catch {
      setRunMetrics(null);
      setServiceStatus("offline");
    }
  }

  async function loadTests() {
    try {
      const loaded = await testsPage.reload();
      if (Array.isArray(loaded)) {
        const availableIds = new Set(loaded.map((test) => test.id));
        setSelectedTestIds((current) => current.filter((id) => availableIds.has(id)));
      }
    } catch (error) {
      setServiceStatus("offline");
      notify(error.message, "error");
    }
  }

  function analyzeWebsite() {
    const websiteUrl = parseWebsiteUrl(targetUrl);
    if (!websiteUrl) {
      notify("Enter a valid HTTP or HTTPS website URL.", "error");
      return;
    }
    if (analysisMode === "active" && !isDemoWebsite(websiteUrl)) {
      setActiveView("analysis");
      if (!externalScope.authorized) return notify("Confirm that you are authorized to test this exact website.", "error");
      if (!externalScope.form && !externalScope.button && !externalScope.sql) return notify("Select at least one external Active check.", "error");
      if (externalScope.button && (!externalScope.buttonName.trim() || !externalScope.expectedText.trim())) return notify("Enter an exact button name and expected visible text.", "error");
      if (externalScope.sql) {
        const sqlUrl = parseWebsiteUrl(externalScope.sqlUrl);
        const parameter = externalScope.sqlParameter.trim();
        if (!sqlUrl || new URL(sqlUrl).origin !== new URL(websiteUrl).origin || !parameter || new URL(sqlUrl).searchParams.getAll(parameter).length !== 1) return notify("Enter a same-origin read-only GET URL with exactly one named parameter.", "error");
      }
      setPendingExternalApproval(true);
      return;
    }
    performAnalysis(false);
  }

  async function performAnalysis(approved) {
    const websiteUrl = parseWebsiteUrl(targetUrl);
    if (!websiteUrl) return;
    setPendingExternalApproval(false);
    setActiveView("analysis");
    setIsAnalyzing(true);
    try {
      const activeScope = approved ? {
        authorized: true,
        approved: true,
        authorizedOrigin: new URL(websiteUrl).origin,
        allowedActions: [externalScope.form && "form_validation", externalScope.button && "button_click", externalScope.sql && "sql_injection"].filter(Boolean),
        buttonName: externalScope.buttonName,
        expectedText: externalScope.expectedText,
        sqlUrl: externalScope.sqlUrl.trim(),
        sqlParameter: externalScope.sqlParameter.trim(),
      } : undefined;
      setAnalysis(await runJob("scan", { targetUrl: websiteUrl, mode: analysisMode, maxPages, useSavedSession, ...(activeScope ? { activeScope } : {}) }, setActiveJob));
      await loadTests();
      notify("Website analysis complete.");
    } catch (error) {
      notify(error.message, "error");
    } finally {
      setIsAnalyzing(false);
      setActiveJob(null);
    }
  }

  async function loadRunDetail(runId) {
    try {
      setSelectedRun(await apiRequest(`/runs/${runId}`));
    } catch (error) {
      notify(error.message, "error");
    }
  }

  async function saveCurrentTest() {
    if (!testName.trim() || !instruction.trim()) {
      notify("Add a test name and at least one instruction.", "error");
      return;
    }

    const websiteUrl = parseWebsiteUrl(targetUrl);
    if (!websiteUrl) {
      notify("Enter a valid HTTP or HTTPS website URL.", "error");
      return;
    }

    setIsSavingTest(true);
    try {
      await apiRequest(
        editingTestId ? `/tests/${editingTestId}` : "/tests",
        jsonRequest(editingTestId ? "PUT" : "POST", { name: testName.trim(), instruction, variant, reruns, targetUrl: websiteUrl, requirementId, visual: visualCheck, expectedRevision: editingDefinition?.revision }),
      );
      await loadTests();
      notify(editingTestId ? "Test updated in the library." : "Test saved to the library.");
      if (editingTestId) {
        setEditingTestId(null);
        setActiveView("tests");
      }
    } catch (error) {
      notify(error.message, "error");
    } finally {
      setIsSavingTest(false);
    }
  }

  function editSavedTest(test) {
    setEditingDefinition(test);
    setVariables({});
    setEditingTestId(test.id);
    setTestName(test.name);
    setInstruction(test.instruction);
    setTargetUrl(test.targetUrl || DEMO_TARGET_URL);
    setVariant(test.variant || "original");
    setReruns(test.reruns || 1);
    setRequirementId(test.requirementId || "");
    setVisualCheck(Boolean(test.visual));
    setUseSavedSession(false);
    setDraftNotice(false);
    setResult(null);
    setActiveView("runner");
  }

  function stopEditingTest() {
    setEditingTestId(null);
    setActiveView("tests");
  }

  function createNewTest() {
    setEditingTestId(null);
    setTestName("");
    setInstruction("");
    setRequirementId("");
    setVisualCheck(false);
    setResult(null);
    setActiveView("runner");
  }

  async function executeRequest(path, body) {
    setIsRunning(true);
    setResult(null);
    setActiveView("runner");

    try {
      const data = await runJob(path === "/run-test-suite" ? "suite" : "run", body, setActiveJob);
      setResult(data);
      setServiceStatus("online");
      await Promise.all([loadRuns(), loadRunMetrics()]);
    } catch (error) {
      setResult({ status: "failed", errorMessage: error.message, steps: [] });
      if (error.message.includes("unavailable")) setServiceStatus("offline");
    } finally {
      setIsRunning(false);
      setActiveJob(null);
    }
  }

  async function runInstruction() {
    if (!instruction.trim()) {
      notify("Enter an instruction before running the test.", "error");
      return;
    }
    const websiteUrl = parseWebsiteUrl(targetUrl);
    if (!websiteUrl) {
      notify("Enter a valid HTTP or HTTPS website URL.", "error");
      return;
    }
    await executeRequest("/run-instruction", { instruction, variant, reruns, targetUrl: websiteUrl, useSavedSession, testId: editingTestId || undefined, variables });
  }

  async function runSavedTest(test, { forceSavedSession = false } = {}) {
    if (test.plan?.prerequisites?.length || test.plan?.variables?.length) {
      editSavedTest(test);
      notify("Review prerequisites and supply test variables before running.");
      return;
    }
    setEditingTestId(null);
    const savedTargetUrl = test.targetUrl || DEMO_TARGET_URL;
    const sameOrigin = parseWebsiteUrl(targetUrl) && new URL(parseWebsiteUrl(targetUrl)).origin === new URL(savedTargetUrl).origin;
    const runWithSession = typeof test.useSavedSession === "boolean" ? test.useSavedSession : Boolean(forceSavedSession || (useSavedSession && sameOrigin));
    setTestName(test.name);
    setRequirementId(test.requirementId || "");
    setVisualCheck(Boolean(test.visual));
    setDraftNotice(false);
    setInstruction(test.instruction);
    setTargetUrl(savedTargetUrl);
    setUseSavedSession(runWithSession);
    setVariant(test.variant || "original");
    setReruns(test.reruns || 1);
    await executeRequest("/run-instruction", {
      testId: test.id,
      instruction: test.instruction,
      variant: test.variant || "original",
      reruns: test.reruns || 1,
      targetUrl: savedTargetUrl,
      useSavedSession: runWithSession,
      visualTestId: test.visual ? test.id : undefined,
    });
  }

  function prepareFindingTest(issue, testCase) {
    setEditingTestId(null);
    setTestName(testCase.name || `${issue.categoryLabel} regression`);
    setRequirementId(issue.fingerprint || issue.id);
    setInstruction((testCase.steps || []).map((step) => /[.!?]$/.test(step.trim()) ? step.trim() : `${step.trim()}.`).join("\n"));
    setTargetUrl(testCase.url || issue.url || targetUrl);
    setVisualCheck(false);
    setDraftNotice(true);
    setActiveView("runner");
    notify("Runnable recheck loaded. Review its target before saving.");
  }

  async function runFindingTest(issue, testCase) {
    setEditingTestId(null);
    const websiteUrl = parseWebsiteUrl(testCase.url || issue.url);
    if (!websiteUrl) {
      notify("This finding has no valid website URL.", "error");
      return;
    }
    const instructionText = (testCase.steps || []).join("\n");
    setTestName(testCase.name || `${issue.categoryLabel} regression`);
    setRequirementId(issue.fingerprint || issue.id);
    setInstruction(instructionText);
    setTargetUrl(websiteUrl);
    setVisualCheck(false);
    setDraftNotice(false);
    await executeRequest("/run-instruction", { instruction: instructionText, variant, reruns: 1, targetUrl: websiteUrl, useSavedSession: false });
  }

  async function resetBaseline(test) {
    try {
      await apiRequest(`/tests/${test.id}/visual-baseline?variant=${encodeURIComponent(test.variant || "original")}`, { method: "DELETE" });
      notify("Visual baseline cleared. The next run will establish a new one.");
    } catch (error) {
      notify(error.message, "error");
    }
  }

  async function runTestSuite() {
    const websiteUrl = parseWebsiteUrl(targetUrl);
    if (!websiteUrl) {
      notify("Enter a valid HTTP or HTTPS website URL.", "error");
      return;
    }
    await executeRequest("/run-test-suite", {
      variant,
      reruns,
      targetUrl: websiteUrl,
      useSavedSession,
      testIds: selectedTestIds.length > 0 ? selectedTestIds : undefined,
    });
  }

  async function confirmDeleteTest() {
    if (!pendingDelete) return;
    try {
      await apiRequest(`/tests/${pendingDelete.id}`, { method: "DELETE" });
      setSelectedTestIds((current) => current.filter((id) => id !== pendingDelete.id));
      setPendingDelete(null);
      await loadTests();
      notify("Saved test deleted.");
    } catch (error) {
      notify(error.message, "error");
    }
  }

  async function confirmBulkDeleteTests() {
    if (!pendingBulkDelete?.length || isDeletingTests) return;
    setIsDeletingTests(true);
    try {
      const result = await apiRequest("/tests/bulk-delete", jsonRequest("POST", { testIds: pendingBulkDelete }));
      const requestedIds = new Set(pendingBulkDelete);
      setSelectedTestIds((current) => current.filter((id) => !requestedIds.has(id)));
      setPendingBulkDelete(null);
      await loadTests();
      notify(`${result.deletedCount} saved test${result.deletedCount === 1 ? "" : "s"} deleted.`);
    } catch (error) {
      notify(error.message, "error");
    } finally {
      setIsDeletingTests(false);
    }
  }

  async function submitApproval(step, decision) {
    if (!result?.savedRunId) return;
    try {
      await apiRequest(
        "/approvals",
        jsonRequest("POST", {
          runId: result.savedRunId,
          stepName: step.name,
          oldSelector: step.oldSelector,
          newSelector: step.newSelector,
          oldTarget: extractTargetFromSelector(step.oldSelector),
          newTarget: extractTargetFromSelector(step.newSelector),
          decision,
          confidence: step.confidence,
          strategy: step.resolutionStrategy,
        }),
      );
      setApprovalDecisions((current) => ({
        ...current,
        [getApprovalKey(step)]: decision,
      }));
      notify(decision === "approved" ? "Selector saved to healing memory." : "Selector change rejected.");
      await loadRuns();
    } catch (error) {
      notify(error.message, "error");
    }
  }

  const visibleTests = useMemo(() => {
    const query = testSearch.trim().toLowerCase();
    if (!query) return tests;
    return tests.filter((test) =>
      `${test.name} ${test.instruction} ${test.requirementId || ""}`.toLowerCase().includes(query),
    );
  }, [testSearch, tests]);

  const visibleRuns = useMemo(() => {
    if (runFilter === "all") return runs;
    if (runFilter === "healed") return runs.filter((run) => run.wasHealed);
    return runs.filter((run) => run.status === runFilter);
  }, [runFilter, runs]);

  const stats = useMemo(() => {
    const total = runMetrics?.totalExecutions;
    return {
      total: total ?? "...",
      passRate: total == null ? "..." : total ? Math.round((runMetrics.passedExecutions / total) * 100) : 0,
      healed: runMetrics?.healedExecutions ?? "...",
      saved: testsPage.total,
    };
  }, [runMetrics, testsPage.total]);

  function changeView(view) {
    setActiveView(view);
    setMobileNavOpen(false);
  }

  return (
    <main className={`app-shell min-h-screen text-ink ${compactSidebar ? "sidebar-compact" : ""}`}>
      <aside id="workspace-navigation" className={`app-sidebar ${mobileNavOpen ? "open" : ""}`}>
        <div className="product-brand"><span><Sparkles size={20} /></span><div className="brand-copy"><strong>BrowserQA</strong><small>Testing workspace</small></div></div>
        <button className="mobile-close icon-button" type="button" aria-label="Close navigation" onClick={() => setMobileNavOpen(false)}><X size={20} /></button>

        <nav aria-label="QA Agent navigation">
          <p className="nav-caption">Workspace</p>
          {views.map(({ id, label, icon: Icon }) => (
            <button className={activeView === id ? "active" : ""} type="button" key={id} aria-label={label} title={label} aria-current={activeView === id ? "page" : undefined} onClick={() => changeView(id)}>
              <Icon size={18} /><span className="nav-label">{label}</span>
              {id === "tests" && testsPage.total > 0 && <span className="nav-count">{testsPage.total}</span>}
            </button>
          ))}
        </nav>

        <div className="sidebar-footer">
          <div className={`service-card ${serviceStatus}`}>
            <span className="service-dot" />
            <div className="service-copy"><strong>QA service</strong><small>{serviceStatus === "online" ? "Operational" : serviceStatus === "offline" ? "Unavailable" : "Checking"}</small></div>
            <button className="icon-button" type="button" title="Check service" aria-label="Check service" onClick={checkService}><RefreshCw size={15} /></button>
          </div>
          <a href={parseWebsiteUrl(targetUrl) || DEMO_TARGET_URL} target="_blank" rel="noreferrer" aria-label="Open website" title="Open website"><ExternalLink size={16} /><span className="nav-label">Open website</span></a>
        </div>
      </aside>

      {mobileNavOpen && <button className="nav-backdrop" type="button" aria-label="Close navigation" onClick={() => setMobileNavOpen(false)} />}

      <section className="app-workspace">
        <header className="topbar">
          <div><button className="desktop-sidebar-toggle icon-button" type="button" aria-label={compactSidebar ? "Expand sidebar" : "Collapse sidebar"} title={compactSidebar ? "Expand sidebar" : "Collapse sidebar"} aria-controls="workspace-navigation" aria-expanded={!compactSidebar} onClick={() => setCompactSidebar(current => !current)}>{compactSidebar ? <PanelLeftOpen size={18} /> : <PanelLeftClose size={18} />}</button><button className="mobile-menu icon-button" type="button" aria-label="Open navigation" aria-controls="workspace-navigation" aria-expanded={mobileNavOpen} onClick={() => setMobileNavOpen(true)}><Menu size={20} /></button><span className="breadcrumb">Workspace</span><ChevronRight size={14} /><strong>{views.find((view) => view.id === activeView)?.label}</strong></div>
          <form className="workspace-search" role="search" onSubmit={event => { event.preventDefault(); setTestSearch(workspaceSearch.trim()); changeView("tests"); }}><Search size={16} aria-hidden="true" /><input type="search" aria-label="Search saved tests" placeholder="Find tests" value={workspaceSearch} onChange={event => setWorkspaceSearch(event.target.value)} /><button className="icon-button" type="submit" aria-label="Search test library" title="Search test library"><ChevronRight size={16} /></button></form>
          <div className="topbar-actions"><span className={`environment-status ${serviceStatus}`}><span />{serviceStatus === "online" ? "Backend connected" : serviceStatus === "checking" ? "Connecting" : "Backend offline"}</span><button id="theme-toggle" className="theme-toggle icon-button" type="button" aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} mode`} title={`Switch to ${theme === "dark" ? "light" : "dark"} mode`} aria-pressed={theme === "dark"} onClick={() => setTheme((current) => current === "dark" ? "light" : "dark")}>{theme === "dark" ? <Sun size={18} /> : <Moon size={18} />}</button><a className="docs-link" href="https://playwright.dev/docs/locators" target="_blank" rel="noreferrer"><Code2 size={16} />Locator docs</a></div>
        </header>

        <div className="page-container mx-auto">
          {activeJob && <div className="job-status" role="status"><LoaderCircle size={16} className="spin" /><span>{activeJob.kind}: {activeJob.status}</span><button className="secondary-button" onClick={() => apiRequest(`/jobs/${activeJob.id}`, { method: "DELETE" }).catch(error => notify(error.message, "error"))}>Cancel job</button></div>}
          {activeView === "runner" && (
            <RunnerView
              instruction={instruction}
              setInstruction={setInstruction}
              variant={variant}
              setVariant={setVariant}
              reruns={reruns}
              setReruns={setReruns}
              testName={testName}
              setTestName={setTestName}
              requirementId={requirementId}
              setRequirementId={setRequirementId}
              visualCheck={visualCheck}
              setVisualCheck={setVisualCheck}
              draftNotice={draftNotice}
              editingTestId={editingTestId}
              isSavingTest={isSavingTest}
              stopEditingTest={stopEditingTest}
              setDraftNotice={setDraftNotice}
              targetUrl={targetUrl}
              setTargetUrl={setTargetUrl}
              useSavedSession={useSavedSession}
              setUseSavedSession={setUseSavedSession}
              savedSessionStatus={savedSessionStatus}
              refreshSavedSession={() => setSessionRefresh((value) => value + 1)}
              result={result}
              isRunning={isRunning}
              stats={stats}
              saveCurrentTest={saveCurrentTest}
              runInstruction={runInstruction}
              openAdaptiveGoal={() => { setAgentSessionId(null); setAdaptiveLaunch({ targetUrl, goal: instruction }); setActiveView("agent"); }}
              runTestSuite={runTestSuite}
              submitApproval={submitApproval}
              approvalDecisions={approvalDecisions}
              analyzeWebsite={analyzeWebsite}
              isAnalyzing={isAnalyzing}
              onGenerated={async (test, run) => {
                await loadTests();
                editSavedTest(test);
                if (run && !test.plan?.prerequisites?.length && !test.plan?.variables?.length) await runSavedTest(test);
              }}
              variables={variables}
              setVariables={setVariables}
              selectedPlan={editingDefinition?.id === editingTestId ? editingDefinition.plan : undefined}
            />
          )}

          {activeView === "analysis" && (
            <AnalysisView
              targetUrl={targetUrl}
              setTargetUrl={setTargetUrl}
              analyzeWebsite={analyzeWebsite}
              isAnalyzing={isAnalyzing}
              analysis={analysis}
              setAnalysis={setAnalysis}
              savedTests={tests}
              analysisMode={analysisMode}
              setAnalysisMode={setAnalysisMode}
              externalScope={externalScope}
              setExternalScope={setExternalScope}
              prepareFindingTest={prepareFindingTest}
              runFindingTest={runFindingTest}
              isRunning={isRunning}
              maxPages={maxPages}
              setMaxPages={setMaxPages}
            />
          )}

          {activeView === "agent" && <PageAgent initialSessionId={agentSessionId} initialAdaptiveGoal={adaptiveLaunch} onPublished={loadTests} onRunTest={async (test, forceSavedSession) => {
            setActiveView("runner");
            await runSavedTest(test, { forceSavedSession });
          }} onRunSuite={async (testIds, sessionTargetUrl, sessionSaved) => {
            setActiveView("runner");
            await executeRequest("/run-test-suite", { testIds, targetUrl: sessionTargetUrl, useSavedSession: sessionSaved, variant: "original", reruns: 1 });
          }} />}

          {activeView === "tests" && (
            <TestLibrary
              tests={visibleTests}
              totalTests={testsPage.total}
              page={testsPage}
              category={testCategory}
              setCategory={setTestCategory}
              categories={testsPage.categories}
              onSelectAll={async () => {
                try {
                  const catalog = await apiRequest('/tests?catalog=true');
                  const entries = Array.isArray(catalog) ? catalog : catalog.items;
                  setSelectedTestIds(entries.map(test => test.id));
                } catch (failure) { notify(failure.message, 'error'); }
              }}
              search={testSearch}
              setSearch={setTestSearch}
              selectedIds={selectedTestIds}
              setSelectedIds={setSelectedTestIds}
              runSavedTest={runSavedTest}
              editSavedTest={editSavedTest}
              runSuite={runTestSuite}
              isRunning={isRunning}
              setPendingDelete={setPendingDelete}
              requestBulkDelete={() => setPendingBulkDelete([...selectedTestIds])}
              isDeletingTests={isDeletingTests}
              refresh={loadTests}
              createTest={createNewTest}
              resetBaseline={resetBaseline}
              openAgent={(id) => { setAgentSessionId(id); setActiveView("agent"); }}
            />
          )}

          {activeView === "history" && (
            <RunHistory
              page={runsPage}
              runs={visibleRuns}
              totalExecutions={runMetrics?.totalExecutions}
              filter={runFilter}
              setFilter={setRunFilter}
              selectedRun={selectedRun}
              setSelectedRun={setSelectedRun}
              loadRunDetail={loadRunDetail}
              refresh={() => Promise.all([loadRuns(), loadRunMetrics()])}
            />
          )}

          {isLoadingData && <div className="loading-overlay"><LoaderCircle size={22} className="spin" />Loading workspace...</div>}
        </div>
      </section>

      {pendingDelete && <ConfirmDialog title="Delete saved test?" description={`This will permanently remove "${pendingDelete.name}" from the test library.`} confirmLabel="Delete test" onCancel={() => setPendingDelete(null)} onConfirm={confirmDeleteTest} />}
      {pendingBulkDelete && <ConfirmDialog title="Delete selected tests?" description={`This will permanently remove ${pendingBulkDelete.length} selected test${pendingBulkDelete.length === 1 ? "" : "s"} from the test library. Saved run history will remain.`} confirmLabel={`Delete ${pendingBulkDelete.length} test${pendingBulkDelete.length === 1 ? "" : "s"}`} onCancel={() => setPendingBulkDelete(null)} onConfirm={confirmBulkDeleteTests} busy={isDeletingTests} />}
      {pendingExternalApproval && <ActiveApprovalDialog origin={new URL(parseWebsiteUrl(targetUrl)).origin} scope={externalScope} onCancel={() => setPendingExternalApproval(false)} onConfirm={() => performAnalysis(true)} />}
      {toast && <Toast {...toast} />}
    </main>
  );
}

function RunnerView(props) {
  const websiteUrl = parseWebsiteUrl(props.targetUrl);
  const demoWebsite = isDemoWebsite(props.targetUrl);
  return (
    <>
      <PageHeader eyebrow="Workspace / Execute" title="Test Runner" description="Create a scenario and inspect every browser step." />

      <section className="target-workspace" aria-label="Target website">
        <div className="target-intro"><span className="target-symbol"><Globe2 size={21} /></span><div><h2>Target website</h2><p>{demoWebsite ? "Local demo environment" : websiteUrl ? websiteLabel(websiteUrl) : "Enter a website address"}</p></div></div>
        <div className="target-controls"><div className="target-url-field"><label htmlFor="target-url">Website URL</label><input id="target-url" type="url" inputMode="url" autoComplete="url" spellCheck="false" value={props.targetUrl} onChange={(event) => { props.setTargetUrl(event.target.value); props.setUseSavedSession(false); }} placeholder="https://your-website.com" aria-invalid={Boolean(props.targetUrl.trim()) && !websiteUrl} /></div><a className={`target-open ${websiteUrl ? "" : "disabled"}`} href={websiteUrl || undefined} target="_blank" rel="noreferrer" aria-label="Open target website" title="Open target website" onClick={(event) => { if (!websiteUrl) event.preventDefault(); }}><ArrowUpRight size={18} /></a></div>
        <div className="target-session"><label htmlFor="use-saved-session"><input id="use-saved-session" type="checkbox" checked={props.useSavedSession} disabled={props.savedSessionStatus !== "ready" || props.isRunning} onChange={(event) => props.setUseSavedSession(event.target.checked)} /><LockKeyhole size={14} />Use saved session</label><span className={`session-status ${props.savedSessionStatus}`}>{props.savedSessionStatus === "ready" ? "Ready" : props.savedSessionStatus === "checking" ? "Checking" : "Not set up"}</span><button className="icon-button" type="button" title="Refresh saved session" aria-label="Refresh saved session" onClick={props.refreshSavedSession}><RefreshCw size={14} /></button></div>
      </section>

      <section className="stat-grid">
        <Stat icon={Activity} label="Total runs" value={props.stats.total} detail="Recorded executions" />
        <Stat icon={CheckCircle2} label="Pass rate" value={props.stats.passRate === "..." ? "..." : `${props.stats.passRate}%`} detail="Across recorded executions" tone="success" />
        <Stat icon={WandSparkles} label="Healed runs" value={props.stats.healed} detail="Executions with recovery" tone="violet" />
        <Stat icon={Archive} label="Saved tests" value={props.stats.saved} detail="Ready for regression" tone="amber" />
      </section>

      <div className="runner-grid">
        <section className="surface composer-panel">
          <div className="surface-header"><div><h2>Scenario</h2><p>Name and configure this browser test.</p></div><FlaskConical size={18} className="surface-header-icon" /></div>
          <AiComposer targetUrl={websiteUrl} useSavedSession={props.useSavedSession} onGenerated={props.onGenerated} disabled={props.isRunning || !websiteUrl} />
          {props.selectedPlan && <div className="workflow-prerequisites">
            {props.selectedPlan.prerequisites?.map(item => <p key={item} role="status">{item}</p>)}
            {(props.selectedPlan.variables || []).map(name => <label key={name}>{name}<input aria-label={`Variable ${name}`} type={/password|secret|token/i.test(name) ? "password" : "text"} value={props.variables[name] || ""} onChange={event => props.setVariables(current => ({ ...current, [name]: event.target.value }))} /></label>)}
          </div>}
          <div className="form-field"><label htmlFor="test-name">Test name</label><input id="test-name" value={props.testName} onChange={(event) => props.setTestName(event.target.value)} placeholder="Name this scenario" /></div>
          <div className="form-field"><label htmlFor="requirement-id">Requirement or finding key</label><input id="requirement-id" value={props.requirementId} onChange={(event) => props.setRequirementId(event.target.value)} placeholder="e.g. QA-124" maxLength={100} /></div>
          <label className="visual-option"><input type="checkbox" checked={props.visualCheck} onChange={(event) => props.setVisualCheck(event.target.checked)} /> Compare final screen with saved baseline</label>
          {props.visualCheck && <p className="visual-hint">Save this test first. Its first library run creates a baseline; later runs flag visual changes above 0.5%.</p>}
          <div className="inline-fields"><div className="form-field"><label htmlFor="variant">Demo DOM variant</label><select id="variant" value={props.variant} onChange={(event) => props.setVariant(event.target.value)} disabled={!demoWebsite}><option value="original">Original</option><option value="changed">Changed</option><option value="flaky">Flaky</option></select></div><div className="form-field"><label htmlFor="reruns">Repeat</label><select id="reruns" value={props.reruns} onChange={(event) => props.setReruns(Number(event.target.value))}><option value={1}>1 run</option><option value={3}>3 runs</option><option value={5}>5 runs</option></select></div></div>
          <div className="form-field instruction-field"><label htmlFor="instruction">Instructions</label><textarea id="instruction" value={props.instruction} onChange={(event) => props.setInstruction(event.target.value)} spellCheck="false" /></div>
          <button className="secondary-button" type="button" disabled={props.isRunning || !websiteUrl} onClick={props.openAdaptiveGoal}><MessagesSquare size={16} />Open as adaptive testing goal</button>
          {props.draftNotice && <div className="draft-notice"><AlertCircle size={16} /><span>This instruction reruns the exact finding check on the selected page. Confirm the target URL before saving or running it.</span><button type="button" aria-label="Dismiss draft notice" onClick={() => props.setDraftNotice(false)}><X size={15} /></button></div>}
          {props.instruction.includes("{{fixture_name}}") && <p className="scenario-description"><code>{"{{fixture_name}}"}</code> becomes a unique temporary record name for each run. Setup, checks, and cleanup use that same name.</p>}
          <details className="grammar-guide"><summary>Supported actions <span>{grammarExamples.length} patterns</span></summary><div>{grammarExamples.map((example) => <button type="button" key={example} onClick={() => props.setInstruction((current) => `${current.trim()}\n${example}.`)}><code>{example}</code><Plus size={13} /></button>)}</div></details>
          <div className="composer-actions">{props.editingTestId && <button className="secondary-button" type="button" onClick={props.stopEditingTest} disabled={props.isSavingTest}>Cancel editing</button>}<button className="secondary-button" type="button" onClick={props.saveCurrentTest} disabled={props.isRunning || props.isSavingTest}><Save size={16} />{props.isSavingTest ? "Saving" : props.editingTestId ? "Save changes" : "Save test"}</button><button className="secondary-button" type="button" onClick={props.runTestSuite} disabled={props.isRunning || props.isSavingTest}><LayoutDashboard size={16} />Run saved suite</button><button className="primary-action" type="button" onClick={props.runInstruction} disabled={props.isRunning}>{props.isRunning ? <LoaderCircle size={19} className="spin" /> : <Play size={19} />}{props.isRunning ? "Running test" : "Run test"}</button></div>
        </section>

        <section className="surface result-panel">
          <div className="surface-header"><div><h2>Result inspector</h2><p>Execution evidence, healing decisions, and diagnostics.</p></div>{props.result && <StatusBadge status={props.result.status} />}</div>
          {props.isRunning ? <RunningState /> : props.result ? <ResultInspector key={props.result.savedRunId || props.result.startedAt} result={props.result} onApprove={props.submitApproval} approvalDecisions={props.approvalDecisions} /> : <EmptyState icon={FileSearch} title="No run selected" description="Run the scenario to inspect generated steps and diagnostics here." />}
        </section>
      </div>
    </>
  );
}

function AnalysisView({ targetUrl, setTargetUrl, analyzeWebsite, isAnalyzing, analysis, setAnalysis, savedTests, analysisMode, setAnalysisMode, externalScope, setExternalScope, prepareFindingTest, runFindingTest, isRunning, maxPages, setMaxPages }) {
  const websiteUrl = parseWebsiteUrl(targetUrl);
  const demoWebsite = isDemoWebsite(targetUrl);
  const [selectedIssueId, setSelectedIssueId] = useState(null);
  const [categoryFilter, setCategoryFilter] = useState("all");
  const [isExporting, setIsExporting] = useState(false);
  const [exportError, setExportError] = useState("");
  const visibleIssues = categoryFilter === "all" ? analysis?.issues || [] : analysis?.issues.filter((issue) => issue.category === categoryFilter) || [];
  const selectedIssue = visibleIssues.find((issue) => issue.id === selectedIssueId) || visibleIssues[0];
  const categories = [...new Map((analysis?.issues || []).map((issue) => [issue.category, issue.categoryLabel])).entries()];
  const securityIssues = (analysis?.issues || []).filter((issue) => issue.category === "security");
  const highSecurityIssues = securityIssues.filter((issue) => issue.severity === "Critical" || issue.severity === "Major");
  const coveredKeys = new Set(savedTests.map((test) => test.requirementId).filter(Boolean));
  const uncoveredHighRisk = (analysis?.issues || []).filter((issue) => issue.severity !== "Minor" && !coveredKeys.has((issue.fingerprint || issue.id).slice(0, 100))).length;

  async function downloadReport() {
    if (!analysis) return;
    setIsExporting(true);
    setExportError("");
    try {
      const { createAnalysisWorkbook } = await import("./analysisWorkbook.js");
      const workbook = createAnalysisWorkbook(analysis);
      const bytes = await workbook.xlsx.writeBuffer();
      const blob = new Blob([bytes], { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `browserqa-analysis-${new Date(analysis.startedAt).toISOString().slice(0, 10)}.xlsx`;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch {
      setExportError("The Excel report could not be created. Please try again.");
    } finally {
      setIsExporting(false);
    }
  }

  return <>
    <PageHeader eyebrow="Workspace / Analyze" title="Site Analysis" description="Review detected issues, remediation steps, and runnable regression rechecks." action={<button className="primary-action" type="button" onClick={analyzeWebsite} disabled={!websiteUrl || isAnalyzing}>{isAnalyzing ? <LoaderCircle size={18} className="spin" /> : <ShieldCheck size={18} />}{isAnalyzing ? "Analyzing site" : "Analyze site"}</button>} />

    <section className="analysis-target" aria-label="Website to analyze">
      <div className="analysis-target-label"><Globe2 size={19} /><div><strong>Target website</strong><small>Scoped website scan</small></div></div>
      <input type="url" aria-label="Website URL for analysis" inputMode="url" value={targetUrl} onChange={(event) => setTargetUrl(event.target.value)} placeholder="https://your-website.com" aria-invalid={Boolean(targetUrl.trim()) && !websiteUrl} />
      <a className={`target-open ${websiteUrl ? "" : "disabled"}`} href={websiteUrl || undefined} target="_blank" rel="noreferrer" title="Open target website" aria-label="Open target website"><ArrowUpRight size={18} /></a>
    </section>

    <div className="analysis-mode-row"><div className="analysis-mode-control" role="group" aria-label="Analysis mode"><button type="button" className={analysisMode === "passive" ? "active" : ""} onClick={() => setAnalysisMode("passive")}>Passive</button><button type="button" className={analysisMode === "active" ? "active" : ""} onClick={() => setAnalysisMode("active")}>Active</button></div><span>{demoWebsite ? "Active mode tests demo login, validation, session persistence, and a safe button action." : analysisMode === "active" ? "Choose and approve exactly which external checks may run." : "Passive mode scans without clicks or form submissions."}</span></div>

    {analysisMode === "active" && !demoWebsite && <section className="external-scope" aria-label="External Active scope">
      <div><h2>External interaction scope</h2><p>Use a website you own or are authorized to test. Choose only the actions this scan may perform.</p></div>
      <p className="scope-origin"><LockKeyhole size={16} />Approved origin: <strong>{websiteUrl ? new URL(websiteUrl).origin : "Enter a valid URL"}</strong></p>
      <label className="scope-option"><input type="checkbox" checked={externalScope.authorized} onChange={(event) => setExternalScope((scope) => ({ ...scope, authorized: event.target.checked }))} />I am authorized to test this origin and understand that clicking a button may change its UI state.</label>
      <div className="scope-checks"><label className="scope-option"><input type="checkbox" checked={externalScope.form} onChange={(event) => setExternalScope((scope) => ({ ...scope, form: event.target.checked }))} />Inspect native required-field validation</label><label className="scope-option"><input type="checkbox" checked={externalScope.button} onChange={(event) => setExternalScope((scope) => ({ ...scope, button: event.target.checked }))} />Click one named, non-submit button</label><label className="scope-option"><input type="checkbox" checked={externalScope.sql} onChange={(event) => setExternalScope((scope) => ({ ...scope, sql: event.target.checked }))} />SQL injection error probe on one GET parameter</label></div>
      {externalScope.button && <div className="scope-fields"><label className="form-field">Exact button name<input value={externalScope.buttonName} maxLength={100} onChange={(event) => setExternalScope((scope) => ({ ...scope, buttonName: event.target.value }))} placeholder="e.g. Show details" /></label><label className="form-field">Expected visible text after click<input value={externalScope.expectedText} maxLength={160} onChange={(event) => setExternalScope((scope) => ({ ...scope, expectedText: event.target.value }))} placeholder="e.g. Details are open" /></label></div>}
      {externalScope.sql && <div className="scope-fields"><label className="form-field">Read-only GET URL<input type="url" value={externalScope.sqlUrl} onChange={(event) => setExternalScope((scope) => ({ ...scope, sqlUrl: event.target.value }))} placeholder="https://your-site.example/search?q=books" /></label><label className="form-field">GET parameter name<input value={externalScope.sqlParameter} maxLength={100} onChange={(event) => setExternalScope((scope) => ({ ...scope, sqlParameter: event.target.value }))} placeholder="q" /></label></div>}
      {externalScope.sql && <p className="scope-note">Use a staging or read-only endpoint. The probe sends up to three GET requests and detects only response-based database errors; no finding does not prove safety.</p>}
      <p className="scope-note">Login, session persistence, and submitting forms still require an explicit scripted test with test credentials.</p>
    </section>}

    <div className="inline-fields"><div className="form-field"><label htmlFor="max-pages">Maximum pages</label><input id="max-pages" type="number" min="1" max="100" value={maxPages} onChange={event => setMaxPages(Math.max(1, Math.min(100, Number(event.target.value) || 1)))} disabled={isAnalyzing} /></div><SavedScans report={analysis} onSelect={setAnalysis} /></div>
    {isAnalyzing && <div className="analysis-progress" role="status"><LoaderCircle size={18} className="spin" /><span>Running website checks and collecting evidence...</span></div>}

    {analysis && <>
      <ScanConclusion report={analysis} disabled={isAnalyzing} onSelectFinding={id => { setCategoryFilter("all"); setSelectedIssueId(id); }} onReviewed={report => setAnalysis(current => current?.scan?.id === report.scan.id ? report : current)} />
      <div className="analysis-summary">
        <div><span>Pages checked</span><strong>{analysis.summary.pages}</strong></div>
        <div className="critical"><span>Critical</span><strong>{analysis.summary.critical}</strong></div>
        <div className="major"><span>Major</span><strong>{analysis.summary.major}</strong></div>
        <div className="minor"><span>Minor</span><strong>{analysis.summary.minor}</strong></div>
        <div><span>Runnable suites</span><strong>{analysis.summary.suites}</strong></div>
      </div>
      <section className={`analysis-security ${highSecurityIssues.length ? "has-risk" : ""}`} aria-label="Security findings">
        <ShieldCheck size={21} aria-hidden="true" />
        <div className="analysis-security-copy">
          <h2>Security posture</h2>
          <strong>{highSecurityIssues.length} high-priority security {highSecurityIssues.length === 1 ? "risk" : "risks"} detected</strong>
          <p>{highSecurityIssues.length ? highSecurityIssues.slice(0, 2).map((issue) => issue.title).join(" · ") : "No high-priority security finding in the pages checked."} Passive checks cannot rule out hidden vulnerabilities.</p>
        </div>
        {securityIssues.length > 0 && <button className="secondary-button" type="button" onClick={() => setCategoryFilter("security")}>Review security findings <ChevronRight size={16} /></button>}
      </section>
      {analysis.issues.length > 0 && <div className="analysis-coverage" role="status"><AlertCircle size={17} /><strong>{uncoveredHighRisk} critical or major findings have no linked saved recheck.</strong><span>{analysis.recheckTestIds?.length || 0} runnable rechecks saved to the Test Library. A finding remains unverified until its recheck passes after a fix.</span></div>}
      <div className="analysis-report-bar"><div><strong>Analysis of {websiteLabel(analysis.targetUrl)}</strong><small>{new Date(analysis.finishedAt).toLocaleString()} · Findings are ordered by severity</small></div><button className="secondary-button" type="button" onClick={downloadReport} disabled={isExporting}><FileSpreadsheet size={16} />{isExporting ? "Preparing Excel" : "Export Excel"}</button></div>
      {exportError && <p className="form-error" role="alert">{exportError}</p>}
      {analysis.issues.length ? <>
        <div className="analysis-categories" role="group" aria-label="Filter findings by category"><button type="button" className={categoryFilter === "all" ? "active" : ""} onClick={() => setCategoryFilter("all")}>All issues <span>{analysis.issues.length}</span></button>{categories.map(([id, label]) => <button type="button" key={id} className={categoryFilter === id ? "active" : ""} onClick={() => setCategoryFilter(id)}>{label} <span>{analysis.issues.filter((issue) => issue.category === id).length}</span></button>)}</div>
        <div className="analysis-grid">
          <section className="surface analysis-findings" aria-label="Ranked findings"><div className="surface-header"><div><h2>Risk-ranked findings</h2><p>Highest risk first within the selected category.</p></div></div><div className="analysis-finding-list">{visibleIssues.map((issue, index) => <button key={issue.id} type="button" className={`analysis-finding ${selectedIssue?.id === issue.id ? "selected" : ""}`} onClick={() => setSelectedIssueId(issue.id)}><span className="finding-rank">{analysis.issues.indexOf(issue) + 1}</span><span className={`severity-pill ${issue.severity.toLowerCase()}`}>{issue.severity}</span><span className="analysis-finding-copy"><strong>{issue.title}</strong><small>{issue.categoryLabel} · {issue.location}</small></span><ChevronRight size={16} /></button>)}</div></section>
          <section className="surface analysis-detail" aria-label="Finding details">
            <div className="surface-header"><div><h2>{selectedIssue.title}</h2><p>{selectedIssue.categoryLabel} · {selectedIssue.location} · {selectedIssue.deviceProfile || "Desktop"}</p></div><span className={`severity-pill ${selectedIssue.severity.toLowerCase()}`}>{selectedIssue.severity}</span></div>
            <div className="analysis-detail-body">
              <div><h3>Observed</h3><p>{selectedIssue.observed}</p></div>
              <div><h3>Evidence</h3><p className="analysis-evidence">{selectedIssue.evidence}</p></div>
              <div><h3>Probable root cause</h3><p>{selectedIssue.rootCause?.assessment || "The cause has not been verified."}</p><p>{selectedIssue.rootCause?.verification}</p></div>
              <div><h3>Recommended solution</h3><p>{selectedIssue.recommendation}</p></div>
              <div><h3>Expected result</h3><p>{selectedIssue.expected}</p></div>
              <div className="analysis-suite">
                <div><BookOpenCheck size={17} /><h3>{selectedIssue.suite.name}</h3><span>{selectedIssue.suite.cases.length ? "Runnable recheck" : "Manual scenario needed"}</span></div>
                {selectedIssue.suite.cases.length ? selectedIssue.suite.cases.map((testCase) => <article key={testCase.name}><strong>{testCase.name}</strong><ol>{testCase.steps.map((step, index) => <li key={`${index}-${step}`}>{step}</li>)}</ol><p><b>Expected:</b> {testCase.expected}</p><button className="secondary-button" type="button" onClick={() => runFindingTest(selectedIssue, testCase)} disabled={isRunning}><Play size={15} />Run recheck</button> <button className="secondary-button" type="button" onClick={() => prepareFindingTest(selectedIssue, testCase)} disabled={isRunning}><Plus size={15} />Edit in Test Runner</button></article>) : <p>An external interaction needs a site-specific, authorized Test Runner scenario.</p>}
              </div>
            </div>
          </section>
        </div>
        <section className="analysis-suite-group" aria-label="Category regression suites"><h2>Regression suites by category</h2><div>{(analysis.suites || []).map((suite) => <article key={suite.id}><span className={`severity-pill ${suite.severity.toLowerCase()}`}>{suite.severity}</span><strong>{suite.name}</strong><small>{suite.findingIds.length} findings · {suite.cases.length} runnable rechecks</small><details><summary>Review test cases</summary>{suite.cases.map((testCase) => <div className="category-case" key={`${testCase.findingId}-${testCase.name}`}><b>{testCase.findingTitle}: {testCase.name}</b><ol>{testCase.steps.map((step, index) => <li key={index}>{step}</li>)}</ol><p>Expected: {testCase.expected}</p></div>)}</details></article>)}</div><p className="suite-notice">Save and run a recheck to confirm a fix. Dynamic site behavior may still need a tailored scenario.</p></section>
      </> : <section className="surface"><EmptyState icon={ShieldCheck} title="No issues detected in this pass" description="This is not a guarantee of complete coverage. Review the scan scope below and test important journeys separately." /></section>}
      {analysis.toolResults && <section className="analysis-tools" aria-label="Check coverage"><h2>Check coverage</h2><div>{analysis.toolResults.map((tool) => <div key={tool.toolId}><strong>{tool.label}</strong><span className={`tool-status ${tool.status}`}>{tool.status === "not_applicable" ? "N/A" : tool.status}</span><small>{tool.pagesChecked} pages checked · {tool.findings.length} findings{tool.skippedReason ? ` · ${tool.skippedReason}` : ""}{tool.coverageNote ? ` · ${tool.coverageNote}` : ""}</small>{tool.actionsLog?.length > 0 && <details><summary>Actions attempted</summary><ol>{tool.actionsLog.map((action, index) => <li key={index}>{action.action}: {action.target}</li>)}</ol></details>}</div>)}</div></section>}
      <div className="analysis-limitations"><AlertCircle size={16} /><div><strong>Coverage notes</strong>{analysis.limitations.map((note) => <p key={note}>{note}</p>)}</div></div>
    </>}

    {!analysis && !isAnalyzing && <section className="surface"><EmptyState icon={FileSearch} title="No site analysis yet" description={analysisMode === "active" ? "Approve the selected checks and run the scan to see findings and coverage." : "Enter a website URL and run a passive scan to produce ranked findings and executable rechecks."} /></section>}

  </>;
}

function TestLibrary({ tests: allTests, totalTests, page, category, setCategory, categories, onSelectAll, search, setSearch, selectedIds, setSelectedIds, runSavedTest, editSavedTest, runSuite, isRunning, setPendingDelete, requestBulkDelete, isDeletingTests, refresh, createTest, resetBaseline, openAgent }) {
  const [libraryError, setLibraryError] = useState("");
  const tests = category === "all" ? allTests : allTests.filter(test => (test.category || "Manual") === category);
  const allVisibleSelected = tests.length > 0 && tests.every((test) => selectedIds.includes(test.id));
  const selectedVisibleCount = tests.filter((test) => selectedIds.includes(test.id)).length;
  function toggle(id) {
    setSelectedIds((current) => current.includes(id) ? current.filter((item) => item !== id) : [...current, id]);
  }
  function toggleAll() {
    const visibleIds = tests.map((test) => test.id);
    setSelectedIds((current) => allVisibleSelected ? current.filter((id) => !visibleIds.includes(id)) : [...new Set([...current, ...visibleIds])]);
  }

  return <>
    <PageHeader eyebrow="Regression assets" title="Test Library" description={`${totalTests} reusable scenarios across your websites.`} action={<div className="header-actions"><button className="secondary-button icon-only" type="button" title="Refresh tests" aria-label="Refresh tests" onClick={refresh}><RefreshCw size={17} /></button><button type="button" onClick={createTest}><Plus size={17} />New test</button></div>} />
    <section className="surface library-surface">
      <div className="library-toolbar"><label>Category <select value={category} onChange={event => setCategory(event.target.value)}><option value="all">All categories</option>{(categories.length ? categories : [...new Set(allTests.map(test => test.category || "Manual"))]).map(value => <option key={value}>{value}</option>)}</select></label>{libraryError && <p role="alert">{libraryError}</p>}</div>
      <div className="library-toolbar"><div className="search-box"><Search size={17} /><input aria-label="Search saved tests" placeholder="Search tests, instructions or issue IDs" value={search} onChange={(event) => setSearch(event.target.value)} /></div><button type="button" onClick={runSuite} disabled={isRunning || totalTests === 0}><Play size={16} />{selectedIds.length ? `Run selected (${selectedIds.length})` : "Run full suite"}</button></div>
      {totalTests > 0 && <div className="library-selection-toolbar"><span role="status">{selectedIds.length} selected</span><div className="library-selection-actions">{selectedIds.length < totalTests && <button className="secondary-button" type="button" disabled={isDeletingTests} onClick={onSelectAll}>Select all {totalTests} tests</button>}{selectedIds.length > 0 && <><button className="secondary-button" type="button" disabled={isDeletingTests} onClick={() => setSelectedIds([])}>Clear selection</button><button className="danger-button" type="button" disabled={isDeletingTests || isRunning} onClick={requestBulkDelete}><Trash2 size={16} />Delete selected ({selectedIds.length})</button></>}</div></div>}
      {tests.length === 0 ? <EmptyState icon={BookOpenCheck} title={search ? "No matching tests" : "No saved tests"} description={search ? "Try a different search term." : "Create and save a scenario from the Test Runner."} action={!search && <button type="button" onClick={createTest}><Plus size={16} />Create first test</button>} /> : <div className="test-table">
        <div className="test-row test-table-head"><input type="checkbox" aria-label="Select all visible tests" checked={allVisibleSelected} ref={(input) => { if (input) input.indeterminate = selectedVisibleCount > 0 && !allVisibleSelected; }} onChange={toggleAll} disabled={isDeletingTests} /><span>Test</span><span>Website</span><span>Runs</span><span>Actions</span></div>
        {tests.map((test) => <article className="test-row" key={test.id}>
          <input type="checkbox" aria-label={`Select ${test.name}`} checked={selectedIds.includes(test.id)} onChange={() => toggle(test.id)} disabled={isDeletingTests} />
          <div className="test-name-cell"><span className="test-icon"><FlaskConical size={17} /></span><div><strong>{test.name}</strong><small>{test.instruction.split(/\r?\n/).filter(Boolean).length} instruction steps{test.requirementId ? ` · ${test.requirementId}` : ""}{test.visual ? " · Visual check" : ""}</small></div></div>
          <span className="environment-chip" title={test.targetUrl || DEMO_TARGET_URL}>{websiteLabel(test.targetUrl || DEMO_TARGET_URL)}</span>
          <div><span>{test.reruns || 1}</span><small>{test.category || "Manual"} / {test.generationStatus?.replaceAll("_", " ") || "ready"}</small><button className="table-action" title={`Duplicate ${test.name}`} onClick={async () => { try { await apiRequest(`/tests/${test.id}/duplicate`, jsonRequest("POST", {})); await refresh(); } catch (error) { setLibraryError(error.message); } }}><Plus size={14} />Duplicate</button></div>
          <div className="row-actions">{test.sourcePageAgentId && <button className="table-action" type="button" title="View originating conversation and evidence" onClick={() => openAgent(test.sourcePageAgentId)}><MessagesSquare size={16} />Evidence</button>}<button className="table-action" type="button" title="Run test" disabled={isRunning} onClick={() => runSavedTest(test)}><Play size={16} />Run</button><button className="icon-button" type="button" title={`Edit ${test.name}`} aria-label={`Edit ${test.name}`} disabled={isRunning} onClick={() => editSavedTest(test)}><Pencil size={16} /></button>{test.visual && <button className="icon-button" type="button" title="Clear visual baseline" aria-label={`Clear visual baseline for ${test.name}`} onClick={() => resetBaseline(test)}><RefreshCw size={16} /></button>}<button className="icon-button danger-icon" type="button" title="Delete test" aria-label={`Delete ${test.name}`} onClick={() => setPendingDelete(test)}><Trash2 size={16} /></button></div>
        </article>)}
      </div>}
    </section>
    <ScheduleControls selectedIds={selectedIds} tests={allTests} />
    <CollectionPager page={page} kind="test" />
  </>;
}

function RunHistory(props) {
  return <><RunHistoryContents {...props} /><CollectionPager page={props.page} kind="run" /></>;
}

function RunHistoryContents({ runs, totalExecutions, filter, setFilter, selectedRun, setSelectedRun, loadRunDetail, refresh }) {
  return <><PageHeader eyebrow="Execution evidence" title="Run History" description={`${totalExecutions ?? "..."} recorded executions. Browse the most recent runs below.`} action={<button className="secondary-button" type="button" onClick={refresh}><RefreshCw size={16} />Refresh</button>} /><div className="history-layout"><section className="surface history-browser"><div className="filter-tabs" role="tablist" aria-label="Filter runs">{["all", "passed", "failed", "flaky", "healed"].map((option) => <button className={filter === option ? "active" : ""} type="button" key={option} onClick={() => setFilter(option)}>{option}</button>)}</div>{runs.length === 0 ? <EmptyState icon={History} title="No runs in this view" description="Execute a test or choose another status filter." /> : <div className="history-list">{runs.slice(0, 30).map((run) => <button className={`history-item ${selectedRun?.id === run.id ? "selected-history-item" : ""}`} type="button" key={run.id} onClick={() => loadRunDetail(run.id)}><span className={`run-marker ${run.status}`}><StatusIcon status={run.status} /></span><div className="history-copy"><strong>{new Date(run.savedAt).toLocaleString()}</strong><span>{formatDuration(run.durationMs)}<i />{run.runCount} run{run.runCount === 1 ? "" : "s"}<i />{formatCost(run.totalCostUsd)}</span></div><div className="history-badges"><StatusBadge status={run.status} />{run.wasHealed && <span className="healed-label"><WandSparkles size={12} />Healed</span>}</div><ChevronRight size={17} /></button>)}</div>}</section><section className="surface history-detail"><div className="surface-header"><div><h2>Run details</h2><p>{selectedRun ? new Date(selectedRun.savedAt).toLocaleString() : "Select a run to inspect"}</p></div>{selectedRun && <button className="icon-button" type="button" title="Close details" aria-label="Close details" onClick={() => setSelectedRun(null)}><X size={18} /></button>}</div>{selectedRun ? <ResultInspector key={selectedRun.id} result={selectedRun.result || selectedRun} runId={selectedRun.id} compact /> : <EmptyState icon={FileSearch} title="Choose a run" description="Select a run from the list to inspect its steps and evidence." />}</section></div></>;
}

function VisualResult({ result }) {
  const checks = result.runs ? result.runs.map((run) => run.visual).filter(Boolean) : result.visual ? [result.visual] : [];
  if (!checks.length) return null;
  return <section className="visual-result" aria-label="Visual regression results">
    <h3><FileSearch size={17} />Visual comparison</h3>
    {checks.map((check, index) => <div key={`${check.currentUrl}-${index}`}>
      <strong>{result.runs ? `Run ${index + 1}: ` : ""}{check.status === "baseline_created" ? "Baseline created" : check.status === "matched" ? "No significant change" : check.status === "changed" ? "Visual change detected" : "Comparison unavailable"}</strong>
      <span>{check.changedPercent != null ? `${check.changedPercent}% changed` : check.reason}</span>
      <div className="visual-links"><a href={`${API_BASE_URL}${check.baselineUrl}`} target="_blank" rel="noreferrer">Baseline</a><a href={`${API_BASE_URL}${check.currentUrl}`} target="_blank" rel="noreferrer">Current</a>{check.diffUrl && <a href={`${API_BASE_URL}${check.diffUrl}`} target="_blank" rel="noreferrer">Diff</a>}</div>
    </div>)}
  </section>;
}

function ResultInspector(props) {
  const [explanation, setExplanation] = useState(null);
  const [explanationError, setExplanationError] = useState("");
  const [isExplaining, setIsExplaining] = useState(false);
  const runId = props.runId || props.result.savedRunId;
  async function explain() {
    setIsExplaining(true);
    setExplanationError("");
    try { setExplanation(await apiRequest(`/runs/${runId}/explain`, jsonRequest("POST", {}))); }
    catch (error) { setExplanationError(error.message); }
    finally { setIsExplaining(false); }
  }
  return <><VisualResult result={props.result} /><ResultInspectorContent {...props} />{props.result.status === "failed" && runId && <section className="ai-failure-explanation"><button className="secondary-button" type="button" onClick={explain} disabled={isExplaining}>{isExplaining ? <LoaderCircle size={16} className="spin" /> : <Sparkles size={16} />}{isExplaining ? "Explaining" : "Explain failure"}</button>{explanationError && <p role="alert">{explanationError}</p>}{explanation && <div role="status"><strong>AI debugging guidance</strong><p>{explanation.whatHappened}</p><dl><dt>Possible cause</dt><dd>{explanation.possibleCause}</dd><dt>Check next</dt><dd>{explanation.nextCheck}</dd><dt>Suggested change</dt><dd>{explanation.suggestedFix}</dd></dl><small>Hypothesis based on run evidence; only a passing recheck confirms a fix.</small></div>}</section>}{props.result.trace && <a className="trace-link" href={`${API_BASE_URL}${props.result.trace.urlPath}`} target="_blank" rel="noreferrer">Download Playwright trace</a>}</>;
}

function ResultInspectorContent({ result, onApprove, approvalDecisions = {}, compact = false }) {
  const steps = result.steps || [];
  return <div className={`result-content ${compact ? "compact" : ""}`}><div className="result-summary"><div><StatusBadge status={result.status} large /><span>{formatDuration(result.durationMs)}</span></div>{result.savedRunId && <code>{result.savedRunId.slice(0, 8)}</code>}</div>{result.targetUrl && <div className="result-target"><Globe2 size={14} /><span>{websiteLabel(result.targetUrl)}</span><a href={result.targetUrl} target="_blank" rel="noreferrer" title="Open tested website" aria-label="Open tested website"><ArrowUpRight size={14} /></a></div>}{result.parser && <div className={`parser-summary ${result.parser.source}`}><Sparkles size={15} /><div><span>Instruction parser</span><strong>{result.parser.source === "llm" ? `LLM (${result.parser.model})` : result.parser.source === "slm" ? `Local model (${result.parser.model})` : result.parser.source === "saved_plan" ? "Saved plan" : "Rule based"}</strong></div><small>{formatDuration(result.parser.latencyMs)}</small></div>}{result.runs && <div className="rerun-summary">{result.runs.map((run) => <span className={`pill ${run.status}`} key={run.runNumber}>Run {run.runNumber}: {run.status}</span>)}</div>}{result.errorMessage && <div className="error-banner"><AlertCircle size={18} /><div><strong>Execution failed</strong><pre>{result.errorMessage}</pre></div></div>}{result.screenshot && <section className="evidence-block"><SectionTitle icon={FileSearch} title="Failure screenshot" /><img className="failure-screenshot" src={`${API_BASE_URL}${result.screenshot.urlPath}`} alt="Browser state at failure" /></section>}{result.rootCause && <section className="diagnostic-card"><SectionTitle icon={AlertCircle} title="Root cause analysis" /><strong>{result.rootCause.title}</strong><p>{result.rootCause.summary}</p><dl><div><dt>Likely cause</dt><dd>{result.rootCause.likelyCause}</dd></div><div><dt>Recommendation</dt><dd>{result.rootCause.recommendation}</dd></div>{result.rootCause.expectedResult && <div><dt>Expected result</dt><dd>{result.rootCause.expectedResult}</dd></div>}{result.rootCause.evidence && <div><dt>Evidence</dt><dd>{result.rootCause.evidence}</dd></div>}</dl></section>}{result.accessibilityAudit && <AccessibilityAudit audit={result.accessibilityAudit} />}{result.type === "suite" && result.tests && <SuiteSummary result={result} />}{steps.length > 0 && <section className="evidence-block"><SectionTitle icon={Activity} title="Execution log" meta={`${steps.length} steps`} /><div className="step-list">{steps.map((step, index) => <StepItem key={`${step.name}-${index}`} step={step} onApprove={onApprove} decision={approvalDecisions[getApprovalKey(step)]} />)}</div></section>}{steps.length === 0 && !result.errorMessage && result.type !== "suite" && <EmptyState icon={CheckCircle2} title="Run completed" description="No individual execution steps were recorded." />}</div>;
}

function StepItem({ step, onApprove, decision }) {
  const details = [
    ["Phase", step.phase],
    ["Action", step.action],
    [step.selectorUsed ? "Selector" : "Resolved target", step.selectorUsed || step.newSelector],
    ["Strategy", step.resolutionStrategy],
    ["Confidence", Number.isFinite(step.confidence) ? formatConfidence(step.confidence) : null],
    ["Cost", Number.isFinite(step.estimatedCostUsd) ? formatCost(step.estimatedCostUsd) : null],
    ["Change", step.wasHealed && step.oldSelector && step.newSelector
      ? `${extractTargetFromSelector(step.oldSelector)} -> ${extractTargetFromSelector(step.newSelector)}` : null],
    ["Correction", step.actionCorrection],
    ["Error", step.errorMessage || step.error],
  ].filter(([, value]) => value !== null && value !== undefined && value !== false && value !== "");
  return <article className="step-item">
    <span className={`step-index ${step.status}`}>{step.status === "passed" ? <Check size={14} /> : <X size={14} />}</span>
    <div className="step-main">
      <div className="step-title-row"><strong>{step.name}</strong>{step.wasHealed && <span className="healed-label"><WandSparkles size={12} />Healed</span>}</div>
      <p>{formatDuration(step.durationMs)}</p>
      {details.length > 0 && <dl className="step-details">{details.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>}
      {step.wasHealed && onApprove && <div className="approval-actions">{decision ? <span className={`decision-label ${decision}`}>{decision === "approved" ? "Approved for memory" : "Rejected"}</span> : <><button type="button" onClick={() => onApprove(step, "approved")}><Check size={14} />Approve</button><button className="secondary-button" type="button" onClick={() => onApprove(step, "rejected")}><X size={14} />Reject</button></>}</div>}
      {step.resolutionAttempts?.length > 0 && <details className="attempts"><summary>Resolution ladder</summary><ol>{step.resolutionAttempts.map((attempt, index) => <li key={`${attempt.tier}-${index}`}><span className={`attempt-status ${attempt.status}`}>{attempt.status}</span><span><strong>{attempt.tier}</strong><small>{attempt.description}</small></span>{Number.isFinite(attempt.estimatedCostUsd) && <span>{formatCost(attempt.estimatedCostUsd)}</span>}</li>)}</ol></details>}
    </div>
  </article>;
}

function AccessibilityAudit({ audit }) {
  const warnings = (audit.warnings || []).filter((item) => !["generic_selector", "duplicate_interactive_name"].includes(item.rule));
  const findings = [...(audit.issues || []), ...warnings];
  return <section className="audit-card"><SectionTitle icon={ShieldCheck} title="Page element check" /><p className="audit-note">Basic accessible-name hints for the final page. Full Axe findings appear in Site Analysis.</p><div className="audit-summary"><span className={`audit-status ${audit.issueCount ? "warning" : "passed"}`}>{audit.issueCount ? "Review names" : "No name issues found"}</span><span>{audit.issueCount} possible name issues</span>{warnings.length > 0 && <span>{warnings.length} warnings</span>}</div>{findings.length > 0 && <div className="audit-list">{findings.map((item, index) => <article className="audit-item" key={`${item.rule}-${index}`}><strong>{item.rule}</strong><p>{item.message}</p><code>{item.selector}</code></article>)}</div>}</section>;
}

function SuiteSummary({ result }) {
  return <section className="evidence-block"><SectionTitle icon={LayoutDashboard} title="Suite summary" /><div className="suite-stats"><span><strong>{result.testCount}</strong>Total</span><span className="success"><strong>{result.passedCount}</strong>Passed</span><span className="danger"><strong>{result.failedCount}</strong>Failed</span><span className="warning"><strong>{result.flakyCount}</strong>Flaky</span></div><div className="suite-list">{result.tests.map((test) => <div key={test.id}><span className={`run-marker ${test.status}`}><StatusIcon status={test.status} /></span><div><strong>{test.name}</strong><small>{formatDuration(test.durationMs)}{test.result?.visual ? ` · Visual: ${test.result.visual.status.replaceAll("_", " ")}` : ""}</small>{test.result?.visual?.diffUrl && <a href={`${API_BASE_URL}${test.result.visual.diffUrl}`} target="_blank" rel="noreferrer">View diff</a>}</div><StatusBadge status={test.status} /></div>)}</div></section>;
}

function PageHeader({ eyebrow, title, description, action }) {
  return <header className="page-header"><div><p className="eyebrow">{eyebrow}</p><h1>{title}</h1><p>{description}</p></div>{action}</header>;
}

function Stat({ icon: Icon, label, value, detail, tone = "blue" }) {
  return <article className={`stat-card tone-${tone}`}><span className={`stat-icon ${tone}`}><Icon size={22} /></span><div><p>{label}</p><strong>{value}</strong><small>{detail}</small></div></article>;
}

function StatusIcon({ status }) {
  if (status === "passed") return <CheckCircle2 size={16} />;
  if (status === "flaky") return <AlertCircle size={16} />;
  return <XCircle size={16} />;
}

function StatusBadge({ status = "failed", large = false }) {
  return <span className={`status-badge ${status} ${large ? "large" : ""}`}><StatusIcon status={status} />{status}</span>;
}

function SectionTitle({ icon: Icon, title, meta }) {
  return <div className="section-title"><div><Icon size={17} /><h3>{title}</h3></div>{meta && <span>{meta}</span>}</div>;
}

function EmptyState({ icon: Icon, title, description, action }) {
  return <div className="empty-state"><span><Icon size={22} /></span><h3>{title}</h3><p>{description}</p>{action}</div>;
}

function RunningState() {
  return <div className="running-state"><span className="runner-pulse"><LoaderCircle size={24} className="spin" /></span><h3>Running in Chromium</h3><p>The agent is executing your scenario and collecting evidence.</p><div><i /><i /><i /></div></div>;
}

function ConfirmDialog({ title, description, confirmLabel, onCancel, onConfirm, busy = false }) {
  return <div className="dialog-backdrop" role="presentation" onMouseDown={(event) => { if (!busy && event.target === event.currentTarget) onCancel(); }}><section className="confirm-dialog" role="dialog" aria-modal="true" aria-labelledby="confirm-title"><span className="danger-dialog-icon"><Trash2 size={20} /></span><h2 id="confirm-title">{title}</h2><p>{description}</p><div><button className="secondary-button" type="button" disabled={busy} onClick={onCancel}>Cancel</button><button className="danger-button" type="button" disabled={busy} onClick={onConfirm}>{busy ? "Deleting..." : confirmLabel}</button></div></section></div>;
}

function ActiveApprovalDialog({ origin, scope, onCancel, onConfirm }) {
  return <div className="dialog-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) onCancel(); }} onKeyDown={(event) => { if (event.key === "Escape") onCancel(); }}><section className="confirm-dialog active-approval-dialog" role="dialog" aria-modal="true" aria-labelledby="active-approval-title"><span className="approval-dialog-icon"><ShieldCheck size={22} /></span><h2 id="active-approval-title">Approve external Active scan</h2><p>Only the actions listed below will run on <strong>{origin}</strong>.</p><ul>{scope.form && <li>Inspect required form fields without submitting a form.</li>}{scope.button && <li>Click the exact non-submit button <strong>{scope.buttonName}</strong> and check for <strong>{scope.expectedText}</strong>.</li>}{scope.sql && <li>Send up to three GET requests to <strong>{scope.sqlUrl}</strong>, varying only <strong>{scope.sqlParameter}</strong>. Redirects are not followed.</li>}{scope.button && <li>Block network write requests during the button check.</li>}</ul><p>Use a test environment. GET requests can still change server state. A clean SQL probe does not prove the endpoint is safe.</p><div><button className="secondary-button" type="button" onClick={onCancel}>Cancel</button><button type="button" autoFocus onClick={onConfirm}>Approve and analyze</button></div></section></div>;
}

function Toast({ message, tone }) {
  return <div className={`toast ${tone}`} role="status">{tone === "error" ? <AlertCircle size={17} /> : <CheckCircle2 size={17} />}{message}</div>;
}
