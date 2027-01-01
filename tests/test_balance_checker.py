"""
Unit tests for accounting validation and balance reconciliation.
"""

import pytest
from app.schemas.transaction import Transaction
from app.validation.balance_checker import validate_statement_balances


def test_balance_reconciliation_pass():
    txns = [
        Transaction(date="2025-01-01", description="Deposit", amount=100.0, direction="credit", balance=1100.0),
        Transaction(date="2025-01-02", description="Withdrawal", amount=50.0, direction="debit", balance=1050.0),
        Transaction(date="2025-01-03", description="Coffee", amount=10.0, direction="debit", balance=1040.0),
    ]
    res = validate_statement_balances(
        transactions=txns,
        opening_balance=1000.0,
        reported_closing_balance=1040.0
    )
    assert res.reconciled is True
    assert res.discrepancy_count == 0
    assert res.total_credits == 100.0
    assert res.total_debits == 60.0
    assert res.net_change == 40.0


def test_decimal_precision_cents_reconciliation():
    """Verify that multiple fractional decimal amounts (e.g., $0.10, $0.20, $0.70) do not suffer from float representation drift."""
    txns = [
        Transaction(date="2025-03-01", description="Micro Deposit 1", amount=0.10, direction="credit", balance=100.10),
        Transaction(date="2025-03-02", description="Micro Deposit 2", amount=0.20, direction="credit", balance=100.30),
        Transaction(date="2025-03-03", description="Micro Deposit 3", amount=0.70, direction="credit", balance=101.00),
    ]
    res = validate_statement_balances(
        transactions=txns,
        opening_balance=100.0,
        reported_closing_balance=101.00
    )
    assert res.reconciled is True
    assert res.discrepancy_count == 0
    assert res.total_credits == 1.00
    assert res.net_change == 1.00


def test_balance_reconciliation_discrepancy_detected():
    # Transaction 2 has an incorrect balance of 1020 instead of 1050
    txns = [
        Transaction(date="2025-01-01", description="Deposit", amount=100.0, direction="credit", balance=1100.0),
        Transaction(date="2025-01-02", description="Withdrawal", amount=50.0, direction="debit", balance=1020.0),
    ]
    res = validate_statement_balances(
        transactions=txns,
        opening_balance=1000.0,
        reported_closing_balance=1050.0
    )
    assert res.reconciled is False
    assert res.discrepancy_count == 1
    assert len(res.discrepancies) == 1
    assert res.discrepancies[0]["difference"] == -30.0


def test_credit_card_balance_rule():
    # In credit card, debit = charge (+balance), credit = payment (-balance)
    txns = [
        Transaction(date="2025-09-01", description="UBER", amount=50.0, direction="debit", balance=550.0),
        Transaction(date="2025-09-02", description="PAYMENT", amount=200.0, direction="credit", balance=350.0),
    ]
    res = validate_statement_balances(
        transactions=txns,
        opening_balance=500.0,
        reported_closing_balance=350.0,
        account_type="credit_card"
    )
    assert res.reconciled is True
    assert res.discrepancy_count == 0


def test_omr_three_decimal_baisa_precision_and_rounding():
    """Verify 3-decimal OMR amounts (1 OMR = 1000 baisa) are not truncated to 2 decimals."""
    txns = [
        Transaction(date="2025-04-01", description="Baisa Credit 1", amount=1.004, direction="credit", balance=101.004, currency="OMR"),
        Transaction(date="2025-04-02", description="Baisa Credit 2", amount=1.004, direction="credit", balance=102.008, currency="OMR"),
        Transaction(date="2025-04-03", description="Baisa Debit", amount=0.005, direction="debit", balance=102.003, currency="OMR"),
    ]
    res = validate_statement_balances(
        transactions=txns,
        opening_balance=100.000,
        reported_closing_balance=102.003,
    )
    assert res.reconciled is True
    assert res.discrepancy_count == 0
    assert res.total_credits == 2.008
    assert res.total_debits == 0.005
    assert res.calculated_closing_balance == 102.003


def test_omr_three_decimal_discrepancy_detection():
    """A 0.005 OMR step discrepancy must be caught at 3-decimal precision."""
    txns = [
        Transaction(date="2025-04-01", description="Fee", amount=0.500, direction="debit", balance=99.500, currency="OMR"),
        Transaction(date="2025-04-02", description="POS", amount=1.250, direction="debit", balance=98.245, currency="OMR"),
    ]
    res = validate_statement_balances(
        transactions=txns,
        opening_balance=100.000,
        reported_closing_balance=98.250,
        currency_decimals=3,
    )
    assert res.reconciled is False
    assert res.discrepancy_count == 1
    assert res.discrepancies[0]["difference"] == -0.005


def test_multi_account_running_balance_reconciliation():
    """Verify independent running balances per account_id do not cross-contaminate."""
    txns = [
        Transaction(account_id="acc-1", date="2025-05-01", description="Deposit A", amount=100.0, direction="credit", balance=1100.0),
        Transaction(account_id="acc-2", date="2025-05-01", description="Deposit B", amount=50.0, direction="credit", balance=550.0),
        Transaction(account_id="acc-1", date="2025-05-02", description="Spend A", amount=25.0, direction="debit", balance=1075.0),
        Transaction(account_id="acc-2", date="2025-05-02", description="Spend B", amount=10.0, direction="debit", balance=540.0),
    ]
    res = validate_statement_balances(transactions=txns)
    assert res.reconciled is True
    assert res.discrepancy_count == 0
    assert res.total_credits == 150.0
    assert res.total_debits == 35.0
    assert res.net_change == 115.0


def test_balance_checker_rejects_non_finite_and_bool():
    bad_txn = Transaction(date="2025-05-01", description="Bad", amount=float("nan"), direction="debit", balance=100.0)
    with pytest.raises(ValueError, match="Non-finite"):
        validate_statement_balances(transactions=[bad_txn])
    with pytest.raises(ValueError, match="currency_decimals"):
        validate_statement_balances(
            transactions=[Transaction(date="2025-05-01", description="Ok", amount=1.0, direction="debit")],
            currency_decimals=-1,
        )
