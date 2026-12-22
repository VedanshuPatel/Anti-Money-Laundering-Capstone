"""Shared suites: one per interface, run against the fake and, as `slow` tests, against the real adapter.

A suite is a base class whose name does not start with `Test`. An implementation subclasses it as
`Test<Implementation>` and supplies the fixtures the suite's docstring names.
"""
