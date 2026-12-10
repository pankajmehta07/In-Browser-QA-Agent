# FastAPI workspace refresh

The optional FastAPI dashboard now has compact desktop navigation, explicit
light/dark appearance, stable icon controls and clearer execution diagnostics.
These changes do not switch the default backend or modify the Express dashboard.

Navigation and appearance preferences contain only UI settings in localStorage.
Tokens, account data and test contents are not stored there. Compact navigation
retains accessible names and tooltips; mobile keeps the existing full navigation
drawer regardless of the remembered desktop setting. Reduced motion, keyboard
focus, dialog focus handling and explicit test execution consent remain intact.

Run evidence adds structured phase, target, resolved locator, strategy, confidence,
duration, healing and resolution-attempt details when present in the persisted
DTO. Missing fields are not fabricated. Counts remain actual API metrics; there
are no invented charts, percentages or activity feeds. The optional identity
badge displays the verified role but is not the authorization boundary.

The palette uses neutral work surfaces, charcoal navigation, restrained mint
actions and distinct status/metric accents. Light remains the initial default;
dark mode is an explicit persistent choice. Desktop/mobile and dark Page Agent
captures are checked with browser tests, alongside existing workspace flows.
