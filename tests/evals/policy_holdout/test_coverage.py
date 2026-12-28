"""Coverage describes bank inputs and expected outcomes, independently of any model performance."""

from evals.policy_holdout import coverage, worlds


def counts(*cases):
    return coverage.measure(worlds.combine(cases), {c.aid: c.label for c in cases})


def test_old_edition_does_not_make_a_funnel_exercise():
    june = worlds.funnel(13)

    totals = counts(june)

    assert totals["raw_window"] == 0


def test_a_sixth_account_of_the_same_person_cannot_increase_payer_coverage():
    five_payers = worlds.funnel(5)

    totals = counts(five_payers)

    assert (totals["raw_window"], totals["payer_window"]) == (1, 0)


def test_lookback_counts_all_credits_but_the_window_excludes_day_eleven():
    spread = worlds.funnel(8)

    totals = counts(spread)

    assert (totals["max_incoming"], totals["raw_window"]) == (8, 0)


def test_credits_from_companies_do_not_increase_the_individual_payer_count():
    seven_personal_credits = worlds.funnel(7)

    totals = counts(seven_personal_credits)

    assert totals["payer_window"] == 0


def test_overlapping_windows_count_at_most_once_per_alert():
    repeated = worlds.funnel(0)

    totals = counts(repeated)

    assert totals["payer_window"] == 1


def test_june_payment_reviewed_in_july_uses_the_final_debit_date():
    before = worlds.dates(0)
    after = worlds.dates(1)

    totals = counts(before, after)

    assert (totals["july_first"], totals["crossover"]) == (1, 1)


def test_new_policy_round_trip_and_multiple_reasons_are_separate_measures():
    circular = worlds.flow(2)
    shared_director = worlds.funnel(15)

    totals = counts(circular, shared_director)

    assert (totals["new_round_trip"], totals["multi"]) == (1, 1)


def test_coverage_table_shares_only_aggregate_counts():
    sample = worlds.dates(1)
    data = counts(sample)

    report = coverage.render(data, data)

    assert sample.aid not in report
