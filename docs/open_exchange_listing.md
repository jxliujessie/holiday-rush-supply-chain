# Open Exchange listing (draft)

These are the fields of the Open Exchange "New Application" form, per https://docs.openexchange.intersystems.com/apps/submit/. You fill them in on Open Exchange yourself. Nothing here has been submitted.

| Field | Value |
|---|---|
| GitHub URL | https://github.com/jxliujessie/holiday-rush-supply-chain |
| Application Name | FreshOpt |
| Title / headline (if the form or the description has one) | FreshOpt — Risk-Aware Supply Chain Optimization for Perishable Products |
| Category | Solution |
| InterSystems Technology | InterSystems IRIS, Supply Chain Orchestrator, Embedded Python, Docker, IPM |
| Industries | Supply Chain |
| Tags | supply chain, SCO, optimization, embedded python, docker, IPM, REST API, analytics, interoperability |
| License URL | https://github.com/jxliujessie/holiday-rush-supply-chain/blob/main/LICENSE (MIT) |
| Short description | FreshOpt is a risk-aware supply chain optimization application built on InterSystems Supply Chain Orchestrator, designed to improve perishable inventory allocation, order fulfillment, supplier reliability assessment, and humidity risk monitoring. |
| Full Description | Populate from GitHub (the README). The TL;DR must be identical on GitHub and Open Exchange (contest rule). |
| Publish in Package Manager | Check it. `module.xml` is at the repo root. The package name `freshopt` was not in the registry's package list on 2026-12-13. |
| Version | 0.4.0 (= `<Version>` in module.xml; bump it for each new release) |
| YouTube URL | Add once the demo video exists (`docs/demo.md` is the script). Video title: "FreshOpt — Holiday Rush Supply Chain Contest 2026". |
| Community Article | Add once published. |

After the listing is approved:
1. Apply to the contest from the contest page https://openexchange.intersystems.com/contest/50 ("Apply"), or from the app's Contest tab. Per https://docs.openexchange.intersystems.com/contest/apply/, the app must already be published.
2. Check that the package shows up at https://pm.community.intersystems.com/packages/freshopt.
3. Test `zpm "install freshopt"` in a fresh SCO container, using the README's IPM steps.
4. Only then mark the IPM bonus "+" in the README Bonus Table.
