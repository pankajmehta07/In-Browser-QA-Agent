import pytest


@pytest.mark.asyncio
async def test_live_observation_preserves_unicode_form_relationships_and_regions():
    from backend.agent_v3_browser import AdaptiveBrowser
    from backend.agent_v3_contracts import AuthorizationScope
    async with AdaptiveBrowser("http://127.0.0.1:1/", authorization=AuthorizationScope(
            navigationOrigins=["http://127.0.0.1:1"]), bootstrap=False) as browser:
        await browser.page.set_content('''<form role="search" aria-label="Catalog"><label>खोज<input type="search" aria-describedby="hint"></label>
            <small id="hint">Search titles</small><button>Find</button></form>
            <div role="combobox" aria-label="Topic" aria-controls="options" aria-expanded="false">Topic</div>
            <ul id="options" role="listbox" aria-label="Topics"><li role="option">Science</li></ul>''')
        state = await browser.observe()
        field = next(c for c in state["controls"] if c["name"] == "खोज")
        assert field["description"] == "Search titles"
        assert field["searchForm"] is True
        combo = next(c for c in state["controls"] if c["name"] == "Topic")
        assert combo["controlsId"] == "options"
        region = await browser.inspect_region(next(c for c in state["controls"] if c["role"] == "listbox"))
        assert any(c["name"] == "Science" for c in region["controls"])


@pytest.mark.asyncio
async def test_reobserve_and_resolve_after_navigation_does_not_use_old_position():
    from backend.agent_v3_browser import AdaptiveBrowser
    from backend.agent_v3_contracts import AuthorizationScope, ControlIntent
    async with AdaptiveBrowser("http://127.0.0.1:1/", authorization=AuthorizationScope(
            navigationOrigins=["http://127.0.0.1:1"], profile="workflow"), bootstrap=False) as browser:
        await browser.page.set_content('<button onclick="document.body.innerHTML=\'<input aria-label=Name>\'">Open</button>')
        state = await browser.observe()
        opener = next(c for c in state["controls"] if c["name"] == "Open")
        await browser.act({"action": "click", "value": ""}, opener)
        fresh = await browser.observe()
        field = await browser.resolve_intent(ControlIntent(name="Name", role="textbox"), fresh)
        await browser.act({"action": "type", "value": "Example"}, field)
        assert await browser.page.get_by_role("textbox", name="Name").input_value() == "Example"


@pytest.mark.asyncio
async def test_custom_option_switch_scroll_and_sensitive_evidence_contracts():
    from backend.agent_v3_browser import AdaptiveBrowser
    from backend.agent_v3_contracts import AuthorizationScope, ControlIntent
    async with AdaptiveBrowser("http://127.0.0.1:1/", authorization=AuthorizationScope(
            navigationOrigins=["http://127.0.0.1:1"], profile="workflow"), bootstrap=False) as browser:
        await browser.page.set_content('''<button role="combobox" aria-label="Topic" onclick="document.querySelector('#options').hidden=false">Choose</button>
            <ul id="options" role="listbox" aria-label="Topics" hidden><li role="option" onclick="document.querySelector('#chosen').textContent='Science'">Science</li></ul>
            <p id="chosen"></p><button role="switch" aria-label="Notifications" aria-checked="false"
            onclick="this.setAttribute('aria-checked',this.getAttribute('aria-checked')==='true'?'false':'true')">Notifications</button>
            <div role="region" aria-label="Results" style="height:100px;overflow:auto"><div style="height:1500px">Rows</div></div>''')
        async def act(action, name, role, value=""):
            state = await browser.observe()
            control = await browser.resolve_intent(ControlIntent(name=name, role=role), state)
            await browser.act({"action": action, "value": value}, control)
        await act("select", "Topic", "combobox", "Science")
        assert await browser.page.locator("#chosen").text_content() == "Science"
        await act("check", "Notifications", "switch")
        await act("check_checked", "Notifications", "switch")
        await act("scroll", "Results", "region", "down")
        assert await browser.page.get_by_role("region", name="Results").evaluate("el => el.scrollTop") == 500
        await browser.begin_case(sensitive=True)
        evidence = await browser.finish_evidence()
        assert evidence["traceUnavailable"] == "sensitive_execution"
        assert "trace" not in evidence
