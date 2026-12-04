# Security policy

## Supported versions

This is a personal portfolio project. Only the latest release on the `main` branch receives fixes.

## Reporting a vulnerability

Please **do not open a public issue**. Use GitHub's private vulnerability reporting instead:
**Security → Report a vulnerability** on this repository. Include the steps to reproduce, the
affected file or command, and the impact you expect.

I aim to acknowledge a report within seven days and to fix confirmed issues as soon as I can. As
this is a one-person project, there is no bug bounty.

## Scope and design

The project processes public data and needs **no secrets, tokens or credentials** to run. Things
worth reporting include:

- a way to make `retail-review fetch` write outside its target folder or download from a non-HTTPS
  source (archives are unpacked with path checks, and only HTTPS URLs are accepted);
- SQL injection through configuration or data (SQL parameters are passed as DuckDB variables and
  identifiers are validated);
- script injection in the HTML report (all data is escaped, tooltips use `textContent`, and pages
  carry a restrictive Content-Security-Policy);
- weaknesses in the GitHub Actions workflows (permissions are read-only by default and actions are
  pinned to commit SHAs).

Dependency updates arrive through Dependabot.
