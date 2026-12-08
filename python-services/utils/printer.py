from rich.table import Table
from rich.panel import Panel
from rich.columns import Columns
from rich import box
from rich.markup import escape

from utils.logger import console
from extractors.page_content import PageContent
from extractors.accessibility import AccessibilitySnapshot
from core.auditor import AuditReport
from core.root_cause import RootCause
from parser.models import ParsedStep, ParseResult, PlanReview, RunResult
from helpers.classify_reruns import ClassifiedResult

def print_page_content(content: PageContent):
    """
    Print full extracted page content to terminal in a clean format.
    """
    console.rule("[step]Step 2 — Page Content Extraction[/step]")

    _print_overview(content)
    _print_meta(content)
    _print_headings(content)
    _print_links(content)
    _print_buttons(content)
    _print_images(content)
    _print_forms(content)

    console.rule("[success]Extraction complete[/success]")


def _print_overview(content: PageContent):
    console.print(Panel(
        f"[bold]Title:[/bold]  {content.title}\n"
        f"[bold]URL:[/bold]    {content.url}",
        title="Overview",
        border_style="cyan",
    ))


def _print_meta(content: PageContent):
    m = content.meta
    if not any([m.description, m.keywords, m.author, m.viewport]):
        console.print("[dim]Meta — none found[/dim]\n")
        return

    table = Table(title="Meta Tags", box=box.SIMPLE, show_header=True)
    table.add_column("Key",   style="cyan",  no_wrap=True)
    table.add_column("Value", style="white")

    for key in ["description", "keywords", "author", "viewport"]:
        value = getattr(m, key, None)
        if value:
            table.add_row(key, value)

    console.print(table)


def _print_headings(content: PageContent):
    if not content.headings:
        console.print("[dim]Headings — none found[/dim]\n")
        return

    table = Table(title=f"Headings ({len(content.headings)})", box=box.SIMPLE)
    table.add_column("Level", style="cyan",  width=6)
    table.add_column("Text",  style="white")

    for h in content.headings:
        table.add_row(h.level.upper(), h.text)

    console.print(table)


def _print_links(content: PageContent):
    if not content.links:
        console.print("[dim]Links — none found[/dim]\n")
        return

    table = Table(title=f"Links ({len(content.links)})", box=box.SIMPLE)
    table.add_column("Text",     style="white",   max_width=30)
    table.add_column("URL",      style="cyan",    max_width=50)
    table.add_column("External", style="yellow",  width=8)

    for l in content.links:
        table.add_row(
            l.text or "-",
            l.href,
            "yes" if l.is_external else "no",
        )

    console.print(table)


def _print_buttons(content: PageContent):
    if not content.buttons:
        console.print("[dim]Buttons — none found[/dim]\n")
        return

    table = Table(title=f"Buttons ({len(content.buttons)})", box=box.SIMPLE)
    table.add_column("Text",  style="white",  max_width=30)
    table.add_column("Type",  style="cyan",   width=8)
    table.add_column("ID",    style="yellow", max_width=20)

    for b in content.buttons:
        table.add_row(
            b.text or "[unnamed]",
            b.button_type,
            b.element_id or "-",
        )

    console.print(table)


def _print_images(content: PageContent):
    if not content.images:
        console.print("[dim]Images — none found[/dim]\n")
        return

    table = Table(title=f"Images ({len(content.images)})", box=box.SIMPLE)
    table.add_column("Src",     style="cyan",   max_width=50)
    table.add_column("Alt",     style="white",  max_width=30)
    table.add_column("Has Alt", style="yellow", width=8)

    for i in content.images:
        table.add_row(
            i.src,
            i.alt or "-",
            "[green]yes[/green]" if i.has_alt else "[red]no[/red]",
        )

    console.print(table)


def _print_forms(content: PageContent):
    if not content.forms:
        console.print("[dim]Forms — none found[/dim]\n")
        return

    for index, form in enumerate(content.forms, start=1):
        table = Table(
            title=f"Form {index} — action={form.action or 'none'} method={form.method or 'none'}",
            box=box.SIMPLE,
        )
        table.add_column("Label",       style="white",  max_width=20)
        table.add_column("Type",        style="cyan",   width=10)
        table.add_column("Name",        style="yellow", max_width=20)
        table.add_column("Placeholder", style="dim",    max_width=25)
        table.add_column("Required",    style="red",    width=8)

        for f in form.fields:
            table.add_row(
                f.label or "-",
                f.field_type,
                f.name or "-",
                f.placeholder or "-",
                "[red]yes[/red]" if f.required else "no",
            )

        console.print(table)


def print_accessibility_snapshot(snapshot: AccessibilitySnapshot):
    """
    Print full accessibility tree to terminal.
    """
    console.rule("[step]Step 3 — Accessibility Tree[/step]")

    _print_accessibility_summary(snapshot)
    _print_accessibility_nodes(snapshot)
    _print_accessibility_issues(snapshot)

    console.rule("[success]Accessibility extraction complete[/success]")


def _print_accessibility_summary(snapshot: AccessibilitySnapshot):
    table = Table(title="Summary", box=box.SIMPLE)
    table.add_column("Role",  style="cyan")
    table.add_column("Count", style="white", justify="right")

    for role, count in sorted(snapshot.by_role.items()):
        table.add_row(role, str(count))

    table.add_row("[bold]Total[/bold]", f"[bold]{snapshot.total_count}[/bold]")
    console.print(table)


def _print_accessibility_nodes(snapshot: AccessibilitySnapshot):
    if not snapshot.nodes:
        console.print("[dim]No nodes found[/dim]\n")
        return

    table = Table(
        title=f"Interactive Elements ({snapshot.total_count})",
        box=box.SIMPLE,
        show_lines=True,
    )
    table.add_column("Role",      style="cyan",   width=10)
    table.add_column("Name",      style="white",  max_width=25)
    table.add_column("Selector",  style="yellow", max_width=25)
    table.add_column("Visible",   width=7)
    table.add_column("Focusable", width=9)
    table.add_column("Disabled",  width=9)
    table.add_column("ARIA",      style="dim",    max_width=30)

    for node in snapshot.nodes:
        # build compact aria summary
        aria_parts = []
        if node.aria.label:
            aria_parts.append(f"label={node.aria.label[:15]}")
        if node.aria.expanded is not None:
            aria_parts.append(f"expanded={node.aria.expanded}")
        if node.aria.required:
            aria_parts.append("required")
        if node.aria.hidden:
            aria_parts.append("hidden")
        if node.aria.haspopup:
            aria_parts.append(f"popup={node.aria.haspopup}")
        aria_str = ", ".join(aria_parts) or "-"

        table.add_row(
            node.role,
            node.name or "[unnamed]",
            node.selector,
            "[green]yes[/green]" if node.visible  else "[red]no[/red]",
            "[green]yes[/green]" if node.focusable else "[red]no[/red]",
            "[red]yes[/red]"     if node.disabled  else "no",
            aria_str,
        )

    console.print(table)


def _print_accessibility_issues(snapshot: AccessibilitySnapshot):
    if not snapshot.issues:
        console.print("[success]✓ No accessibility issues detected[/success]\n")
        return

    table = Table(
        title=f"Issues ({len(snapshot.issues)})",
        box=box.SIMPLE,
    )
    table.add_column("#",       style="dim",  width=4)
    table.add_column("Issue",   style="red")

    for index, issue in enumerate(snapshot.issues, start=1):
        table.add_row(str(index), issue)

    console.print(table)

def print_audit_report(report: AuditReport):
    """
    Print the full audit report — step results + content + accessibility + combined summary.
    """
    console.rule("[bold cyan]FULL PAGE AUDIT REPORT[/bold cyan]")

    _print_step_results(report)

    if report.content:
        print_page_content(report.content)

    if report.accessibility:
        print_accessibility_snapshot(report.accessibility)

    # combined summary
    _print_combined_summary(report)


def _print_step_results(report: AuditReport):
    table = Table(title="Step Results", box=box.SIMPLE)
    table.add_column("Step",     style="cyan",  width=6)
    table.add_column("Name",     style="white")
    table.add_column("Status",   width=8)
    table.add_column("Duration", style="dim", justify="right", width=10)
    table.add_column("Error",    style="red",   max_width=40)

    for step in report.steps:
        status_str = (
            "[green]passed[/green]" if step.status == "passed"
            else "[red]failed[/red]"
        )
        table.add_row(
            str(step.step),
            step.name,
            status_str,
            f"{step.duration_ms}ms",
            step.error or "-",
        )

    console.print(table)


def _print_combined_summary(report: AuditReport):
    console.rule("[bold]Combined Summary[/bold]")

    # health score panel
    score = report.health_score
    score_color = (
        "green"  if score >= 80 else
        "yellow" if score >= 50 else
        "red"
    )

    breakdown = report.health_breakdown
    console.print(Panel(
        f"[bold {score_color}]Health Score: {score}/100[/bold {score_color}]\n\n"
        f"  Navigation:      {breakdown.get('navigation', 0)}/20\n"
        f"  Content:         {breakdown.get('content', 0)}/30\n"
        f"  Accessibility:   {breakdown.get('accessibility', 0)}/50\n\n"
        f"  Screenshot:      {report.screenshot_path or 'none'}\n"
        f"  Status:          {report.status}",
        title="Audit Summary",
        border_style=score_color,
    ))

    # all issues combined
    if report.all_issues:
        table = Table(title=f"All Issues ({len(report.all_issues)})", box=box.SIMPLE)
        table.add_column("#",     style="dim", width=4)
        table.add_column("Issue", style="red")

        for index, issue in enumerate(report.all_issues, start=1):
            table.add_row(str(index), issue)

        console.print(table)
    else:
        console.print("[success]✓ No issues found across all steps[/success]")

    console.rule("[bold cyan]END OF REPORT[/bold cyan]")

def print_parse_result(result: ParseResult):
    """
    Print parse result to terminal.
    """
    console.rule("[step]LLM Output Parser[/step]")

    _print_parse_summary(result)

    if result.steps:
        _print_parsed_steps(result)

    console.rule(
        "[success]Parse complete[/success]" if result.success
        else "[error]Parse failed[/error]"
    )


def _print_parse_summary(result: ParseResult):
    recovery_str = result.recovery or "none"
    status_str = (
        "[green]success[/green]" if result.success
        else "[red]failed[/red]"
    )

    console.print(Panel(
        f"[bold]Status:[/bold]    {status_str}\n"
        f"[bold]Recovery:[/bold]  {recovery_str}\n"
        f"[bold]Steps:[/bold]     {len(result.steps)}\n"
        + (f"[bold]Error:[/bold]     [red]{result.error}[/red]" if result.error else ""),
        title="Parse Summary",
        border_style="cyan",
    ))


def _print_parsed_steps(result: ParseResult):
    table = Table(
        title=f"Parsed Steps ({len(result.steps)})",
        box=box.SIMPLE,
    )
    table.add_column("#",       style="dim",    width=4)
    table.add_column("Action",  style="cyan",   width=15)
    table.add_column("Target",  style="white",  max_width=30)
    table.add_column("Value",   style="yellow", max_width=30)

    for index, step in enumerate(result.steps, start=1):
        table.add_row(
            str(index),
            step.action,
            step.target,
            step.value or "-",
        )

    console.print(table)


def print_proposed_plan(steps: list[ParsedStep]):
    """Show a proposed plan, including container scopes, for the user's review."""
    table = Table(title=f"Proposed Plan ({len(steps)} steps)", box=box.SIMPLE)
    table.add_column("#",      style="dim",    width=4)
    table.add_column("Action", style="cyan",   width=15)
    table.add_column("Target", style="white",  max_width=40)
    table.add_column("Value",  style="yellow", max_width=30)
    table.add_column("Scope",  style="dim",    max_width=30)

    for index, step in enumerate(steps, start=1):
        scope = f"{step.scope.role} '{step.scope.name}'" if step.scope else "-"
        table.add_row(str(index), step.action, escape(step.target), escape(step.value or "-"), escape(scope))

    console.print(table)


def print_plan_review(review: PlanReview):
    """Show the judge's verdict, or that the user must validate the plan themselves."""
    if review.status == "unavailable":
        title, style = "Not judged - validate this plan yourself", "yellow"
        body = (
            f"{escape(review.reason)}\n"
            "No stronger model reviewed this plan. Check that every step does what you asked before approving."
        )
    else:
        approved = review.status == "approved"
        title = f"Judge {'approved' if approved else 'rejected'} - {escape(review.judge or 'judge model')}"
        style = "green" if approved else "red"
        body = escape(review.reason) + "".join(f"\n- {escape(issue)}" for issue in review.issues)
    console.print(Panel(body, title=title, border_style=style))


def print_run_result(result: RunResult):
    """
    Print step execution results to terminal.
    """
    console.rule("[step]Step Runner Results[/step]")

    _print_run_summary(result)
    _print_step_results(result)

    console.rule(
        "[success]Run passed[/success]" if result.status == "passed"
        else "[error]Run failed[/error]"
    )


def _print_run_summary(result: RunResult):
    status_str = (
        "[green]passed[/green]" if result.status == "passed"
        else "[red]failed[/red]"
    )
    console.print(Panel(
        f"[bold]Status:[/bold]   {status_str}\n"
        f"[bold]Steps:[/bold]    {result.passed_steps} passed, "
        f"{result.failed_steps} failed / {result.total_steps} total\n"
        f"[bold]Duration:[/bold] {result.duration_ms}ms",
        title="Run Summary",
        border_style="green" if result.status == "passed" else "red",
    ))


def _print_step_results(result: RunResult):
    table = Table(
        title=f"Steps ({result.total_steps})",
        box=box.SIMPLE,
        show_lines=True,
    )
    table.add_column("#",        style="dim",    width=4)
    table.add_column("Action",   style="cyan",   width=14)
    table.add_column("Target",   style="white",  max_width=20)
    table.add_column("Value",    style="dim",    max_width=20)
    table.add_column("Status",   width=8)
    table.add_column("Duration", style="dim",    width=10, justify="right")
    table.add_column("Selector", style="yellow", max_width=25)
    table.add_column("Error",    style="red",    max_width=30)

    for step in result.steps:
        status_str = (
            "[green]passed[/green]" if step.status == "passed"
            else "[red]failed[/red]"
        )
        healed_str = ""
        if step.was_healed:
            healed_str = " [yellow](healed)[/yellow]"

        table.add_row(
            str(step.step_number),
            step.action,
            step.target,
            step.value or "-",
            status_str,
            f"{step.duration_ms}ms",
            (step.selector_used or "-") + healed_str,
            step.error or "-",
        )

    console.print(table)


def print_root_cause(root_cause: RootCause):
    """
    Print root cause analysis to terminal.
    """
    console.print(Panel(
        f"[bold]Title:[/bold]           {root_cause.title}\n"
        f"[bold]Summary:[/bold]         {root_cause.summary}\n"
        f"[bold]Likely Cause:[/bold]    {root_cause.likely_cause}\n"
        f"[bold]Recommendation:[/bold]  {root_cause.recommendation}\n"
        + (
            f"[bold]Evidence:[/bold]        [dim]{root_cause.evidence}[/dim]"
            if root_cause.evidence else ""
        ),
        title="[red]Root Cause Analysis[/red]",
        border_style="red",
    ))


def print_classified_result(result: ClassifiedResult):
    """
    Print the classified rerun result to terminal.
    """
    console.rule("[step]Rerun Classification[/step]")

    _print_classification_summary(result)
    _print_rerun_breakdown(result)

    if result.root_cause:
        print_root_cause(result.root_cause)

    console.rule(
        "[green]passed[/green]"   if result.status == "passed"  else
        "[yellow]flaky[/yellow]"  if result.status == "flaky"   else
        "[red]failed[/red]"
    )


def _print_classification_summary(result: ClassifiedResult):
    status_color = (
        "green"  if result.status == "passed" else
        "yellow" if result.status == "flaky"  else
        "red"
    )
    flaky_str = "[yellow]yes[/yellow]" if result.flaky else "no"

    console.print(Panel(
        f"[bold]Status:[/bold]      [{status_color}]{result.status}[/{status_color}]\n"
        f"[bold]Flaky:[/bold]       {flaky_str}\n"
        f"[bold]Runs:[/bold]        {result.passed_runs} passed, "
        f"{result.failed_runs} failed / {result.total_runs} total\n"
        f"[bold]Total time:[/bold]  {result.duration_ms}ms",
        title="Classification Summary",
        border_style=status_color,
    ))


def _print_rerun_breakdown(result: ClassifiedResult):
    if result.total_runs <= 1:
        return

    table = Table(
        title=f"Per-run Breakdown ({result.total_runs} runs)",
        box=box.SIMPLE,
    )
    table.add_column("Run",      style="dim",   width=6)
    table.add_column("Status",   width=8)
    table.add_column("Steps",    style="white", width=20)
    table.add_column("Duration", style="dim",   width=10, justify="right")

    for index, run in enumerate(result.runs, start=1):
        status_str = (
            "[green]passed[/green]" if run.status == "passed"
            else "[red]failed[/red]"
        )
        steps_str = f"{run.passed_steps} passed, {run.failed_steps} failed"
        table.add_row(
            str(index),
            status_str,
            steps_str,
            f"{run.duration_ms}ms",
        )

    console.print(table)