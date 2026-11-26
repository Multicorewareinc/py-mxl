# Security policy

## Supported versions

Security fixes go into the latest released minor version of py-mxl.

## Reporting a vulnerability

Please **don't** open a public issue. Report it privately through GitHub instead:
**Security → Report a vulnerability** on this repository
([private vulnerability reporting](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)).

Please include the py-mxl and libmxl versions (`python -m mxl_doctor` prints both), a description
of the problem, and steps to reproduce it. We aim to acknowledge reports within five working days.

Vulnerabilities in libmxl itself should be reported to the libmxl project; see its
[security policy](https://github.com/dmf-mxl/mxl/blob/main/SECURITY.md).

## Scope notes

MXL exchanges media through shared memory in a domain directory. Every process that can write to
the domain can affect the flows in it: protect the domain with filesystem permissions, and only
share it between processes you trust.
