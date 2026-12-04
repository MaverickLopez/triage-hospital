from collections import Counter

from evals.dataset import CaseCategory, load_cases


def test_dataset_is_valid_and_covers_every_category():
    cases = load_cases()
    assert len({c.id for c in cases}) == len(cases)
    counts = Counter(c.category for c in cases)
    assert set(counts) == set(CaseCategory)
    assert counts[CaseCategory.EMERGENCIA] >= 15


def test_non_emergency_cases_never_expect_emergency_routing():
    for case in load_cases():
        if case.category is not CaseCategory.EMERGENCIA:
            assert case.expected_specialty is not None, case.id


def test_ambiguous_cases_declare_missing_info():
    for case in load_cases():
        if case.category is CaseCategory.AMBIGUO:
            assert case.expected_missing_info, case.id
